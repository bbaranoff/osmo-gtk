#!/usr/bin/env python3
"""osmo_moteur.py - the ENGINE of the pages « Trames » and « Spectres », without any interface.

[2026-12-14] It used to be a separate program, osmo-egprs-web (a Node server on port 8080: tshark
capture, dissection on demand, view of the cells, A5 badge, IQ slice recorder, Welch PSD of the IQ
streams). osmo-gtk talked to it over HTTP and a WebSocket, and its pages were empty where that
server was not installed (it is in no package of the PPA). The server is MIGRATED HERE, in Python:

    Trames        one capture (tshark on GSMTAP udp/4729, the 4G MAC udp/5847 and SCTP), each
                  frame as a dict; the decoding (tree) and the bytes of a frame, on demand
    Reseau        the cells (BSC « show bts ») and the subscribers (MSC), the A5 state of the
                  session, the last Kc seen (L1 file, then the VTY of the mobile)
    Enregistreur  a SLICE of the continuous IQ record of the bridge, by offsets, and the
                  commands to extract and decode it
    Spectres      the IQ sources of the bench by level of the chain, their Welch PSD

Nothing here knows GTK or HTTP. The callbacks are called FROM WORKER THREADS: osmo-gtk wraps them
in GLib.idle_add (osmo_gtk_trames.py, osmo_gtk_fft.py), osmo-web sends them to the browsers
(osmo-web). The messages keep the names the web console gave them (packet, packet_dissect,
packet_hex, state, a5_status, rec_status, rec_result...), so both interfaces read the same thing.
"""
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time

GSMTAP_UDP = int(os.environ.get("GSMTAP_PORT", "4729"))
# 4G: srsENB sends each MAC PDU (so RRC and NAS) over UDP, « mac-lte-framed »; 0 to do without
LTE_MAC_UDP = int(os.environ.get("LTE_MAC_PORT", "5847"))
CAP_IFACE = os.environ.get("CAP_IFACE", "lo")
PCAP_DIR = os.environ.get("OSMO_PCAP_DIR", "/var/tmp")

# ── names of the messages (GSM 04.08) ────────────────────────────────────────
CC_MSG = {1: "ALERTING", 2: "CALL PROCEEDING", 3: "PROGRESS", 4: "CC-ESTABLISHMENT", 5: "SETUP",
          6: "CC-EST CONFIRMED", 7: "CONNECT", 8: "CALL CONFIRMED", 9: "START CC", 11: "RECALL",
          14: "EMERGENCY SETUP", 15: "CONNECT ACK", 16: "USER INFORMATION", 23: "MODIFY REJECT",
          24: "MODIFY", 31: "MODIFY COMPLETE", 37: "DISCONNECT", 42: "RELEASE COMPLETE", 45: "RELEASE",
          49: "STOP DTMF", 50: "STOP DTMF ACK", 52: "STATUS ENQUIRY", 53: "START DTMF",
          54: "START DTMF ACK", 55: "START DTMF REJECT", 58: "CONGESTION CONTROL", 61: "NOTIFY",
          62: "STATUS", 25: "HOLD", 26: "HOLD ACK", 27: "HOLD REJECT", 28: "RETRIEVE",
          29: "RETRIEVE ACK", 30: "RETRIEVE REJECT"}
LAPDM_S = {0: "RR", 1: "RNR", 2: "REJ"}
LAPDM_U = {0: "UI", 3: "DM", 7: "SABM", 8: "DISC", 12: "UA"}
RR_MSG = {0x0d: "CHANNEL RELEASE", 0x21: "PAGING REQ 1", 0x29: "ASSIGNMENT COMPLETE",
          0x2e: "ASSIGNMENT CMD", 0x2f: "ASSIGNMENT FAIL", 0x3f: "IMM ASS", 0x39: "IMM ASS EXT",
          0x3a: "IMM ASS REJECT", 0x15: "MEAS REPORT", 0x06: "SYS INFO 5ter", 0x1d: "SI5", 0x1e: "SI6"}
# gsmtap.h (GSMTAP_CHANNEL_*); the bit 0x80 says « associated channel »: the SACCH of the channel
GSMTAP_CHAN = {0: "", 1: "BCCH", 2: "CCCH", 3: "RACH", 4: "AGCH", 5: "PCH", 6: "SDCCH", 7: "SDCCH4",
               8: "SDCCH8", 9: "TCH/F", 10: "TCH/H", 11: "PACCH", 12: "CBCH52", 13: "PDTCH",
               14: "PTCCH", 15: "CBCH51", 16: "VOICE/F", 17: "VOICE/H"}


def _entier(v):
    """tshark gives its fields in decimal, in hex (« 0x03 ») or as True/False; None when empty."""
    if v is None or v == "":
        return None
    v = str(v).strip()
    if v in ("True", "False"):
        return int(v == "True")
    try:
        return int(v, 0)
    except ValueError:
        try:
            return int(float(v))
        except ValueError:
            return None


def canal_gsmtap(v, signalisation):
    """The name of the channel of a GSMTAP frame; `signalisation`: the frame carries LAPDm - on a
    TCH it is then the FACCH."""
    n = _entier(v)
    if n is None:
        return "" if v in (None, "") else str(v)
    base = n & 0x7f
    nom = GSMTAP_CHAN.get(base, "CH%d" % base)
    if n & 0x80:
        return "SACCH (%s)" % nom if nom else "SACCH"
    if signalisation and base == 9:
        return "FACCH/F"
    if signalisation and base == 10:
        return "FACCH/H"
    return nom


def _ecoute(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.3).close()
        return True
    except OSError:
        return False


