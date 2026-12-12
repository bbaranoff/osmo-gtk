# osmo_gtk_journaux.py - the logs: tails, colours (ANSI, heuristics), the scrolling log, the sources.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import subprocess

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib  # noqa: E402

from osmo_gtk_banc import CORE, CORE_LOGS, INTERFACE_DIR  # noqa: E402
from osmo_gtk_procs import journal_etape  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


def queue(chemin, n=300, ansi=False):
    """The last n lines of a file; ansi: keep the colour codes (the coloured log views read them)."""
    try:
        with open(chemin, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200000))
            lignes = f.read().decode("utf-8", "replace").splitlines()[-n:]
        t = "\n".join(lignes) + "\n"
        return t if ansi else re.sub(r"\x1b\[[0-9;]*m", "", t)
    except OSError:
        return None


# ── LOG COLOURS ──────────────────────────────────────────────────────────────
# The log views (Journaux, Core, L23, Tests) are dark, like a terminal. A line
# that carries ANSI colour codes (the Osmocom log files) is shown with THEM;
# the others (journalctl, the bench, the tests) are coloured from what they
# say. colorer() runs in the worker thread: the GTK loop only inserts.
C_GRIS, C_ATTENUE, C_TEXTE = style.tm("#7f849c"), style.tm("#585b70"), style.tm("#cdd6f4")


C_ROUGE, C_JAUNE, C_VERT, C_ORANGE = style.tm("#f38ba8"), style.tm("#f9e2af"), style.tm("#a6e3a1"), style.tm("#fab387")


C_CYAN, C_BLEU, C_VIOLET, C_ROSE = style.tm("#89dceb"), style.tm("#89b4fa"), style.tm("#cba6f7"), style.tm("#f5c2e7")


_ANSI_BASE = [style.tm("#45475a"), style.tm("#f38ba8"), style.tm("#a6e3a1"), style.tm("#f9e2af"), style.tm("#89b4fa"), style.tm("#f5c2e7"), style.tm("#94e2d5"), style.tm("#bac2de"),
              style.tm("#585b70"), style.tm("#f38ba8"), style.tm("#a6e3a1"), style.tm("#f9e2af"), style.tm("#89b4fa"), style.tm("#f5c2e7"), style.tm("#94e2d5"), style.tm("#ffffff")]


