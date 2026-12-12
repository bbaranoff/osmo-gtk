# osmo_gtk_page_etat.py - the pages Infos, Etat (timeslots, conky) and Network Monitor.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import json
import os
import re
import shutil
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_banc import GSM_ROOT, outil  # noqa: E402
from osmo_gtk_infos import infos_texte  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageEtat:
    """The pages Infos, Etat (timeslots, conky) and Network Monitor (a part of Fenetre, osmo-ms-pont.py)."""

    def _onglet_infos(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.set_border_width(6)
        haut = Gtk.Box(spacing=6)
        b.pack_start(haut, False, False, 0)
        bt = Gtk.Button(label="Actualiser")
        bt.connect("clicked", lambda *_: self.infos_actualiser())
        haut.pack_start(bt, False, False, 0)
        self.infos_heure = Gtk.Label(xalign=0)
        haut.pack_start(self.infos_heure, False, False, 0)
        self.infos_vue, sw = self._texte()
        b.pack_start(sw, True, True, 0)
        return b

    def infos_actualiser(self):
        threading.Thread(target=lambda: GLib.idle_add(self._infos_montrer, infos_texte()), daemon=True).start()
        return False

    def _infos_montrer(self, txt):
        self._remplir(self.infos_vue, txt, bas=False)
        self.infos_heure.set_text(time.strftime("releve a %H:%M:%S"))
        return False

    # ── THE 8 TIMESLOTS THAT LIGHT UP (they were a banner on the desktop
    # background: tools/osmo-topzone.py). Under the tabs, always visible:
    # one cell per timeslot of the cell, its channel type, ORANGE AND
    # BLINKING while it carries bursts - a TCH only with voice - plus the live
    # ARFCN / IMSI / A5. Data: timeslots.json, written by tools/osmo-ts-probe.py
    # (osmo-bsc config + VTY), started here when nobody runs it.
    def _ts_bande(self):
        b = Gtk.Box(spacing=4)
        b.get_style_context().add_class("osmo-pied")
        b.set_tooltip_text("les 8 timeslots de la cellule : son canal, allume quand il porte quelque chose")
        self.ts_cases = []
        for n in range(8):
            l = Gtk.Label()
            l.set_use_markup(True)
            b.pack_start(l, True, True, 0)
            self.ts_cases.append(l)
        self.ts_info = Gtk.Label(xalign=1)
        self.ts_info.set_use_markup(True)
        b.pack_end(self.ts_info, False, False, 6)
        self.ts_phase = False
        try:
            if subprocess.run(["pgrep", "-f", "osmo-ts-probe.py"], capture_output=True).returncode != 0:
                subprocess.Popen(["/usr/bin/python3", outil("tools/osmo-ts-probe.py", "capture")], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
        GLib.timeout_add(450, self._ts_tic)
        self._ts_tic()
        return b

    def _ts_tic(self):
        self.ts_phase = not self.ts_phase
        d = {}
        for f in ([os.path.join(os.environ["OSMO_FFT_DIR"], "timeslots.json")] if os.environ.get("OSMO_FFT_DIR") else []) + [
                "/run/osmo-fft/timeslots.json", "/tmp/timeslots.json"]:
            try:
                if time.time() - os.path.getmtime(f) < 30:
                    with open(f) as fh:
                        d = json.load(fh)
                    break
            except (OSError, ValueError):
                continue
        ts = {t.get("n"): t for t in d.get("ts", []) if isinstance(t, dict)}
        for n, l in enumerate(self.ts_cases):
            t = ts.get(n)
            if t is None:
                l.set_markup('<span background="%s" foreground="%s" font_family="monospace"> TS%d  -  </span>' % (
                    style.FOND_CASE, style.ENCRE_ETEINTE, n))
                continue
            typ = str(t.get("type", "?"))
            allume = bool(t.get("active")) and (bool(t.get("voice")) or not typ.startswith("TCH"))
            fond, encre = (style.tm("#ff8c1a") if self.ts_phase else style.tm("#b35a00"), style.tm("#000000")) if allume else (style.FOND_CASE, style.ENCRE_DOUCE)
            l.set_markup('<span background="%s" foreground="%s" font_family="monospace"> TS%d %s </span>' % (
                fond, encre, n, GLib.markup_escape_text(typ)))
        if ts:
            self.ts_info.set_markup(style.tm('<span foreground="#9aa7b8" size="small">%s · IMSI %s · A5/%s</span>') % tuple(
                GLib.markup_escape_text(str(d.get(k, "?"))) for k in ("arfcn", "imsi", "a5")))
        else:
            self.ts_info.set_markup(style.tm('<span foreground="#5a6478" size="small">pas de cellule (BSC arrete)</span>'))
        return True

    # ── THE OLD CONKY OF THE DESKTOP, AS A TAB. Same content and same source:
    # the machine (host, kernel, load, RAM, disk) then the sections of
    # tools/conky-osmo-status.sh (role, net, vue, services), whose Conky markup
    # (${colorN}, ${font}, ${alignr}...) is turned into Pango. Refreshed every
    # 5 s while the window lives; no conky needed.
    CONKY_COULEURS = {"": style.tm("#e8eef6"), "1": style.tm("#5ac8fa"), "2": style.tm("#3fe08a"), "3": style.tm("#ff5c6c"), "4": style.tm("#ffb347"),
                      "5": style.tm("#9aa7b8"), "6": style.tm("#b48cff"), "7": style.tm("#ffd166")}

    def _conky_pango(self, texte):
        out, ouvert = [], False
        for m in re.finditer(r"\$\{([^}]*)\}|([^$]+|\$)", texte):
            if m.group(2) is not None:
                out.append(GLib.markup_escape_text(m.group(2)))
                continue
            mot = m.group(1).split()
            if mot and mot[0].startswith("color") and mot[0][5:] in self.CONKY_COULEURS:
                if ouvert:
                    out.append("</span>")
                out.append('<span foreground="%s">' % self.CONKY_COULEURS[mot[0][5:]])
                ouvert = True
            elif mot and mot[0] in ("alignr", "alignc", "goto", "tab"):
                out.append("   ")
        if ouvert:
            out.append("</span>")
        return "".join(out)

    def _onglet_etat(self):
        sw = Gtk.ScrolledWindow()
        self.etat_l = Gtk.Label(xalign=0, yalign=0)
        self.etat_l.set_use_markup(True)
        self.etat_l.set_selectable(True)
        self.etat_l.set_margin_start(12)
        self.etat_l.set_margin_top(8)
        self.etat_l.set_margin_bottom(8)
        # the colours of this page are conky's, made for a DARK background: the page is an
        # instrument surface, as the logs and the plots (osmo_gtk_style.py)
        fond = Gtk.EventBox()
        fond.get_style_context().add_class("osmo-instrument")
        fond.add(self.etat_l)
        sw.add(fond)
        return sw

    def etat_lancer(self):
        def lire():
            def cmd(a):
                try:
                    return subprocess.run(a, capture_output=True, text=True, timeout=20).stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    return ""
            st = outil("tools/conky-osmo-status.sh", "desktop")
            try:
                with open("/proc/loadavg") as fh:
                    charge = fh.read().split()[0]
                with open("/proc/meminfo") as fh:
                    mem = dict((l.split(":")[0], int(l.split()[1])) for l in fh if ":" in l)
                ram = "%.1f / %.1f Gio" % ((mem["MemTotal"] - mem["MemAvailable"]) / 1048576.0, mem["MemTotal"] / 1048576.0)
                dq = shutil.disk_usage("/")
                disque = "%.1f / %.1f Gio" % (dq.used / 2.0**30, dq.total / 2.0**30)
            except (OSError, KeyError, ValueError, IndexError):
                charge = ram = disque = "?"
            t = [style.tm('<span size="x-large" weight="bold" foreground="#5ac8fa">OSMO</span>'
                 '<span size="x-large" weight="bold" foreground="#b48cff">-OPERATOR</span>'),
                 style.tm('<span font_family="monospace" foreground="#9aa7b8">hote    </span><span foreground="#b48cff">%s</span>   %s') % (
                     GLib.markup_escape_text(os.uname().nodename), self._conky_pango(cmd(["bash", st, "role"]))),
                 style.tm('<span font_family="monospace" foreground="#9aa7b8">noyau   </span>%s   <span foreground="#9aa7b8">charge </span>'
                 '<span foreground="#ffb347">%s</span>') % (GLib.markup_escape_text(os.uname().release), charge),
                 style.tm('<span font_family="monospace" foreground="#9aa7b8">RAM     </span><span foreground="#3fe08a">%s</span>') % ram,
                 style.tm('<span font_family="monospace" foreground="#9aa7b8">Disque  </span><span foreground="#b48cff">%s</span>') % disque]
            for titre, section in (("Reseau", "net"), ("", "vue"), ("Services", "services")):
                t.append("")
                if titre:
                    t.append(style.tm('<span weight="bold" foreground="#5ac8fa">%s</span>') % titre)
                t.append('<span font_family="monospace">%s</span>' % self._conky_pango(cmd(["bash", st, section])))
            GLib.idle_add(self.etat_l.set_markup, "\n".join(t))
        threading.Thread(target=lire, daemon=True).start()
        if not getattr(self, "_etat_minuteur", False):
            self._etat_minuteur = True
            GLib.timeout_add_seconds(5, lambda: (self.etat_lancer(), True)[1])
        return False

    # ── osmo-egprs-web: the web console of the bench. The page "Trames"
    # (tools/osmo_gtk_trames.py) talks to its WebSocket and draws its frames, cells
    # and recorder in GTK; its other pages (spectra, configuration) open in the browser.
    WEB_URL = os.environ.get("OSMO_GTK_WEB_URL", "http://127.0.0.1:8080/")

    # ── Network Monitor (the phone application of the bench). It is a GTK 4 /
    # libadwaita program: a GTK 3 window cannot host it, so this tab starts
    # it (one instance) and says what it shares with the rest of osmo-gtk.
    NETMON = os.path.join(GSM_ROOT, "network_monitoring", "network-monitor.py")

    def _onglet_netmon(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        b.set_border_width(12)
        l = Gtk.Label(xalign=0, wrap=True)
        l.set_markup("<b>Network Monitor</b> - l application telephone du banc (appels, SMS, services du noeud, trames, console VTY).\n"
                     "Elle s ouvre dans sa fenetre : c est un programme GTK 4, qu une fenetre GTK 3 ne peut pas contenir.\n"
                     "Ses trames viennent de la console web (page « Trames »), ses services et sa console VTY d osmo-reglages.")
        b.pack_start(l, False, False, 0)
        ligne = Gtk.Box(spacing=6)
        b.pack_start(ligne, False, False, 0)
        self.nm_proc = None
        self.nm_etat = Gtk.Label(xalign=0)

        def ouvrir(*_):
            if self.nm_proc is not None and self.nm_proc.poll() is None:
                self.nm_etat.set_text("deja ouvert")
                return
            if not os.path.isfile(self.NETMON):
                self.nm_etat.set_text("absent : %s" % self.NETMON)
                return
            try:
                self.nm_proc = subprocess.Popen(["/usr/bin/python3", self.NETMON], stdin=subprocess.DEVNULL,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.nm_etat.set_text("ouvert")
            except OSError as e:
                self.nm_etat.set_text(str(e))
        bt = Gtk.Button(label="Ouvrir Network Monitor")
        bt.connect("clicked", ouvrir)
        ligne.pack_start(bt, False, False, 0)
        ligne.pack_start(self.nm_etat, False, False, 6)
        return b