def vty_completer(port, debut, delai=2.0):
    """What the Osmocom VTY 127.0.0.1:port offers after `debut` (its « ? »): [(word, help)], or None.
    Asked in the enable node, as vty() runs its commands there. Nothing is executed: the line is
    erased (Ctrl-U) before the connection is closed."""
    invite = re.compile(rb"[\w.-]+(\([\w-]+\))?[>#] ")

    def lire(sk, fin_sur_invite=True, duree=delai):
        buf, fin = b"", time.monotonic() + duree
        while time.monotonic() < fin:
            try:
                d = sk.recv(65536)
            except socket.timeout:
                if buf and not fin_sur_invite:
                    break
                continue
            if not d:
                break
            buf += d
            if fin_sur_invite and invite.search(buf[-80:]):
                break
        return buf
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=delai) as sk:
            sk.settimeout(0.25)
            lire(sk)
            sk.sendall(b"enable\r\n")
            lire(sk)
            sk.sendall(debut.replace("?", "").replace("\n", " ").encode("utf-8", "replace") + b"?")
            brut = lire(sk, False, 1.2)
            sk.sendall(b"\x15")
    except OSError:
        return None
    mots = []
    for l in re.sub(rb"\xff[\xfb-\xfe].", b"", brut).decode("utf-8", "replace").replace("\r", "").split("\n"):
        m = re.match(r"^  (\S+)(?:\s{2,}(.*))?$", l)
        if m and not invite.search(l.encode()):
            mots.append((m.group(1), (m.group(2) or "").strip()))
    return mots


def vty(port, commandes, delai=3.0):
    """The commands on the Osmocom VTY 127.0.0.1:port (after « enable »); the text, or None."""
    invite = re.compile(rb"[\w.-]+(\([\w-]+\))?[>#] $")

    def lire(sk):
        buf, fin = b"", time.monotonic() + delai
        while time.monotonic() < fin:
            try:
                d = sk.recv(65536)
            except socket.timeout:
                continue
            if not d:
                break
            buf += d
            if invite.search(buf):
                break
        return buf
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=delai) as sk:
            sk.settimeout(0.3)
            lire(sk)
            out = []
            for c in ["enable", "terminal length 0"] + list(commandes):
                sk.sendall(c.encode() + b"\r\n")
                r = lire(sk)
                if c in commandes:
                    out.append(r)
            sk.sendall(b"exit\r\n")
    except OSError:
        return None
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", b"".join(out).decode("utf-8", "replace").replace("\r", ""))