def _ansi256(n):
    if n < 16:
        return _ANSI_BASE[n]
    if n < 232:
        n -= 16
        v = [0, 95, 135, 175, 215, 255]
        r, g, b = v[n // 36], v[n // 6 % 6], v[n % 6]
        # the dark cube colours (osmocom's 38;5;23) would vanish on a dark background: lightened
        if r + g + b < 200:
            r, g, b = (min(255, x + 90) for x in (r, g, b))
        return "#%02x%02x%02x" % (r, g, b)
    g = 8 + 10 * (n - 232)
    return "#%02x%02x%02x" % ((max(g, 110),) * 3)


def _ansi(ligne):
    """[(text, colour, bold)] of a line with SGR codes."""
    out, coul, gras = [], None, False
    for i, morceau in enumerate(re.split(r"\x1b\[([0-9;]*)m", ligne)):
        if i % 2 == 0:
            if morceau:
                out.append((morceau, coul, gras))
            continue
        codes = [int(c) for c in morceau.split(";") if c.isdigit()] or [0]
        k = 0
        while k < len(codes):
            c = codes[k]
            if c == 0:
                coul, gras = None, False
            elif c == 1:
                gras = True
            elif c == 22:
                gras = False
            elif 30 <= c <= 37:
                coul = _ANSI_BASE[c - 30 + (8 if gras else 0)]
            elif 90 <= c <= 97:
                coul = _ANSI_BASE[c - 90 + 8]
            elif c == 39:
                coul = None
            elif c == 38 and k + 2 < len(codes) and codes[k + 1] == 5:
                coul = _ansi256(codes[k + 2])
                k += 2
            elif c == 38 and k + 4 < len(codes) and codes[k + 1] == 2:
                coul = "#%02x%02x%02x" % tuple(codes[k + 2:k + 5])
                k += 4
            k += 1
    return out


# (regex, colour, bold), applied in order: a later rule wins on the characters it covers
_REGLES = [
    (re.compile(r"0x[0-9a-fA-F]+"), C_ATTENUE, False),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), C_BLEU, False),
    (re.compile(r"\b[\w./-]+\.(?:c|h|py|sh|cpp):\d+\b"), C_BLEU, False),
    (re.compile(r"<[0-9a-f]{4}>"), C_VIOLET, False),
    (re.compile(r"\b(?:IMSI|MSISDN|TMSI)[-=:][\w-]+|\b\d{15}\b"), C_ROSE, False),
    (re.compile(r"\bDEBUG\b"), C_GRIS, False),
    (re.compile(r"\bINFO\b"), C_VERT, False),
    (re.compile(r"\b(?:NOTICE|WARNING|WARN|warning)\b"), C_JAUNE, True),
    (re.compile(r"\b(?:Started|Starting|Reached|connected|accept\(\)ed|successful(?:ly)?|OK|ok|PASS(?:ED)?|DECODED)\b"), C_VERT, False),
    (re.compile(r"\b(?:Stopping|Stopped|Deactivated|Terminating|Scheduled restart|restart counter is at \d+|signal=\d+)"), C_ORANGE, False),
    (re.compile(r"\b(?:ERROR|FATAL|CRITICAL|Error|error|Failed|failed|FAILURE|FAILED|FAIL|Traceback|exit-code|"
                r"refused|timeout|TIMEOUT|segfault|Aborted|KO)\b|status=[1-9]\d*"), C_ROUGE, True),
    (re.compile(r"\[ OK \]|\[ +OK +\]|● ok|✓"), C_VERT, True),
    (re.compile(r"\[SKIP\]|\[ \.\. \]"), C_GRIS, False),
    (re.compile(r"\[FAIL\]|\[ KO \]|\[ECHEC\]|✗"), C_ROUGE, True),
    (re.compile(r"^\[fin, code 0\]$"), C_VERT, True),
    (re.compile(r"^\[fin, code [1-9]\d*\]$"), C_ROUGE, True),
    (re.compile(r"^\$ .*"), C_CYAN, True),
]


# a journalctl line: "nov. 23 15:06:38.566241 acer osmo-hlr[3320910]: message"
_JOURNAL = re.compile(r"^(\S+\.? \d+ \d\d:\d\d:\d\d(?:\.\d+)?) (\S+) ([^\s\[:]+)(\[\d+\])?: ")


_HORO = re.compile(r"^(?:\d{17}|\d{4}-\d\d-\d\d[ T][\d:.]+|\d\d:\d\d:\d\d(?:\.\d+)?) ")


_TALLOC = re.compile(r"full talloc report|contains +\d+ bytes in +\d+ blocks")


def _heuristique(ligne):
    n = len(ligne)
    coul = [None] * n
    gras = [False] * n

    def poser(a, b, c, g=False):
        for k in range(a, min(b, n)):
            coul[k] = c
            gras[k] = g
    debut = 0
    m = _JOURNAL.match(ligne)
    if m:
        poser(m.start(1), m.end(1), C_GRIS)
        poser(m.start(2), m.end(2), C_ATTENUE)
        poser(m.start(3), m.end(3), C_CYAN, True)
        if m.group(4):
            poser(m.start(4), m.end(4), C_ATTENUE)
        debut = m.end()
    h = _HORO.match(ligne[debut:])
    if h:
        poser(debut, debut + h.end(), C_GRIS)
    if _TALLOC.search(ligne, debut):
        poser(debut, n, C_ATTENUE)          # the memory report printed at every clean exit
    else:
        for rx, c, g in _REGLES:
            for mm in rx.finditer(ligne, debut):
                poser(mm.start(), mm.end(), c, g)
    out, k = [], 0
    while k < n:
        j = k
        while j < n and coul[j] == coul[k] and gras[j] == gras[k]:
            j += 1
        out.append((ligne[k:j], coul[k], gras[k]))
        k = j
    return out


