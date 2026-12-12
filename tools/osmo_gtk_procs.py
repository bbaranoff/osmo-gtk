# osmo_gtk_procs.py - the processes of the bench: pids, instances, the root helper, VTY.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time

from osmo_gtk_banc import INTERFACE_DIR, OSMO_ALL_DIR, PORT, RUNDIR, RUN_SH  # noqa: E402


# ── the chain ────────────────────────────────────────────────────────────────
# [2026-12-11] The steps of the PPA bench: a pid file of interface for the bridge, else the
# process name (osmo-all writes no pid file; dspcon starts c54x_exe, qosmocon starts QEMU).
ETAPE_PIDS = {"pont": (os.path.join(INTERFACE_DIR, "pont.pid"),)}


ETAPE_NOMS = {"dsp": ("c54x_exe",), "qemu": ("qemu-system-arm",), "osmocon": ("qosmocon", "osmocon"),
              "mobile": ("mobile", "ccch_scan")}


def _pid_vivant(fichier):
    """The pid of a pid file if it lives. The bench runs as ROOT and this window as the desktop
    user: kill(pid, 0) then fails with EPERM, which means "it exists"."""
    try:
        with open(fichier) as f:
            p = int(f.read().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(p, 0)
    except PermissionError:
        return p
    except OSError:
        return None
    return p


def pid_de(n, instance=1):
    """Pid of step n (dsp, qemu, osmocon, mobile, pont) if it lives: the pid files of interface
    (and of the old RUNDIR when a bench from before wrote them), else the process name."""
    fichiers = list(ETAPE_PIDS.get(n, ())) if instance == 1 else []
    fichiers.append(os.path.join(RUNDIR if instance == 1 else "/tmp/c54x-pont%d" % instance, n + ".pid"))
    for f in fichiers:
        p = _pid_vivant(f)
        if p:
            return p
    if instance != 1:
        return None
    for nom in ETAPE_NOMS.get(n, ()):
        p = pid_proc_pid(nom)
        if p:
            return p
    return None


def _unix_ecoute(chemin):
    """A unix socket listens on that path (/proc/net/unix, readable by everyone)."""
    try:
        with open("/proc/net/unix") as f:
            return any(l.rstrip().endswith(" " + chemin) and l.split()[3] == "00010000" for l in f)
    except (OSError, IndexError):
        return False


def _tcp_ecoute(port):
    """127.0.0.1:port (or any address) listens (/proc/net/tcp, state 0A)."""
    try:
        with open("/proc/net/tcp") as f:
            return any(l.split()[1].endswith(":%04X" % port) and l.split()[3] == "0A" for l in f.readlines()[1:])
    except (OSError, IndexError):
        return False


def instance_vivante(n):
    """[2026-12-11] Instance n >= 2 of the PPA bench (interface instance N, in its own mount namespace,
    as root): its DSP socket or its L1CTL socket listens."""
    return _unix_ecoute("/tmp/calypso_dsp%d.sock" % n) or _unix_ecoute("/tmp/osmocom_l2_%d" % n)


def journal_etape(n):
    """The log of step n on the PPA bench (osmo-all, interface), else the old RUNDIR one."""
    cands = {"dsp": [os.path.join(OSMO_ALL_DIR, "dspcon.log")],
             "qemu": [os.path.join(OSMO_ALL_DIR, "qosmocon.log"), "/tmp/calypso/logs/qemu.log"],
             "osmocon": [os.path.join(OSMO_ALL_DIR, "qosmocon.log"), "/tmp/calypso/logs/osmocon.log"],
             "mobile": [os.path.join(OSMO_ALL_DIR, "mobile.log"), "/tmp/calypso/logs/mobile.log"],
             "pont": [os.path.join(INTERFACE_DIR, "pont.log")]}.get(n, [])
    cands.append(os.path.join(RUNDIR, n + ".log"))
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


def snr_du_banc():
    p = pid_de("dsp")
    if not p:
        return None
    try:
        with open("/proc/%d/environ" % p, "rb") as f:
            for kv in f.read().split(b"\0"):
                if kv.startswith(b"CALYPSO_BSP_SNR_DB="):
                    return float(kv.split(b"=", 1)[1])
    except (OSError, ValueError):
        pass
    return None


def commande_chaine(args, brut=None):
    """argv + env: args = [] runs steps 1, b, 2, 3, 5 (no mobile), else run.sh <args>;
    brut: that argv as is (as root, like run.sh)."""
    env = {"PONT": "1", "PONT_DSP_COPIES": "6762 %d" % PORT}
    if brut:
        base = list(brut)
    elif args:
        base = ["bash", RUN_SH] + args
    else:
        r = RUN_SH.replace("'", "")
        base = ["bash", "-c", "set -e; for e in 1 b 2 3 5; do bash '%s' --step $e; done" % r]
    return base, env


# ── ONE privilege elevation for the whole window ─────────────────────────────
# Started as the desktop user, the window asks for the root password ONCE
# (pkexec, at start or at the first root action): pkexec runs ONE helper,
# HELPER below, which then runs every root action of the window - chain, full
# start, stop, mobile, install.sh, tests, Kconfig save, the notebook kernel -
# and streams their output back. Protocol on its stdin/stdout, one JSON per
# line: {"id", "argv", "env", "cwd", "stdin"} starts a job, {"id", "in"} feeds
# its stdin, {"id", "signal"} signals its process group; back come {"id", "l"}
# (an output line) and {"id", "rc"} (the end). Jobs run in their own session:
# closing the window does not stop a bench it started. Only this window's own
# pipe reaches the helper.
HELPER = r'''
import json, os, subprocess, sys, threading
verrou = threading.Lock()
jobs, attente = {}, {}


def envoyer(d):
    with verrou:
        sys.stdout.write(json.dumps(d) + "\n")
        sys.stdout.flush()


def tache(j, argv, env, cwd, entree):
    try:
        p = subprocess.Popen(argv, env=env, cwd=cwd or "/", stdin=subprocess.PIPE if entree else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        envoyer({"id": j, "l": "echec : %s\n" % e})
        envoyer({"id": j, "rc": 127})
        return
    with verrou:
        jobs[j] = p
        for t in attente.pop(j, []):
            try:
                p.stdin.write(t.encode())
                p.stdin.flush()
            except OSError:
                pass
    for b in iter(p.stdout.readline, b""):
        envoyer({"id": j, "l": b.decode("utf-8", "replace")})
    rc = p.wait()
    with verrou:
        jobs.pop(j, None)
    envoyer({"id": j, "rc": rc})


base = dict(os.environ)
base["PATH"] = base.get("PATH") or "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
base.setdefault("HOME", "/root")
envoyer({"pret": os.geteuid()})
for ligne in sys.stdin:
    try:
        m = json.loads(ligne)
    except ValueError:
        continue
    j = m.get("id")
    if "argv" in m:
        env = dict(base)
        env.update(m.get("env") or {})
        threading.Thread(target=tache, args=(j, m["argv"], env, m.get("cwd"), m.get("stdin")), daemon=True).start()
    elif "in" in m:
        with verrou:
            p = jobs.get(j)
            if p is None:
                attente.setdefault(j, []).append(m["in"])
                continue
        try:
            p.stdin.write(m["in"].encode())
            p.stdin.flush()
        except OSError:
            pass
    elif "signal" in m:
        with verrou:
            p = jobs.get(j)
        if p:
            try:
                os.killpg(p.pid, m["signal"])
            except OSError:
                pass
'''


class Racine:
    """The root helper, seen from the window (see HELPER)."""

    def __init__(self):
        self.p = None
        self.ok = os.geteuid() == 0
        self.cb = {}
        self.n = 0
        self.lock = threading.Lock()
        self.debut = threading.Lock()
        self.pret = threading.Event()

    def disponible(self):
        return os.geteuid() == 0 or (self.ok and self.p is not None and self.p.poll() is None)

    def demarrer(self):
        """BLOCKING (call it from a thread): the pkexec password, once. True when root is there."""
        with self.debut:
            if self.disponible():
                return True
            pk = shutil.which("pkexec")
            if not pk:
                return False
            self.ok = False
            self.pret.clear()
            try:
                p = subprocess.Popen([pk, "/usr/bin/python3", "-u", "-c", HELPER], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError:
                return False
            self.p = p
            threading.Thread(target=self._lire, args=(p,), daemon=True).start()
            self.pret.wait(900)
            return self.ok

    def _lire(self, p):
        for b in p.stdout:
            try:
                m = json.loads(b)
            except ValueError:
                continue
            if "pret" in m:
                self.ok = m["pret"] == 0
                self.pret.set()
                continue
            c = self.cb.get(m.get("id"))
            if not c:
                continue
            if "l" in m:
                c[0](m["l"])
            elif "rc" in m:
                self.cb.pop(m["id"], None)
                c[1](m["rc"])
        self.ok = False                 # refused, or the helper is gone
        self.pret.set()
        for c in list(self.cb.values()):
            c[1](126)
        self.cb.clear()

    def _envoyer(self, d):
        with self.lock:
            self.p.stdin.write((json.dumps(d) + "\n").encode())
            self.p.stdin.flush()

    def lancer(self, argv, env, cwd, ligne, fin, stdin=False):
        with self.lock:
            self.n += 1
            j = self.n
        self.cb[j] = (ligne, fin)
        try:
            self._envoyer({"id": j, "argv": list(argv), "env": env, "cwd": cwd, "stdin": stdin})
        except (OSError, ValueError):
            self.cb.pop(j, None)
            fin(126)
        return Distant(self, j)


class Distant:
    """A job of the root helper."""

    def __init__(self, r, j):
        self.r, self.j = r, j

    def ecrire(self, t):
        self.r._envoyer({"id": self.j, "in": t})

    def signal(self, sig):
        try:
            self.r._envoyer({"id": self.j, "signal": int(sig)})
        except (OSError, ValueError):
            pass


class Local:
    """A job run directly (window already root, or no root needed)."""

    def __init__(self, p):
        self.p = p

    def ecrire(self, t):
        self.p.stdin.write(t.encode())
        self.p.stdin.flush()

    def signal(self, sig):
        try:
            os.killpg(self.p.pid, sig)
        except OSError:
            pass


def executer(racine, argv, env, cwd, ligne, fin, root=False, stdin=False):
    """Runs argv, as root through `racine` when asked (and the window is not root). ligne(text) per
    output line, fin(rc) at the end, both from a thread. BLOCKING the first time (password): call it
    from a thread. Returns a handle (.ecrire, .signal) or None."""
    if root and os.geteuid() != 0:
        if not racine.demarrer():
            ligne("root refuse (mot de passe) ou pkexec absent : action non lancee\n")
            fin(126)
            return None
        return racine.lancer(argv, env, cwd, ligne, fin, stdin)
    try:
        p = subprocess.Popen(argv, env=dict(os.environ, **env), cwd=cwd, stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as e:
        ligne("echec : %s\n" % e)
        fin(127)
        return None

    def suivre():
        for b in p.stdout:
            ligne(b.decode("utf-8", "replace"))
        fin(p.wait())
    threading.Thread(target=suivre, daemon=True).start()
    return Local(p)


def port_mobile():
    # [2026-12-11] osmo-all starts mobile -c ~/.osmocom/bb/mobile.cfg (root's); run.sh had its own
    cfg = os.environ.get("MOBILE_CFG") or next(
        (c for c in (os.path.join(os.path.dirname(RUN_SH), "mobile_pont.cfg"), "/root/.osmocom/bb/mobile.cfg",
                     os.path.expanduser("~/.osmocom/bb/mobile.cfg")) if os.access(c, os.R_OK)), "")
    try:
        with open(cfg) as f:
            for l in f:
                m = re.match(r"\s*bind 127\.0\.0\.1 (\d+)", l)
                if m:
                    return int(m.group(1))
    except OSError:
        pass
    return 4247


# WHICH PROCESSES LIVE: ONE scan of /proc/*/comm every 2 s, in a background
# thread (about 20 ms), instead of one pgrep per daemon in the GTK loop (12
# pgrep = 0.46 s, twice every 2 s: the window stalled, and so did the desktop's
# few cpus once isoler.sh had reserved the others).
_PROCS = {"noms": set(), "parti": False}


def _scan_procs():
    pids = {}
    try:
        ds = os.listdir("/proc")
    except OSError:
        ds = []
    for d in ds:
        if d.isdigit():
            try:
                with open("/proc/%s/comm" % d) as f:
                    pids.setdefault(f.read().strip(), int(d))
            except OSError:
                pass
    _PROCS["pids"] = pids
    _PROCS["noms"] = set(pids)


def _veilleur_procs():
    while True:
        _scan_procs()
        time.sleep(2)


def _procs_partis():
    if not _PROCS["parti"]:
        _PROCS["parti"] = True
        _scan_procs()      # the first answer is right, not "nothing runs" for 2 s
        threading.Thread(target=_veilleur_procs, daemon=True).start()


def pid_proc(nom):
    """True when a process of that name (comm, 15 characters) lives."""
    _procs_partis()
    return nom[:15] in _PROCS["noms"]


def pid_proc_pid(nom):
    """The (lowest) pid of a process of that name, else None."""
    _procs_partis()
    return _PROCS.get("pids", {}).get(nom[:15])


def vty(port, commandes, delai=3.0):
    """Runs the commands on the Osmocom VTY 127.0.0.1:port (after "enable"), returns the text."""
    invite = re.compile(rb"\r?\n?[\w.-]+(\([\w-]+\))?[>#] $")

    def lire(sk):
        buf = b""
        fin = time.monotonic() + delai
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
            sorties = []
            for c in ["enable"] + list(commandes):
                sk.sendall(c.encode() + b"\n")
                r = lire(sk)
                if c != "enable":
                    sorties.append(r)
            sk.sendall(b"exit\n")
    except OSError as e:
        return "VTY %d : %s\n" % (port, e)
    txt = b"".join(sorties).decode("utf-8", "replace").replace("\r", "")
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", txt)