# ═════════════════════════════════════════════════════════════════════════════
# THE FRAMES
# ═════════════════════════════════════════════════════════════════════════════
class Trames:
    """One capture. `sur(type, data)` is called from a worker thread for each event:
    packet, tshark_stopped, tshark_error, packet_hex, packet_dissect.
    One pcap PER capture (two readers of the same file overwrote each other), removed at fermer()."""
    # ⚠️ the fields are read BY INDEX in _trame(): a new one goes AT THE END
    CHAMPS = ("frame.number", "frame.time_epoch", "ip.src", "ip.dst", "frame.len", "_ws.col.Protocol",
              "_ws.col.Info", "gsmtap.arfcn", "gsmtap.uplink", "gsmtap.chan_type", "gsmtap.ts",
              "gsmtap.frame_nr", "sctp.srcport", "sctp.dstport", "frame.protocols",
              "lapdm.sapi", "lapdm.cr", "lapdm.control.ftype", "lapdm.control.s_ftype",       # 15..18
              "lapdm.control.u_modifier_cmd", "lapdm.control.n_r", "lapdm.control.n_s",       # 19..21
              "gsm_a.dtap.msg_cc_type", "gsm_a.dtap.msg_mm_type", "gsm_a.dtap.msg_rr_type",   # 22..24
              "gsm_a.dtap.msg_sms_type", "gsm_a.rr.timeslot", "gsm_a.rr.timing_adv",          # 25..27
              "gsm_a.rr.ra", "mac-lte.rnti", "mac-lte.sfn", "mac-lte.subframe",               # 28..31
              "mac-lte.direction")                                                            # 32
    BRUIT = ("TRX Clock Ind", "clock jitter", "GSM clock", "elapsed_fn")
    _n = 0

    def __init__(self, sur, executer=None, ident=None):
        """executer(argv, ligne, fin): runs argv, ligne(text) for each line of its output (stdout
        and stderr together), fin(code) at the end, both from a thread. Default: here, as this
        user. osmo-gtk gives its root helper (a desktop user may not capture)."""
        self.sur = sur
        self.executer = executer or executer_ici
        Trames._n += 1
        base = os.path.join(PCAP_DIR, "osmo-trames-%s" % (ident or "%d-%d" % (os.getpid(), Trames._n)))
        self.pcap, self.temoin = base + ".pcapng", base + ".actif"
        self.active = False
        self.tour = 0                       # the capture the lines belong to
        self.vus = {}                       # dedup: key -> time it expires
        self.compte = 0

    def _options(self):
        o = ["-d", "udp.port==%d,gsmtap" % GSMTAP_UDP]
        if LTE_MAC_UDP:
            o += ["--enable-heuristic", "mac_lte_udp"]
        return o

    def demarrer(self):
        if self.active:
            return
        if not shutil.which("tshark"):
            self.sur("tshark_error", {"msg": "tshark n est pas installe (apt install tshark)"})
            return
        filtre = "udp port %d%s or sctp" % (GSMTAP_UDP, " or udp port %d" % LTE_MAC_UDP if LTE_MAC_UDP else "")
        cmd = ["tshark", "-l", "-n", "-i", CAP_IFACE] + ([] if CAP_IFACE == "lo" else ["-p"]) + \
              ["-f", filtre] + self._options() + ["-w", self.pcap, "-P", "-T", "fields", "-E", "header=n",
                                                 "-E", "separator=/t", "-E", "occurrence=f", "-E", "quote=n"]
        for c in self.CHAMPS:
            cmd += ["-e", c]
        # THE CAPTURE LIVES AS LONG AS ITS WITNESS FILE: whoever runs it (this user, the root helper
        # of the window) is stopped the same way, by removing the file - no handle on the process
        # is needed, and a window that dies takes its capture with it within 10 s (the file's age).
        try:
            open(self.temoin, "w").close()
        except OSError as e:
            self.sur("tshark_error", {"msg": "%s : %s" % (self.temoin, e.strerror)})
            return
        garde = ('"$@" & p=$!; while kill -0 $p 2>/dev/null && [ -e "$T" ] && '
                 '[ $(( $(date +%s) - $(stat -c %Y "$T" 2>/dev/null || echo 0) )) -lt 10 ]; do sleep 0.5; done; '
                 'kill $p 2>/dev/null; wait $p')
        self.active, self.vus, erreurs = True, {}, []
        self.tour += 1
        tour = self.tour
        self.t_temoin = 0.0

        def ligne(l):
            if tour != self.tour:
                return
            now = time.monotonic()
            if now - self.t_temoin > 2:     # « still wanted »
                self.t_temoin = now
                try:
                    os.utime(self.temoin)
                except OSError:
                    pass
            l = l.rstrip("\n")
            if not l[:1].isdigit() or "\t" not in l:
                if l.strip() and "Capturing on" not in l and "packets captured" not in l and "Running as user" not in l:
                    erreurs.append(l.strip())
                return
            try:
                t = self._trame(l)
            except (ValueError, IndexError):
                t = None
            if t:
                self.sur("packet", t)

        def fin(code):
            if tour != self.tour or not self.active:
                return
            self.active = False             # it ended by itself: say why
            if erreurs:
                self.sur("tshark_error", {"msg": erreurs[-1]})
            else:
                self.sur("tshark_stopped", {"code": code})

        def battre():                       # a silent network must not look like a dead window
            while self.active and tour == self.tour:
                try:
                    os.utime(self.temoin)
                except OSError:
                    return
                time.sleep(3)
        threading.Thread(target=battre, daemon=True).start()
        self.executer(["env", "T=" + self.temoin, "sh", "-c", garde, "sh"] + cmd, ligne, fin)

    def arreter(self):
        if not self.active:
            return
        self.active = False
        try:
            os.unlink(self.temoin)
        except OSError:
            pass
        self.sur("tshark_stopped", {"code": 0})

    def fermer(self):
        self.active = False
        for f in (self.temoin, self.pcap):
            try:
                os.unlink(f)
            except OSError:
                pass
        # the pcap belongs to whoever captured (root): it removes it
        self.executer(["rm", "-f", self.pcap], lambda _l: None, lambda _c: None)

    def _trame(self, ligne):
        f = ligne.split("\t")
        if len(f) < 7 or not f[0].isdigit():
            return None
        f += [""] * (len(self.CHAMPS) - len(f))
        protos, info = f[14], f[6].strip()
        gsmtap, lte = "gsmtap" in protos, "mac-lte" in protos
        sctp = "sctp" in protos or "m3ua" in protos
        if not (gsmtap or sctp or lte):
            return None
        if any(b in info for b in self.BRUIT):
            return None
        # dedup (the same packet seen twice, on a veth and its bridge); 4G: two PDU of the same
        # size in the same 100 ms are two frames (SFN.SF tells them apart)
        ts = float(f[1] or 0)
        cle = "|".join((f[2], f[3], f[4], str(round(ts * 10)))) + ("|%s.%s" % (f[30], f[31]) if lte else "")
        now = time.monotonic()
        if len(self.vus) > 400:
            self.vus = {k: v for k, v in self.vus.items() if v > now}
        if self.vus.get(cle, 0) > now:
            return None
        self.vus[cle] = now + 0.3

        sms = "gsm_sms" in protos or ("gsm_a.rp" in protos and "(SMS)" in info) or \
            "SMS-DELIVER" in info or "SMS-SUBMIT" in info
        proto = f[5]
        if sms or ("gsm_a.rp" in protos and "RP-DATA" in info):
            proto = "GSM_SMS"
        elif "gsm_a.dtap" in protos:
            proto = "DTAP"
        elif "lapdm" in protos:
            proto = "LAPDm"
        elif gsmtap:
            proto = "GSMTAP"
        if lte:                             # the highest layer names it (NAS in RRC in MAC)
            proto = "NAS-EPS" if "nas-eps" in protos else "LTE RRC" if "lte_rrc" in protos else "MAC-LTE"
            # the MAC padding (one frame per subframe as soon as there is data) would drown everything
            if proto == "MAC-LTE" and "Padding:remainder" in info and not re.search("RAR|Timing Advance|Contention", info):
                return None
        self.compte += 1
        t = {"id": self.compte, "frameNum": int(f[0]), "ts": ts, "src": f[2], "dst": f[3], "protocol": proto,
             "length": _entier(f[4]) or 0, "info": info, "arfcn": "", "uplink": False, "channel": "",
             "timeslot": "", "fn": "", "opLabel": "", "direction": "", "l2": "", "cc": "", "rr": "", "l3": ""}
        if lte:
            t["rat"], t["opLabel"] = "lte", "4G"
            if f[29] != "":
                t["rnti"] = "0x%x" % (_entier(f[29]) or 0)
            if f[30] != "":
                t["sfn"] = f[30] + ("." + f[31] if f[31] != "" else "")
            if f[32] != "":
                t["uplink"] = _entier(f[32]) == 0
                t["direction"] = "UL" if t["uplink"] else "DL"
        # ── LAPDm: I / S / U, then the sub-type (GSM 04.06: I=0, S=1, U=3) ───────
        if f[15] != "":
            nf, x = _entier(f[17]), ""
            if nf == 3 and f[19] != "":
                u = _entier(f[19])
                x = LAPDM_U.get(u, "U 0x%x" % (u or 0))
            elif nf == 1 and f[18] != "":
                s = _entier(f[18])
                x = LAPDM_S.get(s, "S 0x%x" % (s or 0))
            elif nf == 0:
                x = "I" + (" N(S)=" + f[21] if f[21] != "" else "") + (" N(R)=" + f[20] if f[20] != "" else "")
            t["l2"] = "SAPI%s%s" % (f[15], " " + x if x else "")
        if f[22] != "":
            n = _entier(f[22]) or 0
            t["cc"], t["l3"] = CC_MSG.get(n, "CC 0x%x" % n), "CC"
        elif f[23] != "":
            t["l3"] = "MM"
        elif f[25] != "":
            t["l3"] = "SMS"
        if f[24] != "":
            r = _entier(f[24]) or 0
            t["l3"] = t["l3"] or "RR"
            # IMM ASS / ASSIGNMENT CMD: the slot and the ORDERED timing advance beside the name
            det = ["%s%d" % (p, _entier(f[i])) for p, i in (("TS", 26), ("TA", 27), ("RA", 28)) if _entier(f[i]) is not None]
            t["rr"] = " ".join([RR_MSG.get(r, "RR 0x%x" % r)] + det)
        if gsmtap:
            t["arfcn"], t["timeslot"], t["fn"] = f[7], f[10], f[11]
            t["uplink"] = _entier(f[8]) == 1
            t["channel"] = canal_gsmtap(f[9], "lapdm" in protos)
            t["direction"] = "UL" if t["uplink"] else "DL"
            t["opLabel"] = "A" + f[7] if f[7] else ""
        elif sctp and not lte:
            t["sctpPorts"] = "%s > %s" % (f[12], f[13]) if f[12] else ""
        return t

    # ── one frame, read back from the pcap ───────────────────────────────────
    def _relire(self, args, suite):
        """tshark on a COPY of the pcap (the live tshark is still writing it), by the one who
        captured; suite(text) from a thread."""
        copie, out = "%s.lu.%d" % (self.pcap, time.monotonic_ns()), []
        self.executer(["sh", "-c", 'cp "$0" "$1" 2>/dev/null && { shift; tshark -n -r "$@" 2>/dev/null; rm -f "$1"; }',
                       self.pcap, copie, copie] + args, out.append, lambda _c: suite("".join(out)))

    def octets(self, num):
        """The hex dump of frame `num` (the text of tshark -x), sent as packet_hex."""
        self._relire(["-Y", "frame.number == %d" % num, "-x"],
                     lambda t: self.sur("packet_hex", {"frameNum": num, "hex": t.strip("\n")}))

    def decoder(self, num):
        """The tshark decode of frame `num` as a tree of layers, sent as packet_dissect."""
        def suite(t):
            couches = None
            try:
                j = json.loads(t[t.index("["):] if "[" in t else "[]")
                if j and j[0].get("_source"):
                    couches = ordonner_couches(j[0]["_source"]["layers"])
            except (ValueError, KeyError, AttributeError, IndexError):
                pass
            self.sur("packet_dissect", {"frameNum": num, "layers": couches})
        self._relire(["-Y", "frame.number == %d" % num, "-T", "json", "-2"] + self._options(), suite)