def _vers_la_fin_tv(t):
    """Shows the end of the TextView t -- only while it follows (style.Molette: the wheel up stops it,
    the wheel back to the bottom resumes it). The end is posed again once GTK is idle: right after
    set_text the line heights are not known yet (measured: idle -> bottom, scroll_to_iter -> top)."""
    style.molette(t).bas()


def colorer(txt):
    """[(text, colour or None, bold)] for a whole text, line by line, newlines included."""
    segs = []
    for ligne in txt.split("\n"):
        segs.extend(_ansi(ligne) if "\x1b[" in ligne else _heuristique(ligne))
        segs.append(("\n", None, False))
    if segs:
        segs.pop()
    return segs


def _recouvrement_journal(avant, apres):
    """Length of the common suffix/prefix of two log snapshots, in lines."""
    if not apres:
        return 0
    # KMP: even a journal full of identical lines is handled in linear time.
    replis = [0] * len(apres)
    n = 0
    for i in range(1, len(apres)):
        while n and apres[i] != apres[n]:
            n = replis[n - 1]
        if apres[i] == apres[n]:
            n += 1
        replis[i] = n
    n = 0
    for ligne in avant:
        while n and (n == len(apres) or ligne != apres[n]):
            n = replis[n - 1]
        if ligne == apres[n]:
            n += 1
    return n


class _JournalDefilant:
    """A followed log (style.Molette: follows while its scrollbar is at the bottom, stays put while
    read higher up, follows again once the wheel is back at the bottom), whose tail is updated in
    place: the snapshot shown is kept while the user reads, the latest one waits."""
    def __init__(self, vue, inserer):
        self.vue = vue
        self.inserer = inserer
        self.buf = vue.get_buffer()
        self.m = style.molette(vue)
        self.m.sur_change = self._change
        self.source = None
        self.txt = None
        self.attente = None

    @property
    def suivre(self):
        return self.m.suivre

    def _change(self, suivre):
        # back at the bottom: what arrived meanwhile is shown at once
        if suivre and self.attente is not None:
            GLib.idle_add(lambda: (self.attente is not None and self.m.suivre and self.montrer(*self.attente), False)[1])

    def montrer(self, source, txt, segs):
        meme_source = self.txt is not None and source == self.source
        if meme_source and not self.suivre:
            # Keep even a line which has since fallen out of tail -n. Only the
            # latest unread snapshot is cached, so a pause cannot grow the view.
            self.attente = (source, txt, segs)
            return
        if not meme_source:
            self.m.suivre_a(True)   # another log: shown from its end
        self.attente = None
        if meme_source and txt == self.txt:
            return

        avant = self.txt.split("\n")[:-1] if meme_source else []
        apres = txt.split("\n")[:-1]
        gardees = len(avant) if apres[:len(avant)] == avant else _recouvrement_journal(avant, apres)
        if gardees:
            # The last (possibly incomplete) line is coloured again. Leave
            # the overlapping complete lines and all their tags in the buffer.
            self.buf.delete(self.buf.get_iter_at_line(len(avant)), self.buf.get_end_iter())
            if gardees < len(avant):
                self.buf.delete(self.buf.get_start_iter(), self.buf.get_iter_at_line(len(avant) - gardees))
            for i, (texte, _coul, _gras) in enumerate(segs):
                if texte == "\n":
                    gardees -= 1
                    if not gardees:
                        segs = segs[i + 1:]
                        break
        else:
            self.buf.delete(self.buf.get_start_iter(), self.buf.get_end_iter())
        self.inserer(self.vue, segs)
        self.source, self.txt = source, txt
        self.m.bas()


# ── the logs (Journaux tab, and the log of the Core tab) ─────────────────────
NITB_LOGS = os.environ.get("OSMO_NITB_LOGS") or next((d for d in ("/tmp/calypso/logs", "/tmp/osmo-nitb/logs") if os.path.isdir(d)),
                                                     "/tmp/calypso/logs")   # [2026-12-11] osmocom (PPA) writes /tmp/calypso/logs


# daemons the bench starts OUTSIDE systemd: their log is in NITB_LOGS
NITB_DE = {"osmo-bts-trx": "bts.log", "proto-smsc-daemon": "smsc-op1.log", "asterisk": "asterisk.log"}


