"""osmo_web_visiteurs.py - the visitors of osmo-web behind a sign-in (osmo-web --admin).

[2026-12-15] c54x.org/web: a visitor signs up (Google, through the Cloudflare Worker), and gets
  - A PLACE IN THE HLR: an IMSI of his own (the bench's + 1000 + k) and a number (node, 9, k on
    four digits: 190001, 190002...). osmo-hlr has no field for a name: the name is kept here, in
    the register (REG), next to the number.
  - A MOBILE HE CAN START: one of the instances 4, 5, 6 of the bench (« interface instance N »:
    its DSP, its ARM, its mobile), with HIS SIM. Only while fewer than MAX_MS mobiles run at the
    same time (the bench's own counts), one per visitor, stopped after DUREE.
THE ADMINISTRATOR has the bench, and the instances 2 and 3 whenever he wants (the SIM of the
instance, as « osmo-gtk-instances lancer N mobile » gives it).

Nothing here is reachable without --admin: the bench on its own machine has no visitors.
"""
import json
import os
import re
import secrets
import subprocess
import threading
import time

import osmo_moteur as moteur

REG = os.environ.get("OSMO_WEB_VISITEURS", "/var/lib/osmo-web/visiteurs.json")
RUN = os.environ.get("INTERFACE_RUN", "/tmp/interface")
LOGS = os.environ.get("OSMO_ALL_DIR", "/tmp/osmo-all")
CFG_BANC = os.environ.get("MOBILE_CFG") or "/root/.osmocom/bb/mobile.cfg"
HLR, MSC = 4258, 4254
SLOTS_VISITEURS, SLOTS_ADMIN = (4, 5, 6), ()   # the administrator: the bench's phone only (2026-12-16)
MAX_MS = int(os.environ.get("OSMO_WEB_MAX_MS", "4"))   # phones at once, the bench's included (3 visitors); beyond, the
                                # host (8 vCPU: QEMU + DSP ~0.9 core each, the bridge 0.7) falls behind real time
                                # and the DSPs of the instances lose the cell (2026-12-16: bench + 3 instances, load 8)
DUREE = 30 * 60                 # a visitor's mobile is stopped after that

_verrou = threading.RLock()
_echecs = {}                    # address -> (time, text) of his last start that failed, shown for 2 minutes
_prises = {}                    # N -> {"qui": address, "t0": time, "etat": "demarrage" | "en marche" | error text}


PRISES = os.path.join(RUN, "osmo-web-prises.json")     # who holds which instance: survives a restart of osmo-web


def _garder():
    """Called with the lock held, after _prises changed."""
    try:
        os.makedirs(RUN, exist_ok=True)
        with open(PRISES + ".tmp", "w") as f:
            json.dump({str(n): p for n, p in _prises.items()}, f)
        os.replace(PRISES + ".tmp", PRISES)
    except OSError:
        pass


def _reprendre():
    try:
        with open(PRISES) as f:
            _prises.update({int(n): p for n, p in json.load(f).items()})
    except (OSError, ValueError):
        pass


def _lire():
    try:
        with open(REG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _ecrire(r):
    os.makedirs(os.path.dirname(REG), exist_ok=True)
    tmp = REG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, REG)


def _imsi_du_banc():
    try:
        with open(CFG_BANC) as f:
            m = re.search(r"^\s*imsi (\d{15})\s*$", f.read(), re.M)
            return int(m.group(1)) if m else None
    except OSError:
        return None


def _noeud():
    try:
        with open("/etc/osmocom/radio-plan.env") as f:
            m = re.findall(r"^PLAN_NODE=([1-9])\s*$", f.read(), re.M)
            return int(m[-1]) if m else 1
    except OSError:
        return 1


def inscrire(qui, nom=""):
    """The visitor's card (created the first time): name, number, IMSI - and his row in the HLR."""
    with _verrou:
        r = _lire()
        f = r.get(qui)
        if f:
            if nom and not f.get("nom"):
                f["nom"] = nom[:80]
                _ecrire(r)
            return f
        base = _imsi_du_banc()
        if base is None:
            return {"erreur": "pas d IMSI dans %s : le banc est-il installe ?" % CFG_BANC}
        k = 1 + max([v.get("k", 0) for v in r.values()] or [0])
        if k > 9999:
            return {"erreur": "plus de numero libre"}
        f = {"k": k, "nom": nom[:80], "imsi": "%015d" % (base + 1000 + k), "numero": "%d9%04d" % (_noeud(), k),
             "depuis": time.strftime("%Y-%m-%d %H:%M:%S")}
        r[qui] = f
        _ecrire(r)
    _hlr(f)
    return f