def executer_ici(argv, ligne, fin):
    """Runs argv here, as this user: ligne(text) per output line, fin(code), from a thread."""
    def fil():
        try:
            p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace")
        except OSError as e:
            ligne("%s : %s\n" % (argv[0], e.strerror))
            fin(127)
            return
        for l in p.stdout:
            ligne(l)
        fin(p.wait())
    threading.Thread(target=fil, daemon=True).start()


PROTOS_ENFOUIS = ("gsm_sms", "rtp", "rtcp", "diameter", "gtpv1", "gtpv2", "map", "isup", "sccp", "m3ua")


def ordonner_couches(brut):
    """The layers of a tshark JSON decode: the frame first, then the order of frame.protocols,
    then the protocols tshark buries in a *_tree (gsm_sms under gsm_a.rp...), hoisted to the top."""
    if not isinstance(brut, dict):
        return brut
    # the protocols found anywhere in the tree, gathered: {proto: {key: value}}
    trouves = {}

    def scruter(o):
        for k, v in o.items():
            for p in PROTOS_ENFOUIS:
                if k == p or k.startswith(p + ".") or k.startswith(p + "_"):
                    trouves.setdefault(p, {})[k] = v
            if isinstance(v, dict):
                scruter(v)
    scruter(brut)
    for p, champs in trouves.items():
        brut.setdefault(p, champs)

    ordre = [p for p in str((brut.get("frame") or {}).get("frame.protocols", "")).split(":")
             if p and p not in ("ethertype", "llc")]
    out, vus = {}, set()
    for k in ["frame"] + ordre + list(brut):
        if k in brut and k not in vus:
            out[k] = brut[k]
            vus.add(k)

    def hisser(o):
        for k, v in o.items():
            if not isinstance(v, dict):
                continue
            if k.endswith("_tree"):
                for sk, sv in v.items():
                    if not isinstance(sv, dict) or sk.endswith(("_raw", "_tree")):
                        continue
                    cles = [x for x in sv if not x.endswith("_raw")]
                    pre = sk.replace(".", "_")
                    if cles and sk not in vus and all(x.startswith((pre, sk)) or x.endswith("_tree") for x in cles):
                        vus.add(sk)
                        out[sk] = sv
                hisser(v)
            elif not k.endswith("_raw"):
                hisser(v)
    hisser(brut)
    return out


# ═════════════════════════════════════════════════════════════════════════════
# THE NETWORK: cells, subscribers, A5, Kc
# ═════════════════════════════════════════════════════════════════════════════
VTY_BSC, VTY_MSC = 4242, 4254
KC_PATH, KC_L1_PATH = "/dev/shm/calypso_kc", "/dev/shm/calypso_kc_l1"
BSC_CFG = os.environ.get("OSMO_BSC_CFG", "/etc/osmocom/osmo-bsc.cfg")


def _pid_de(nom):
    """The pid of the first process of that name (comm), else ''."""
    try:
        for p in sorted((x for x in os.listdir("/proc") if x.isdigit()), key=int):
            try:
                with open("/proc/%s/comm" % p) as f:
                    if f.read().strip() == nom[:15]:
                        return p
            except OSError:
                pass
    except OSError:
        pass
    return ""