MAILBOX = os.environ.get("CALYPSO_MAILBOX_FILE", os.path.join(os.environ.get("LOG_DIR", "/tmp/calypso/logs"), "mailbox.log"))


def sources_journaux():
    """group, name, kind (file | journal), target, hint when absent."""
    S = [("Fenetre", "commandes lancees (demarrage, arret, chaine, mobile)", "fenetre", "", "")]
    for n, d in (("dsp", "c54x_exe : le DSP C54x"), ("qemu", "qemu-system-arm : l'ARM (qosmo)"),
                 ("osmocon", "osmocon : romload, relais L1CTL"), ("mobile", "mobile : osmocom-bb layer 2/3"),
                 ("pont", "pont : rafales BTS <-> DSP"), ("vsp", "vsp : la voix (VSP)"), ("gdb", "gdb : console de l'ARM"),
                 ("qemu-debug", "qemu -d (QEMU_DEBUG_FLAGS)"), ("transceiver", "transceiver (OSMO_TRX=1)"),
                 ("air", "air.py : l'air entre deux Calypso"), ("rvinterf", "rvinterf (FreeCalypso)")):
        S.append(("Chaine Calypso", d, "file", journal_etape(n), "etape pas lancee"))
    # [2026-12-11] the PPA bench: the logs of interface (bridge, radio, voice) and of osmo-all
    for f, d in (("radio", "interface : la radio (radio.py)"), ("voix", "interface : la voix (voix_hote)")):
        S.append(("Chaine Calypso", d, "file", os.path.join(INTERFACE_DIR, f + ".log"), "interface pas lancee"))
    S.append(("Mailbox ARM <-> DSP", "mailbox, cote DSP (c54x_exe)", "file", MAILBOX,
              "CALYPSO_MAILBOX=1 au demarrage pour l'ecrire"))
    S.append(("Mailbox ARM <-> DSP", "mailbox, cote ARM (QEMU)", "file", MAILBOX[:-4] + "-arm.log",
              "CALYPSO_MAILBOX=1 au demarrage pour l'ecrire"))
    for nom, proc, _port in CORE:
        S.append(("Osmocom", "%s (%s)" % (nom, proc), "osmo", proc, ""))
    noms = {"bts", "sidecar-bts", "sidecar-faketrx", "sidecar-trxcon", "sidecar-mobile", "asterisk", "smsc-op1", "gapk-auto"}
    if os.path.isdir(NITB_LOGS):
        noms |= {f[:-4] for f in os.listdir(NITB_LOGS) if f.endswith(".log")}
    for n in sorted(noms):
        S.append(("Banc (%s)" % NITB_LOGS, n, "file", os.path.join(NITB_LOGS, n + ".log"), "pas ecrit par ce mode"))
    for u, d in (("osmo-banc", "le service du banc (start.sh)"), ("osmo-lte", "la 4G"), ("c54x-garde", "le garde-fou temps reel")):
        if os.path.exists("/etc/systemd/system/%s.service" % u) or os.path.exists("/lib/systemd/system/%s.service" % u):
            S.append(("Services", "%s : %s" % (u, d), "journal", u, ""))
    return S


def lire_journal(kind, cible, n=1000):
    """(text, where it came from). osmo: the file when readable and not empty, else the journal."""
    if kind == "osmo":
        for f in (os.path.join(CORE_LOGS, cible + ".log"), os.path.join(NITB_LOGS, NITB_DE.get(cible, cible + ".log"))):
            if os.access(f, os.R_OK) and os.path.getsize(f) > 0:
                return queue(f, n, ansi=True) or "", f
        kind = "journal"
    if kind == "journal":
        try:
            out = subprocess.run(["journalctl", "-u", cible, "-n", str(n), "--no-pager", "-o", "short-precise"],
                                 capture_output=True, text=True, timeout=10)
            return re.sub(r"\x1b\[[0-9;]*m", "", out.stdout + out.stderr), "journalctl -u " + cible
        except (OSError, subprocess.TimeoutExpired) as e:
            return "journalctl : %s\n" % e, "journalctl -u " + cible
    t = queue(cible, n, ansi=True)
    return t, cible