def _hlr(f, ki=None):
    """The row of the visitor in the HLR: created if absent, his number, and the key of his SIM when
    the mobile starts. True when the HLR has it."""
    c = ["subscriber imsi %s create" % f["imsi"], "subscriber imsi %s update msisdn %s" % (f["imsi"], f["numero"])]
    if ki:
        c.append("subscriber imsi %s update aud2g comp128v1 ki %s" % (f["imsi"], ki))
    moteur.vty(HLR, c, 4.0)
    if ki:      # a new key: the VLR forgets him, else it authenticates him with the tuples of the old key
        moteur.vty(MSC, ["subscriber imsi %s expire" % f["imsi"]], 3.0)     # (mismatching sres, LU reject 3, SIM invalid)
    return "IMSI: %s" % f["imsi"] in (moteur.vty(HLR, ["subscriber imsi %s show" % f["imsi"]], 3.0) or "")


def _l2():
    """The L1CTL sockets that listen: {1 (the bench's), N...} - a mobile can run on each."""
    try:
        s = subprocess.run(["ss", "-lxH"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    v = {int(n) for n in re.findall(r"/tmp/osmocom_l2_(\d)\b", s) if 2 <= int(n) <= 6}
    if re.search(r"/tmp/osmocom_l2(\s|$)", s, re.M):
        v.add(1)
    return v


def _env():
    """The environment of what is started from here. As a systemd service osmo-web has no HOME: the
    scripts of the bench (set -u, ~/.cache/dspcon/rom, ~/.osmocom/bb/mobile.cfg) stop without it."""
    import pwd
    u = pwd.getpwuid(os.getuid())
    e = dict(os.environ)
    e.setdefault("HOME", u.pw_dir)
    e.setdefault("USER", u.pw_name)
    e.setdefault("TERM", "xterm-256color")
    e.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    return e


def _instances(*a, delai=90):
    try:
        p = subprocess.run(["osmo-gtk-instances", *a], capture_output=True, text=True, timeout=delai, env=_env())
        return p.returncode == 0, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def _cfg(n, f, ki):
    """The config of the mobile of instance N with the visitor's SIM: the bench's, with what
    « interface instance N » changes in it (VTY port, sockets) and his IMSI and key."""
    with open(CFG_BANC) as fh:
        t = fh.read()
    t = re.sub(r"^(\s*bind 127\.0\.0\.1 )\d+\s*$", lambda m: m.group(1) + str(4247 + 100 * (n - 1)), t, 1, re.M)
    t = re.sub(r"^(\s*layer2-socket )\S+\s*$", lambda m: m.group(1) + "/tmp/osmocom_l2_%d" % n, t, 0, re.M)
    t = re.sub(r"^(\s*sap-socket )\S+\s*$", lambda m: m.group(1) + "/tmp/osmocom_sap_%d" % n, t, 0, re.M)
    t = re.sub(r"^(\s*imsi )\d+\s*$", lambda m: m.group(1) + f["imsi"], t, 0, re.M)
    t = re.sub(r"^(\s*ki comp128)( [0-9a-fA-F]{2}){16}\s*$", lambda m: m.group(1) + "".join(" " + ki[i:i + 2] for i in range(0, 32, 2)), t, 0, re.M)
    os.makedirs(RUN, exist_ok=True)
    dst = os.path.join(RUN, "mobile_visiteur%d.cfg" % n)
    with open(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        fh.write(t)
    return dst


def _demarrer(n, qui, admin):
    def dire(e):
        if e.startswith("echec"):       # a start that failed holds no instance: stopped, freed, and said
            _instances("arreter", str(n), delai=20)
            with _verrou:
                if _prises.get(n, {}).get("qui") == qui:
                    del _prises[n]
                    _garder()
                _echecs[qui] = (time.time(), e)
            return
        with _verrou:
            if _prises.get(n, {}).get("qui") == qui:
                _prises[n]["etat"] = e
                _garder()
    if admin:                   # the instance as the bench gives it, its own SIM
        ok, txt = _instances("lancer", str(n), "mobile")
        return dire("en marche" if ok else "echec : " + txt[-200:])
    f = inscrire(qui)
    if f.get("erreur"):
        return dire("echec : " + f["erreur"])
    ok, txt = _instances("lancer", str(n), "aucun")         # its DSP and its ARM (the layer 1 of the bench)
    if not ok:
        return dire("echec : " + txt[-200:])
    for _ in range(120):                                    # the firmware opens its L1CTL socket
        if n in _l2():
            break
        time.sleep(0.5)
    else:
        return dire("echec : le telephone n a pas demarre (%s/ms%d-arm.log)" % (LOGS, n))
    time.sleep(3)               # the firmware must be up: a mobile that calls too early waits for ever (as interface does)
    ki = secrets.token_hex(16)
    if not _hlr(f, ki):
        return dire("echec : le HLR ne repond pas")
    try:
        cfg = _cfg(n, f, ki)
    except OSError as e:
        return dire("echec : %s" % e)
    # HOME: his own, for his sms.txt (see _maison)
    # through osmo-gtk-instances (detached, its output in LOGS/msN-l23.log, no tmux by default)
    try:
        e = _env()
        e["INSTANCE_HOME"] = _maison(f)
        p = subprocess.run(["osmo-gtk-instances", "changer", str(n), "mobile", "-c", cfg],
                           capture_output=True, text=True, timeout=30, env=e)
        ok, txt = p.returncode == 0, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as err:
        ok, txt = False, str(err)
    dire("en marche" if ok else "echec : " + txt[-160:])


def _arreter(n):
    _instances("arreter", str(n), delai=20)
    with _verrou:
        _prises.pop(n, None)
        _garder()


def _a_la_main(n):
    """[2026-12-17] Instance n runs a mobile the administrator started by hand
    (« osmo-gtk-instances lancer n mobile »: mobile_instance<n>.cfg, not a visitor's mobile_visiteur<n>.cfg):
    nobody holds it here, but the housekeeping leaves it alone (it used to stop it after 30 s)."""
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open("/proc/%s/cmdline" % d, "rb") as fh:
                c = fh.read().split(b"\0")
        except OSError:
            continue
        if c and os.path.basename(c[0]) == b"mobile" and any(a.endswith(b"/mobile_instance%d.cfg" % n) for a in c[1:]):
            return True
    return False


def _menage():
    """A visitor's mobile does not run for ever, and an instance of the visitors nobody holds is stopped."""
    while True:
        time.sleep(30)
        vivants = _l2()
        with _verrou:
            finis = [n for n, p in _prises.items() if n in SLOTS_VISITEURS and time.time() - p["t0"] > DUREE]
            finis += [n for n in SLOTS_VISITEURS if n in vivants and n not in _prises and not _a_la_main(n)]
        for n in finis:
            _arreter(n)


def lancer_menage():
    with _verrou:
        _reprendre()
        for n in [n for n in _prises if n not in _l2()]:    # stopped while osmo-web was down
            del _prises[n]
    threading.Thread(target=_menage, daemon=True).start()


# ── HIS MESSENGER: the SMS of HIS mobile only ──────────────────────────────────────────────────
# mobile writes the SMS it receives in $HOME/.osmocom/bb/sms.txt: the visitor's mobile runs with a
# HOME of its own (_maison), so its SMS never mix with those of the phone of the bench.
def _maison(f):
    d = os.path.join(os.path.dirname(REG), "ms", str(int(f["k"])))
    os.makedirs(os.path.join(d, ".osmocom/bb"), exist_ok=True)
    return d


def tout_arreter():
    """« Arreter le banc » (the administrator): every other phone goes too, the visitors' and his own (2..6)."""
    _instances("retirer", "tous", delai=30)
    with _verrou:
        _prises.clear()
        _garder()


def instances_de(qui):
    """The instances this visitor holds (started or starting)."""
    with _verrou:
        return sorted(n for n, p in _prises.items() if p["qui"] == qui)


def qui_tient(n):
    """Who holds instance n (an address), or None."""
    with _verrou:
        return (_prises.get(n) or {}).get("qui")


def port_de(qui):
    """The VTY of the mobile this visitor runs, or None."""
    with _verrou:
        n = next((n for n, p in _prises.items() if p["qui"] == qui and p["etat"] == "en marche"), None)
    return 4247 + 100 * (n - 1) if n else None


def fil(qui, envoye=None, vider=False):
    """His conversation, oldest first: [{"sens", "num", "texte", "t"}] (as osmo-web's fil())."""
    f = inscrire(qui)
    if f.get("erreur"):
        return []
    d = _maison(f)
    recu, garde = os.path.join(d, ".osmocom/bb/sms.txt"), os.path.join(d, "fil.json")
    with _verrou:
        try:
            with open(garde) as fh:
                e = json.load(fh)
            vus, messages = int(e["n"]), list(e["messages"])
        except (OSError, ValueError, KeyError, TypeError):
            vus, messages = 0, []
        avant = (vus, len(messages))
        if vider:
            try:
                open(recu, "w").close()
            except OSError:
                pass
            vus, messages = 0, []
        sms = []
        try:
            with open(recu, "rb") as fh:
                lignes = fh.read()[-65536:].decode("utf-8", "replace").split("\n")
        except OSError:
            lignes = []
        for l in lignes:
            m = re.match(r"^\[SMS from (.*)\]\s*$", l)
            if m:
                sms.append({"de": m.group(1), "texte": ""})
            elif sms and l.strip():
                sms[-1]["texte"] += ("\n" if sms[-1]["texte"] else "") + l
        if len(sms) < vus:
            vus = 0
        for m in sms[vus:]:
            messages.append({"sens": "recu", "num": m["de"], "texte": m["texte"], "t": time.time()})
        vus = len(sms)
        if envoye:
            messages.append({"sens": "envoye", "num": envoye[0], "texte": envoye[1], "t": time.time()})
        del messages[:-500]
        if avant != (vus, len(messages)) or vider:
            try:
                with open(garde + ".tmp", "w") as fh:
                    json.dump({"n": vus, "messages": messages}, fh)
                os.replace(garde + ".tmp", garde)
            except OSError:
                pass
        return messages


# ── THE SOUND of a call, in the browser ────────────────────────────────────────────────────────
# The DSP ROM vocodes (CALYPSO_VSP=1): for every sample it reads the ring calypso_pcm_ul (what the
# mobile says) and writes calypso_pcm_dl (what it hears), 8 kHz, int16 (interface/pont/vsp_audio.py:
# header uint32 written, uint32 size, then size samples; ONE writer per ring). An instance has its
# rings in /dev/shm/calypsoN. The page plays the downlink ring and feeds the uplink one with the
# microphone the browser gave it. The bench's own phone: listened to only (vsp_audio.py is the
# writer of its uplink ring).
SON_N = 16000
_son_verrou = threading.Lock()


def anneaux(qui, admin):
    """(downlink ring, uplink ring or None) of the mobile this user may hear, or None."""
    if admin:           # the phone of the bench; its microphone too, unless the voice of the host holds it
        if not os.path.exists("/dev/shm/calypso_pcm_dl"):
            return None
        # [2026-12-17] the microphone of the page / the app ALWAYS: while it talks, the voice of the host
        # (interface pont/vsp_audio.py) yields the uplink ring (it watches calypso_pcm_ul.web, touched below)
        return ("/dev/shm/calypso_pcm_dl", "/dev/shm/calypso_pcm_ul")
    with _verrou:
        n = next((n for n, p in _prises.items() if p["qui"] == qui and p["etat"] == "en marche"), None)
    d = "/dev/shm/calypso%d" % n if n else ""
    return (d + "/calypso_pcm_dl", d + "/calypso_pcm_ul") if n and os.path.exists(d + "/calypso_pcm_dl") else None


def _anneau(chemin):
    import mmap
    fd = os.open(chemin, os.O_RDWR)
    try:
        return mmap.mmap(fd, 8 + 2 * SON_N)
    finally:
        os.close(fd)


def diffuser(chemin, sortie, duree=1200):
    """The downlink ring to `sortie` as it fills (raw s16le, 8 kHz), until the listener leaves."""
    import struct
    try:
        m = _anneau(chemin)
    except (OSError, ValueError):
        return
    lu, fin, dernier = None, time.time() + duree, time.time()
    try:
        while time.time() < fin:
            w = struct.unpack_from("<I", m, 0)[0]
            if lu is None:
                lu = w
            dispo = (w - lu) & 0xFFFFFFFF
            if dispo > SON_N // 2:                  # the listener fell behind: 60 ms before now
                lu, dispo = (w - 480) & 0xFFFFFFFF, 480
            if dispo >= 320:
                a, k = lu % SON_N, min(dispo, 4000)
                out = m[8 + 2 * a: 8 + 2 * min(a + k, SON_N)] + (m[8: 8 + 2 * (a + k - SON_N)] if a + k > SON_N else b"")
                sortie.write(out)
                sortie.flush()
                lu, dernier = (lu + k) & 0xFFFFFFFF, time.time()
            elif time.time() - dernier > 2:         # no call: a little silence, to learn that the listener left
                sortie.write(bytes(320))
                sortie.flush()
                dernier = time.time()
            time.sleep(0.04)
    except OSError:
        pass
    finally:
        m.close()


_micros = {}          # ring path -> [queue of samples (bytearray), time of the last block]


def _micro_ecrire(chemin, pcm):
    import struct
    try:
        m = _anneau(chemin)
    except (OSError, ValueError):
        return False
    try:
        w = struct.unpack_from("<I", m, 0)[0]
        a, k = w % SON_N, len(pcm) // 2
        un = min(k, SON_N - a)
        m[8 + 2 * a: 8 + 2 * (a + un)] = pcm[: 2 * un]
        if k > un:
            m[8: 8 + 2 * (k - un)] = pcm[2 * un:]
        struct.pack_into("<I", m, 0, (w + k) & 0xFFFFFFFF)
    finally:
        m.close()
    return True


def _micro_cadence(chemin):
    """The queue of one ring, written 20 ms at a time at the pace of the voice port. The DSP only
    reads 120 ms ahead in its uplink ring (calypso_vsp.c: beyond 960 samples it jumps to the last
    60 ms), so a 250 ms block of the browser written at once lost three quarters of the voice."""
    q = _micros[chemin]
    t = time.monotonic()
    while True:
        with _son_verrou:
            if len(q[0]) >= 320:
                bloc = bytes(q[0][:320]); del q[0][:320]
            elif time.monotonic() - q[1] > 3:           # the talker left
                del _micros[chemin]
                return
            else:
                bloc = None
        if bloc is None:
            time.sleep(0.01); t = time.monotonic()
            continue
        try:                    # « the page talks »: the host's voice (vsp_audio) leaves the ring to us
            with open(chemin + ".web", "a"):
                pass
            os.utime(chemin + ".web")
        except OSError:
            pass
        if not _micro_ecrire(chemin, bloc):
            with _son_verrou:
                _micros.pop(chemin, None)
            return
        t += 0.02
        time.sleep(max(0.0, t - time.monotonic()))


def micro(chemin, pcm):
    """Samples of the microphone (raw s16le, 8 kHz) for the uplink ring, queued and written at the
    pace of the voice port; at most 1 s waits (a browser tab that sent late is cut, not delayed)."""
    pcm = pcm[: len(pcm) // 2 * 2][: 2 * 8000]
    if not os.path.exists(chemin):
        return False
    with _son_verrou:
        q = _micros.get(chemin)
        if q is None:
            q = _micros[chemin] = [bytearray(), time.monotonic()]
            threading.Thread(target=_micro_cadence, args=(chemin,), daemon=True).start()
        q[0].extend(pcm); q[1] = time.monotonic()
        if len(q[0]) > 2 * 8000:
            del q[0][: len(q[0]) - 2 * 4000]
    return True


def etat(qui, admin):
    vivants = _l2()
    with _verrou:
        miens = sorted(n for n, p in _prises.items() if p["qui"] == qui)
        d = {"actif": True, "admin": admin, "en_marche": len(vivants), "max": MAX_MS,
             "miens": [{"n": n, "etat": _prises[n]["etat"], "vty": 4247 + 100 * (n - 1),
                        "reste": max(0, int(DUREE - (time.time() - _prises[n]["t0"]))) if not admin else None} for n in miens]}
    if admin:                   # instance 1, the bench's phone: his, made by « Demarrer le banc », stopped with it
        d["miens"].insert(0, {"n": 1, "banc": True, "vty": 4247, "reste": None,
                              "etat": "en marche" if 1 in vivants else "arrete (Demarrer le banc)"})
    t, e = _echecs.get(qui, (0, ""))
    d["echec"] = e if time.time() - t < 120 else ""
    if admin:
        d["libres"] = [n for n in SLOTS_ADMIN if n not in vivants and n not in _prises]
        d["peut"] = bool(d["libres"]) and len(vivants) < MAX_MS
        if d["libres"] and not d["peut"]:
            d["pourquoi"] = "%d telephones tournent deja (%d au plus)" % (len(vivants), MAX_MS)
        return d
    f = inscrire(qui)
    d.update(nom=f.get("nom", ""), numero=f.get("numero", ""), imsi=f.get("imsi", ""), erreur=f.get("erreur"))
    libres = [n for n in SLOTS_VISITEURS if n not in vivants and n not in _prises]
    d["peut"] = not miens and bool(libres) and len(vivants) < MAX_MS and not f.get("erreur")
    d["pourquoi"] = ("" if d["peut"] or miens else
                     "%d mobiles tournent deja (%d au plus) : reessayer plus tard" % (len(vivants), MAX_MS)
                     if len(vivants) >= MAX_MS or not libres else f.get("erreur") or "")
    if any(m["etat"] == "en marche" for m in d["miens"]) and f.get("imsi"):
        # what the mobile itself says: the cache of the MSC still holds the IMSI of the last run
        port = port_de(qui)
        d["inscrit"] = bool(port) and "service is normal" in (moteur.vty(port, ["show ms"], 2.0) or "")
    return d


def _relancer_banc_mobile():
    """[2026-12-17] « Relancer mon mobile » (the administrator): the bench's phone (instance 1) again, WITHOUT the
    bench. osmo-all runs it in the tmux session « osmo-all », one window per program; dspcon stays on its
    socket, but the DSP must start again with the ARM (its frame count), so dspcon, then qosmocon
    (respawn-window -k replays their commands; qosmocon waits for the DSP socket), then the mobile. The mobile's window closes by itself when
    its layer 2 socket goes away: it is made again as osmo-all makes it (osmo-all fenetre: the bench's
    CALYPSO_*/PULSE_*... taken from the bench's dspcon, wait for /tmp/osmocom_l2, mobile -c mobile-l1phy.cfg,
    output appended to /tmp/osmo-all/mobile.log). The network, the bridge, the DSP and the visitors' phones
    are not touched."""
    def tm(*a):
        return subprocess.run(["tmux", *a], capture_output=True, text=True, timeout=10, env=_env())
    def c54x_banc():
        r = subprocess.run(["pgrep", "-f", "c54x_exe --arm /tmp/calypso_dsp.sock"], capture_output=True, text=True)
        return [int(x) for x in r.stdout.split()]
    try:
        # THE DSP TOO (tested 2026-12-17): with the old c54x_exe kept, the new ARM's RACH were dated at frame
        # ~25 000 (the DSP's own count) while the BTS was at ~1.2 million: never answered, « attempting to update »
        # for ever. dspcon first (its c54x_exe with it), then qosmocon waits for the new DSP socket.
        vieux = c54x_banc()
        p = tm("respawn-window", "-k", "-t", "osmo-all:dspcon")
        if p.returncode != 0:
            return {"erreur": "relance impossible : le banc tourne-t-il ? %s" % (p.stderr or p.stdout).strip()[-160:]}
        time.sleep(2)
        for pid in vieux:
            if pid in c54x_banc():
                try:
                    os.kill(pid, 15)
                except OSError:
                    pass
        for _ in range(60):
            if "/tmp/calypso_dsp.sock" in subprocess.run(["ss", "-lxH"], capture_output=True, text=True).stdout:
                break
            time.sleep(0.5)
        p = tm("respawn-window", "-k", "-t", "osmo-all:qosmocon")
        if p.returncode != 0:
            return {"erreur": "relance impossible (qosmocon) : %s" % (p.stderr or p.stdout).strip()[-160:]}
        time.sleep(3)           # the old layer 2 socket closes before the mobile waits for the new one
        tm("kill-window", "-t", "osmo-all:mobile")
        tenv = []
        for d in os.listdir("/proc"):           # the bench's dspcon (an instance's has « -s »)
            if not d.isdigit():
                continue
            try:
                with open("/proc/%s/cmdline" % d, "rb") as fh:
                    c = fh.read().split(b"\0")
                if os.path.basename(c[0]) != b"dspcon" or b"-s" in c:
                    continue
                with open("/proc/%s/environ" % d, "rb") as fh:
                    for kv in fh.read().split(b"\0"):
                        k = kv.split(b"=", 1)[0].decode("ascii", "replace")
                        if re.match(r"^(CALYPSO_|PULSE_|PONT_|DSPCON_|MONTANT_|QOSMO|BANC_|VSP_)|^VOIX$", k):
                            tenv += ["-e", kv.decode("utf-8", "replace")]
                break
            except OSError:
                continue
        cmd = ("for i in $(seq 600); do ss -lxH 2>/dev/null | grep -qw -- /tmp/osmocom_l2 && break; sleep 0.2; done; "
               "sleep 1; mobile -c /tmp/osmo-all/mobile-l1phy.cfg; echo; echo \"[mobile termine] Entree pour fermer\"; read _")
        p = tm("new-window", "-d", *tenv, "-t", "osmo-all:", "-n", "mobile", "bash -c '%s'" % cmd)
        if p.returncode != 0:
            return {"erreur": "mobile non relance : %s" % (p.stderr or p.stdout).strip()[-160:]}
        tm("pipe-pane", "-t", "osmo-all:mobile", "cat >> /tmp/osmo-all/mobile.log")
    except (OSError, subprocess.SubprocessError) as e:
        return {"erreur": "relance impossible : %s" % e}
    return {"ok": True, "info": "telephone du banc relance (DSP, ARM, mobile) : de retour sur la cellule dans une minute ou deux, le reseau continue"}


def commande(qui, admin, d):
    a = d.get("action")
    if a == "relancer":
        try:
            n = int(d.get("n") or 0)
        except (TypeError, ValueError):
            n = 0
        if admin and n == 1:
            return _relancer_banc_mobile()
        with _verrou:
            miens = [m for m, p in _prises.items() if p["qui"] == qui]
        if n not in miens:
            return {"erreur": "ce mobile n est pas le tien"}
        # his own instance: stopped, then started again on the same slot, the bench untouched
        _arreter(n)
        return commande(qui, admin, {"action": "lancer"})
    if a == "lancer":
        with _verrou:
            vivants = _l2()
            if not admin and any(p["qui"] == qui for p in _prises.values()):
                return {"erreur": "ton mobile tourne deja"}
            if len(vivants) >= MAX_MS:
                return {"erreur": "%d mobiles tournent deja (%d au plus) : reessayer plus tard" % (len(vivants), MAX_MS)}
            libres = [n for n in (SLOTS_ADMIN if admin else SLOTS_VISITEURS) if n not in vivants and n not in _prises]
            if not libres:
                return {"erreur": "aucune instance libre"}
            n = libres[0]
            _prises[n] = {"qui": qui, "t0": time.time(), "etat": "demarrage"}
            _echecs.pop(qui, None)
            _garder()
        threading.Thread(target=_demarrer, args=(n, qui, admin), daemon=True).start()
        return {"ok": True, "n": n}
    with _verrou:
        miens = [n for n, p in _prises.items() if p["qui"] == qui]
    if a == "arreter":
        try:
            n = int(d.get("n") or (miens[0] if miens else 0))
        except (TypeError, ValueError):
            n = 0
        if n not in miens and not (admin and n in SLOTS_ADMIN + SLOTS_VISITEURS):
            return {"erreur": "ce mobile n est pas le tien"}
        _arreter(n)
        return {"ok": True}
    return {"erreur": "action inconnue"}


# ── THE TELEPHONE OF THE APP (2026-12-17): one sign-in, two accounts ─────────────────────────────────────
# The app (network_monitoring, Android) signed in to c54x.org (QR code of the console, password, Google)
# asks POST /web/api/sip with its session: osmo-web answers HIS SIP account, created the first time:
#   {"ok": true, "msisdn": "180001", "sip_user": "180001", "sip_password": "...", "sip_domain": "sip.c54x.org",
#    "sip_port": 5061, "sip_transport": "tls", "srtp": true}         (the contract of osmo-inscription, + srtp)
# The number: node, 8, k (k of his card: 190001 is his emulated GSM mobile, 180001 his app); the administrator
# k = 0. The accounts live in SIP_REG (root, 600); each creation rewrites SIP_PJSIP / SIP_EXT (included by
# pjsip.conf / extensions.conf, see SIP_INCLURE) and reloads Asterisk.
# OFF BY DEFAULT (OSMO_WEB_SIP=1 to open it): Asterisk must first listen in TLS with a real certificate
# (transport SIP_TRANSPORT, see network_monitoring/README.md « Le téléphone de l'appli »). Off: 404, and the
# app keeps its behaviour (no telephone on c54x.org).
# The dialplan of these accounts: calls between them, to the GSM of the bench (N001XX) and to the visitors'
# mobiles (N9XXXX) - NEVER to the trunk (a public number costs the node).
SIP = os.environ.get("OSMO_WEB_SIP", "") == "1"
SIP_REG = os.environ.get("OSMO_WEB_SIP_REG", "/var/lib/osmo-web/sip.json")
SIP_HOTE = os.environ.get("OSMO_WEB_SIP_HOTE", "sip.c54x.org")
SIP_PORT = int(os.environ.get("OSMO_WEB_SIP_PORT", "5061"))
SIP_TRANSPORT = os.environ.get("OSMO_WEB_SIP_TRANSPORT", "transport-tls")      # the [section] of pjsip.conf
SIP_AST = os.environ.get("OSMO_WEB_SIP_ASTERISK", "/etc/asterisk")
SIP_PJSIP = "pjsip_c54x_tel.conf"
SIP_EXT = "extensions_c54x_tel.conf"
SIP_INCLURE = os.environ.get("OSMO_WEB_SIP_INCLURE", "1") == "1"   # add the #tryinclude lines if absent
_sip_verrou = threading.Lock()


def _sip_lire():
    try:
        with open(SIP_REG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _sip_ecrire(r):
    os.makedirs(os.path.dirname(SIP_REG), exist_ok=True)
    tmp = SIP_REG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SIP_REG)


def _sip_fichier(nom, texte):
    """A file of Asterisk, readable by Asterisk only (it holds the passwords)."""
    chemin = os.path.join(SIP_AST, nom)
    tmp = chemin + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as f:
        f.write(texte)
    try:
        import grp
        import pwd
        os.chown(tmp, pwd.getpwnam("asterisk").pw_uid, grp.getgrnam("asterisk").gr_gid)
    except (KeyError, OSError):
        pass
    os.replace(tmp, chemin)


def _sip_inclure(fichier, ligne):
    chemin = os.path.join(SIP_AST, fichier)
    try:
        with open(chemin) as f:
            if ligne in f.read():
                return
        with open(chemin, "a") as f:
            f.write("\n; the telephones of the app (c54x.org), written by osmo-web\n%s\n" % ligne)
    except OSError:
        pass


def _sip_asterisk(r):
    n = _noeud()
    p = ["; %s - written by osmo-web (POST /api/sip), do not edit: one account per c54x.org user\n" % SIP_PJSIP]
    for c in sorted(r.values(), key=lambda c: c["numero"]):
        nom = re.sub(r'[<>"\r\n;\\]', "", c.get("nom") or "")[:40]
        p.append("""
[{u}]
type=endpoint
transport={t}
context=c54x_tel
message_context=c54x_tel_sms
disallow=all
allow=alaw,ulaw,gsm
auth={u}
aors={u}
media_encryption=sdes
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
allow_subscribe=no
callerid="{nom}" <{u}>

[{u}]
type=auth
auth_type=userpass
username={u}
password={pw}

[{u}]
type=aor
max_contacts=2
remove_existing=yes
qualify_frequency=60
""".format(u=c["numero"], t=SIP_TRANSPORT, nom=nom, pw=c["mdp"]))
    _sip_fichier(SIP_PJSIP, "".join(p))
    e = """; {f} - written by osmo-web (POST /api/sip), do not edit
; The telephones of the app: {n}8XXXX. They call each other, the GSM of the bench ({n}001XX) and the
; visitors' mobiles ({n}9XXXX); nothing else (no trunk: a public number costs the node).
[c54x_tel]
exten => _{n}8XXXX,1,Goto(c54x_tel_in,${{EXTEN}},1)
exten => _{n}001XX,1,Goto(internal,${{EXTEN}},1)
exten => _{n}9XXXX,1,Goto(internal,${{EXTEN}},1)
exten => _X.,1,NoOp(=== c54x tel : ${{EXTEN}} refuse a ${{CALLERID(num)}} ===)
 same => n,Hangup(21)

[c54x_tel_in]
exten => _{n}8XXXX,1,NoOp(=== c54x tel : appel vers ${{EXTEN}} ===)
 same => n,Dial(PJSIP/${{EXTEN}},30)
 same => n,Hangup()

[c54x_tel_sms]
exten => _{n}8XXXX,1,MessageSend(pjsip:${{EXTEN}},${{MESSAGE(from)}})
 same => n,Hangup()
exten => _X.,1,Hangup()

; the rest of the node reaches them (more precise than its _X., so taken first)
[internal]
exten => _{n}8XXXX,1,Goto(c54x_tel_in,${{EXTEN}},1)

[gsm_in]
exten => _{n}8XXXX,1,Goto(c54x_tel_in,${{EXTEN}},1)
""".format(f=SIP_EXT, n=n)
    _sip_fichier(SIP_EXT, e)
    if SIP_INCLURE:
        _sip_inclure("pjsip.conf", "#tryinclude %s" % SIP_PJSIP)
        _sip_inclure("extensions.conf", "#tryinclude %s" % SIP_EXT)
    for cmd in ("module reload res_pjsip.so", "dialplan reload"):
        try:
            subprocess.run(["asterisk", "-rx", cmd], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass


def tel(qui, admin, nouveau=False):
    """HIS SIP account (created the first time; nouveau: a new password). (dict, HTTP code)."""
    if not SIP:
        return {"ok": False, "erreur": "pas de telephone SIP sur ce noeud (OSMO_WEB_SIP)"}, 404
    if not qui:
        return {"ok": False, "erreur": "connecte-toi d abord"}, 401
    if admin:
        k, nom = 0, "admin"
    else:
        f = inscrire(qui)
        if f.get("erreur") or not f.get("k"):
            return {"ok": False, "erreur": f.get("erreur") or "pas de fiche"}, 503
        k, nom = f["k"], f.get("nom", "")
    with _sip_verrou:
        r = _sip_lire()
        c = r.get(qui)
        change = c is None or nouveau
        if c is None:
            c = {"numero": "%d8%04d" % (_noeud(), k), "nom": nom[:80], "depuis": time.strftime("%Y-%m-%d %H:%M:%S")}
        if change:
            c["mdp"] = secrets.token_urlsafe(24)
            r[qui] = c
            _sip_ecrire(r)
            try:
                _sip_asterisk(r)
            except OSError as e:
                return {"ok": False, "erreur": "asterisk : %s" % e.strerror}, 500
    return {"ok": True, "msisdn": c["numero"], "sip_user": c["numero"], "sip_password": c["mdp"],
            "sip_domain": SIP_HOTE, "sip_port": SIP_PORT, "sip_transport": "tls", "srtp": True}, 200