class Reseau:
    """The state the pages show beside the frames. `sur(type, data)` gets « state » after each
    sonder() and « a5_status » every 3 s once suivre() is called. Read-only: short VTY sessions."""

    def __init__(self, sur=None, port_mobile=None):
        self.sur = sur or (lambda *_: None)
        self.port_mobile = port_mobile or int(os.environ.get("OSMO_KC_VTY_PORT", "4247"))
        self.operateurs = {}
        self.dernier_kc = None              # {"algo", "spaced", "t", "src": shm | vty}
        self.kc_src = None                  # None: to elect, then l1 | legacy
        self.verrou_a5 = {"run": None, "seen": False, "algo": 0, "mode": "?"}
        self.vivant = False
        self._sonde = threading.Lock()

    # ── cells and subscribers ────────────────────────────────────────────────
    def sonder(self):
        """The BTS of the BSC, the subscribers of the MSC, the SMS relay: one operator (this
        machine). Returns {"operators": {...}, "activeOpIds": [1]} and sends it as « state »."""
        if not self._sonde.acquire(False):
            return self.etat()
        try:
            op = {"id": 1, "online": _ecoute(VTY_BSC), "components": {}, "mobiles": [], "smsRelayUp": False}
            if op["online"]:
                op["lastPoll"] = int(time.time() * 1000)
                brut = vty(VTY_BSC, ["show bts"]) or ""
                liste = []
                # « show bts » lists ALL the BTS
                for m in re.finditer(r"BTS (\d+) is of ([\w-]+) type in band (\w+), has CI (\d+) LAC (\d+), BSIC (\d+)"
                                     r"[\s\S]*?and (\d+) TRX([\s\S]*?)(?=BTS \d+ is of|$)", brut):
                    a = re.search(r"ARFCNs?:\s*(\d+)", m.group(8))
                    liste.append({"nr": int(m.group(1)), "type": m.group(2), "band": m.group(3), "ci": int(m.group(4)),
                                  "lac": int(m.group(5)), "bsic": int(m.group(6)), "trx_count": int(m.group(7)),
                                  "arfcn": int(a.group(1)) if a else None})
                op["components"] = {"btsList": liste, "bts": liste[0] if liste else {}}
                for l in (vty(VTY_MSC, ["show subscriber cache"]) or "").split("\n"):
                    m = re.search(r"(\d{15})", l)
                    if m:
                        op["mobiles"].append({"imsi": m.group(1), "raw": l.strip()})
                op["smsRelayUp"] = _ecoute(7890)
            self.operateurs = {"1": op}
        finally:
            self._sonde.release()
        e = self.etat()
        self.sur("state", e)
        return e

    def etat(self):
        return {"operators": self.operateurs, "activeOpIds": [1]}

    # ── the Kc ───────────────────────────────────────────────────────────────
    # Two files (calypso_kc.h): /dev/shm/calypso_kc, historical and SHARED (osmocon puts it back
    # to zeros on DM_EST_REQ, in the middle of a ciphered session) and /dev/shm/calypso_kc_l1,
    # AUTHORITATIVE (written by the DSP side only, from d_a5mode and a_kc: the real state of the
    # L1). The authoritative one first, and once it answers we never go back down.
    def kc_lu(self):
        """The current record {"algo", "kc": bytes} or None when nothing writes it."""
        cands = {"l1": [(KC_L1_PATH, "l1")], "legacy": [(KC_PATH, "legacy")]}.get(
            self.kc_src, [(KC_L1_PATH, "l1"), (KC_PATH, "legacy")])
        for chemin, nom in cands:
            try:
                with open(chemin, "rb") as f:
                    b = f.read()
            except OSError:
                continue
            if len(b) < 14:                 # partial write: next tick
                continue
            self.kc_src = nom
            return {"algo": b[4], "kc": b[6:14]}
        self.kc_src = None
        return None

    def _kc_vty(self):
        """The Kc the MOBILE keeps (« show subscriber »: Key: sequence 0  c7 d2 ...): it survives
        the L1 going back to clear, which the L1 file does not."""
        txt = vty(self.port_mobile, ["show subscriber"], 2.5) or ""
        m = re.search(r"Key:\s*sequence\s+(\d+)\s+((?:[0-9a-fA-F]{2}\s+){7}[0-9a-fA-F]{2})", txt)
        if not m:
            return None
        oct_ = m.group(2).lower().split()
        if len(oct_) != 8 or all(x == "00" for x in oct_):
            return None
        return " ".join(oct_)

    # ── the A5 state of the SESSION (not of a frame) ─────────────────────────
    # The mode comes from the AUTHORITY (the « encryption » line of osmo-bsc decides what happens
    # on the air) and « a key was seen » is LATCHED for the run; the latch is released when the
    # run changes (the pid of osmo-bsc).
    def _mode_a5(self):
        try:
            with open(BSC_CFG) as f:
                m = re.search(r"^[ \t]*encryption[ \t]+a5[ \t]+([0-9 \t]+)", f.read(), re.M)
            if m:
                return "a5 " + " ".join(m.group(1).split())
        except OSError:
            pass
        return "?"

    def a5(self):
        run = _pid_de("osmo-bsc")
        v = self.verrou_a5
        if run != v["run"]:                 # new run: the latch AND the key of the run before go
            v = self.verrou_a5 = {"run": run, "seen": False, "algo": 0, "mode": self._mode_a5()}
            self.dernier_kc, self.kc_src = None, None
        k = self.dernier_kc
        # the VTY proves the SUBSCRIBER holds a Kc (from the authentication), not that anything
        # was ciphered on the air: only a key seen on the L1 latches the badge
        if k and k["algo"] >= 1 and k["src"] != "vty":
            v["seen"], v["algo"] = True, k["algo"]
        m = re.search(r"a5\D*([1-3])", v["mode"])
        return {"mode": v["mode"], "algo": v["algo"] or (int(m.group(1)) if m else 0), "active": v["seen"],
                "session": True, "lastKc": k["spaced"] if k else "", "kcSrc": k["src"] if k else ""}

    def suivre(self):
        """Starts the watch: the Kc file 4 times a second, the VTY of the mobile every 5 s, the
        A5 state sent every 3 s, the cells every 4 s."""
        if self.vivant:
            return
        self.vivant = True

        def fil():
            n = 0
            while self.vivant:
                r = self.kc_lu()
                if r and 1 <= r["algo"] <= 3 and any(r["kc"]):
                    self.dernier_kc = {"algo": r["algo"], "spaced": " ".join("%02x" % x for x in r["kc"]),
                                       "t": time.time(), "src": "shm"}
                if n % 20 == 10:
                    kc = self._kc_vty()
                    if kc:
                        k, v = self.dernier_kc, self.verrou_a5
                        algo = k["algo"] if k and k["algo"] >= 1 else v["algo"]
                        if not algo:
                            m = re.search(r"a5\D*([1-3])", v["mode"])
                            algo = int(m.group(1)) if m else 1
                        self.dernier_kc = {"algo": algo, "spaced": kc, "t": time.time(), "src": "vty"}
                if n % 12 == 0:
                    self.sur("a5_status", self.a5())
                if n % 16 == 0:
                    self.sonder()
                n += 1
                time.sleep(0.25)
        threading.Thread(target=fil, daemon=True).start()

    def arreter(self):
        self.vivant = False


# ═════════════════════════════════════════════════════════════════════════════
# THE IQ SLICE RECORDER
# ═════════════════════════════════════════════════════════════════════════════
def _racine():
    """The home of the bench (root's: the bridge writes ~/record.cfile as root)."""
    return "/root" if os.path.isdir("/root") and os.access("/root", os.X_OK) else os.path.expanduser("~")


REC_DL = os.environ.get("PONT_AIRREC_DL_PATH") or os.path.join(_racine(), "record.cfile")
REC_UL = os.environ.get("PONT_AIRREC_UL_PATH") or os.path.join(_racine(), "record_ul.cfile")
REC_FS = 1083333                # 26e6 / 24: 4 samples per symbol
REC_OCTETS = 8                  # complex64
REC_MODES = ("BCCH", "BCCH_SDCCH4", "SDCCH8", "TCHF", "TCHH")
REC_SOURCES = {"sdcch": {"m": "BCCH_SDCCH4", "t": 0}, "tch": {"m": "TCHF", "t": 2}}


def _taille(f):
    try:
        return os.path.getsize(f) if f else 0
    except OSError:
        return 0


class Enregistreur:
    """A SLICE of the continuous record of the bridge (one file per direction, the 8 timeslots in
    it), taken by OFFSETS: the size of the file at start and at stop. Nothing is copied while it
    runs; the result gives the dd that extracts the slice and the grgsm_decode commands.
    ⚠️ Not a capture of the air: the IQ is REBUILT from the bits (no noise, no real ToA)."""

    def __init__(self, sur, reseau=None, arfcn=None):
        self.sur, self.reseau = sur, reseau
        self.arfcn = arfcn or arfcn_du_banc
        self.cour = None

    # [2026-12-15] THE LAST SLICE, per direction ("dl", "ul"): what osmo-web gives to download
    # (/api/cfile) - the same bytes as the dd of the result, without a shell on the bench.
    dernieres = {}

    def etat(self):
        c = self.cour
        if not c:
            return {"running": False}
        return {"running": True, "source": c["source"], "bytes": max(0, _taille(c["dl"]) - c["dl0"]),
                "seconds": round(time.time() - c["t0"]), "path": c["dl"]}

    def demarrer(self, source="sdcch", m=None, t=None, kc=None):
        if self.cour:
            self.sur("rec_error", {"msg": "enregistrement deja en cours"})
            return
        cfg = REC_SOURCES.get(source, REC_SOURCES["sdcch"])
        if not os.path.exists(REC_DL):
            self.sur("rec_error", {"msg": "%s absent : le pont n enregistre pas l air (PONT_AIRREC=0, pont arrete, ou disque "
                                          "plein). Sans lui : « grgsm capture FICHIER » prend l air sur la radio." % REC_DL})
            return
        oct_ = re.findall(r"[0-9a-fA-F]{2}", kc or "")
        self.cour = {"source": source, "m": m if m in REC_MODES else cfg["m"],
                     "t": int(t) if isinstance(t, int) and 0 <= t <= 7 else cfg["t"],
                     "kc": "".join(oct_[:8]).lower() if len(oct_) >= 8 else "", "t0": time.time(),
                     "dl": REC_DL, "dl0": self._aligne(_taille(REC_DL)),
                     "ul": REC_UL if os.path.exists(REC_UL) else None, "ul0": self._aligne(_taille(REC_UL))}
        c = self.cour

        def fil():
            while self.cour is c:
                self.sur("rec_status", self.etat())
                time.sleep(1)
        threading.Thread(target=fil, daemon=True).start()

    @staticmethod
    def _aligne(n):
        return n - n % REC_OCTETS

    def _tranche(self, f, debut, sens, horo):
        fin = self._aligne(_taille(f))
        if not f or fin <= debut:
            return None
        n = self._aligne(fin - debut)
        sortie = os.path.join(os.path.dirname(f), "slice_%s_%s.cfile" % (sens, horo))
        # bs=8M + iflag=*_bytes: without iflag, skip would count in BLOCKS of 8 MB
        return {"src": f, "start": debut, "len": n, "out": sortie, "seconds": round(n / REC_OCTETS / REC_FS, 1),
                "dd": "dd if=%s bs=8M iflag=skip_bytes,count_bytes skip=%d count=%d status=progress of=%s" % (f, debut, n, sortie)}

    def _kc(self, c):
        if c["kc"]:
            return {"present": True, "algo": 1, "compact": c["kc"], "manual": True, "cache": False}
        r = self.reseau.kc_lu() if self.reseau else None
        if r and r["algo"] and any(r["kc"]):
            return {"present": True, "algo": r["algo"], "compact": r["kc"].hex(), "manual": False, "cache": False}
        k = self.reseau.dernier_kc if self.reseau else None
        if k:       # the Kc is erased at idle: the last REAL one keeps the « deciphered » command usable
            return {"present": True, "algo": k["algo"], "compact": k["spaced"].replace(" ", ""), "manual": False, "cache": True}
        return {"present": False, "algo": 0, "compact": "", "manual": False, "cache": False}

    def _cmds(self, f, kc, c):
        if not f:
            return "", ""
        base = "grgsm_decode -m %s -t %d -a %s -s %d%s -c %s -v" % (c["m"], c["t"], self.arfcn(), REC_FS,
                                                                    " -d FR" if c["m"].startswith("TCH") else "", f)
        return base + " -p", (base + " -e %d -k %s" % (kc["algo"], kc["compact"]) if kc["present"]
                              else base + "   # Kc absent : une session chiffree d abord, puis enregistrer de nouveau")

    def arreter(self, note=""):
        c, self.cour = self.cour, None
        if not c:
            self.sur("rec_status", {"running": False})
            return
        horo = time.strftime("%Y%m%d%H%M%S")
        dl, ul = self._tranche(c["dl"], c["dl0"], "dl", horo), self._tranche(c["ul"], c["ul0"], "ul", horo)
        Enregistreur.dernieres = {k: v for k, v in (("dl", dl), ("ul", ul)) if v}
        kc = self._kc(c)
        chif, clair = self._cmds(dl and dl["out"], kc, c)
        chif_ul, clair_ul = self._cmds(ul and ul["out"], kc, c)
        self.sur("rec_result", {
            "path": dl["out"] if dl else "(rien enregistre)", "bytes": dl["len"] if dl else 0,
            "seconds": dl["seconds"] if dl else 0, "srcFile": dl["src"] if dl else "", "offset": dl["start"] if dl else 0,
            "ddCmd": dl["dd"] if dl else "", "cpCmd": "", "pathUl": ul["out"] if ul else "",
            "bytesUl": ul["len"] if ul else 0, "ddCmdUl": ul["dd"] if ul else "", "cpCmdUl": "",
            "source": c["source"], "mode": c["m"], "timeslot": c["t"], "kcPresent": kc["present"], "kcAlgo": kc["algo"],
            "kc": kc["compact"], "kcFromCache": kc["cache"], "kcManual": kc["manual"],
            "cmdCiphered": chif, "cmdDeciphered": clair, "cmdUlCiphered": chif_ul, "cmdUlDeciphered": clair_ul,
            "note": note, "dlUrl": "api/cfile?sens=dl&h=" + horo if dl else "", "dlUrlUl": "api/cfile?sens=ul&h=" + horo if ul else "",
            "hint": "1. extraire la tranche  2. decoder. DESCENDANT = ce que la BTS emet (SMS MT), MONTANT = ce que le mobile "
                    "emet (SMS MO). grgsm_decode ne demodule PAS le montant (il se cale sur FCCH/SCH, descendants) : pour "
                    "lire le MO, le GSMTAP du pont (udp/4729) donne la L2 deja decodee. L IQ est RECONSTRUITE a partir des "
                    "bits (ni bruit, ni ToA reelle) : rejeu fidele aux BITS, pas une capture d air."})
        self.sur("rec_status", {"running": False})


# ═════════════════════════════════════════════════════════════════════════════
# THE SPECTRA: the air as gr-gsm receives it
# ═════════════════════════════════════════════════════════════════════════════
# [2026-12-14] The spectra are those of THE RADIO OF THE INTERFACE (interface/pont/radio.py): an
# rtl_tcp server on 127.0.0.1:1234 that gives the air of the bench as I/Q, each carrier at its
# place - what the command « grgsm » hands to grgsm_capture, grgsm_livemon, grgsm_decode. This
# reader is one more rtl_tcp client: it tunes the downlink carrier of the cell (and the uplink
# one), asks for 1 MS/s like grgsm, and computes the Welch PSD. (Before: the IQ FIFOs of the
# bridge, a side door only the web console knew.)
RADIO_PORT = int(os.environ.get("RADIO_PORT", "1234"))
RADIO_LOG = os.path.join(os.environ.get("INTERFACE_RUN", "/tmp/interface"), "radio.log")
RADIO_FS = int(os.environ.get("GRGSM_RATE", "1000000"))
FFT_NFFT, FFT_NSEG = 1024, 16
# the uplink: phones transmit one timeslot in eight, and an instance of the air only part of the frames:
# 16 segments (16 ms, 3.5 frames) often held no burst at all. It is read on 128 segments (130 ms,
# 28 frames), and only the segments that hold a burst are averaged.
FFT_NSEG_UL = 128
FFT_TAU_S = 0.4                 # the average in TIME: a time constant, not a number of images
FFT_MUET_S = 3.0


def arfcn_du_banc():
    c = cellule()
    return str(c[0]) if c else "1"


def cellule():
    """(ARFCN, downlink MHz, uplink MHz) of the cell the radio announced in its log, else None."""
    try:
        with open(RADIO_LOG, errors="replace") as f:
            m = re.findall(r"cellule ARFCN (\d+) .*descendant ([\d.]+) MHz, montant ([\d.]+) MHz", f.read())
    except OSError:
        return None
    return (int(m[-1][0]), float(m[-1][1]), float(m[-1][2])) if m else None


class _Ecoute(threading.Thread):
    """One rtl_tcp client of the radio, tuned on `mhz`: it reads WITHOUT PAUSE (the radio paces
    every client on its sendall: a client that stops reading would hold the others back) and
    keeps the last samples."""

    def __init__(self, mhz):
        super().__init__(daemon=True)
        self.mhz, self.vivant, self.erreur = mhz, True, ""
        self.buf = bytearray()
        self.t = time.time()
        self.verrou = threading.Lock()
        self.sk = None

    def run(self):
        garde = FFT_NFFT * max(FFT_NSEG, FFT_NSEG_UL) * 2
        try:
            self.sk = sk = socket.create_connection(("127.0.0.1", RADIO_PORT), 2)
            sk.settimeout(2)
            tete = b""
            while len(tete) < 12:           # « RTL0 », tuner, gains
                c = sk.recv(12 - len(tete))
                if not c:
                    raise OSError("la radio a ferme la connexion")
                tete += c
            import struct
            sk.sendall(struct.pack(">BI", 0x02, RADIO_FS) + struct.pack(">BI", 0x01, int(round(self.mhz * 1e6))))
            while self.vivant:
                try:
                    c = sk.recv(1 << 16)
                except socket.timeout:
                    continue
                if not c:
                    raise OSError("la radio a ferme la connexion")
                with self.verrou:
                    self.buf += c
                    trop = len(self.buf) - garde
                    if trop > garde:
                        del self.buf[:trop - (trop & 1)]    # an even count leaves: I and Q stay paired
                    self.t = time.time()
        except OSError as e:
            self.erreur = "radio de l interface (rtl_tcp 127.0.0.1:%d) : %s" % (RADIO_PORT, e.strerror or e)
        self.vivant = False
        try:
            self.sk.close()
        except (OSError, AttributeError):
            pass


class Spectres:
    """The two carriers of the cell, read on the radio of the interface: « dl » (what the BTS
    emits) and « ul » (what the phones emit). psd(id) gives the Welch PSD (Hanning window, 16
    segments of 1024 points, then an exponential average in time). fermer() leaves the radio:
    nothing is modulated for us while the page is hidden."""
    NOMS = {"dl": "Descendant : ce que la BTS emet", "ul": "Montant : ce que les telephones emettent"}

    def __init__(self):
        import numpy                        # ImportError: the caller says « apt install python3-numpy »
        self.np = numpy
        self.fenetre = numpy.hanning(FFT_NFFT)
        self.ecoutes = {}                   # id -> _Ecoute
        self.moy = {}                       # id -> (array, time)
        self.verrou = threading.Lock()

    def sources(self):
        c = cellule()
        return {"cellule": {"arfcn": c[0], "dl": c[1], "ul": c[2]} if c else None, "radio": self.radio_la(),
                "sources": [{"id": k, "label": v, "mhz": c[1 if k == "dl" else 2] if c else None,
                             "chemin": "rtl_tcp=127.0.0.1:%d" % RADIO_PORT} for k, v in self.NOMS.items()]}

    def radio_la(self):
        """Is the radio of the interface listening? Read in /proc/net/tcp, NOT by connecting: the
        radio takes every connection as a receiver and builds its I/Q for it, so that a test by
        connection, asked at every refresh of the page, gave it five ghost clients a second."""
        if any(e.vivant and not e.erreur for e in self.ecoutes.values()):
            return True
        try:
            with open("/proc/net/tcp") as f:
                return any(l.split()[1].endswith(":%04X" % RADIO_PORT) and l.split()[3] == "0A" for l in list(f)[1:])
        except (OSError, IndexError):
            return False

    def fermer(self):
        with self.verrou:
            for e in self.ecoutes.values():
                e.vivant = False
            self.ecoutes, self.moy = {}, {}

    def psd(self, ident):
        """{"label", "arfcn", "mhz", "rate", "freqs" (kHz around the carrier), "psd" (dB)} or
        {"error", "label"}."""
        np, nom = self.np, self.NOMS.get(ident, ident)
        if ident not in self.NOMS:
            return {"error": "source inconnue (%s)" % ident, "label": nom}
        c = cellule()
        if not c:
            return {"error": "la radio de l interface n a pas encore vu la cellule (banc arrete ? %s)" % RADIO_LOG, "label": nom}
        mhz = c[1] if ident == "dl" else c[2]
        with self.verrou:
            e = self.ecoutes.get(ident)
            if e is None or not e.vivant or e.mhz != mhz:
                erreur = e.erreur if e is not None and e.mhz == mhz else ""
                if e is not None:
                    e.vivant = False
                e = self.ecoutes[ident] = _Ecoute(mhz)
                e.start()
                self.moy.pop(ident, None)
                return {"error": erreur or "accord sur %.1f MHz..." % mhz, "label": nom}
            with e.verrou:
                brut, muet = bytes(e.buf), time.time() - e.t
            if muet > FFT_MUET_S:
                e.vivant = False            # a radio restarted meanwhile: the next call tunes again
                self.moy.pop(ident, None)
                return {"error": "la radio ne donne plus rien depuis %d s (le banc tourne-t-il ?)" % round(muet), "label": nom}
            n = min(len(brut) // (2 * FFT_NFFT), FFT_NSEG_UL if ident == "ul" else FFT_NSEG)
            if not n:
                return {"error": "flux pas encore pret", "label": nom}
            fin = len(brut) - (len(brut) & 1)       # the buffer starts on an I: pairs are counted from its start
            o = np.frombuffer(brut[fin - n * 2 * FFT_NFFT:fin], dtype=np.uint8)
            o = (o.astype(np.float32) - 127.5) / 127.5
            iq = (o[0::2] + 1j * o[1::2]).reshape(n, FFT_NFFT)
            # 8-bit samples rest on 127 or 128, never on 127.5: a silent carrier (a phone that does not
            # transmit) would show that offset as a spike on the centre. The mean is taken out.
            iq = iq - iq.mean()
            ps = np.abs(np.fft.fftshift(np.fft.fft(iq * self.fenetre, axis=1), axes=1)) ** 2
            if ident == "ul":
                e = ps.sum(axis=1)                 # the segments with a burst stand far above the noise
                avec = e > 8 * np.median(e)
                p = ps[avec].mean(axis=0) if avec.any() else ps.mean(axis=0)
            else:
                p = ps.mean(axis=0)
            db = 10 * np.log10(p + 1e-12)
            now, avant = time.time(), self.moy.get(ident)
            if avant is not None and now - avant[1] <= 5 * FFT_TAU_S:   # in dB: the scale the eye reads
                a = math.exp(-(now - avant[1]) / FFT_TAU_S)
                db = avant[0] * a + db * (1 - a)
            self.moy[ident] = (db, now)
        return {"label": nom, "arfcn": c[0], "mhz": mhz, "rate": RADIO_FS,
                "freqs": [round((k - FFT_NFFT // 2) * RADIO_FS / FFT_NFFT / 1e3, 1) for k in range(FFT_NFFT)],
                "psd": [round(float(x), 2) for x in db]}


def palette_turbo():
    """256 (r, g, b) in 0..255, from the weakest to the strongest: the waterfall's colours."""
    pts = [(0.19, 0.07, 0.23), (0.27, 0.45, 0.91), (0.10, 0.84, 0.80), (0.64, 0.99, 0.24),
           (0.98, 0.73, 0.22), (0.93, 0.30, 0.07), (0.48, 0.02, 0.01)]
    out = []
    for i in range(256):
        t = i / 255 * (len(pts) - 1)
        k = min(int(t), len(pts) - 2)
        f = t - k
        out.append(tuple(int(255 * (pts[k][j] * (1 - f) + pts[k + 1][j] * f)) for j in range(3)))
    return out


_SPECTRES = None


def spectres():
    """THE Spectres of this process. ImportError when numpy is missing."""
    global _SPECTRES
    if _SPECTRES is None:
        _SPECTRES = Spectres()
    return _SPECTRES
