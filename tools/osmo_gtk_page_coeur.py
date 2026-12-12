# osmo_gtk_page_coeur.py - the pages Core (the network daemons) and L23 (the mobile).


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from osmo_gtk_air import RACCOURCIS_CORE, RACCOURCIS_DEFAUT, RACCOURCIS_MOBILE  # noqa: E402
from osmo_gtk_banc import CORE, GSM_ROOT, MOBILE_PPA, MS_AJOUTER, OSMO_ALL_DIR, REPO, RUNDIR, RUN_SH, cwd_sur  # noqa: E402
from osmo_gtk_infos import _cmd  # noqa: E402
from osmo_gtk_procs import _tcp_ecoute, pid_de, pid_proc_pid, port_mobile  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageCoeur:
    """The pages Core (the network daemons) and L23 (the mobile) (a part of Fenetre, osmo-ms-pont.py)."""

    def _onglet_core(self):
        p = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        p.set_border_width(6)
        self.core_store = Gtk.ListStore(str, str, str, str, int)   # state markup, name, process, port, port
        for nom, proc, port in CORE:
            self.core_store.append(["", nom, proc, str(port) if port else "-", port])
        vue = Gtk.TreeView(model=self.core_store)
        for i, titre in ((0, ""), (1, "demon"), (2, "processus"), (3, "VTY")):
            r = Gtk.CellRendererText()
            vue.append_column(Gtk.TreeViewColumn(titre, r, **({"markup": 0} if i == 0 else {"text": i})))
        vue.get_selection().select_path(Gtk.TreePath.new_first())
        vue.get_selection().connect("changed", lambda *_: (self.core_console.raccourcis_maj(), self.tic_journaux()))
        self.core_vue = vue
        g = Gtk.ScrolledWindow()
        g.set_size_request(300, -1)
        g.add(vue)
        p.pack1(g, False, False)
        droite = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        self.core_console = self._console(
            self._core_port, lambda: RACCOURCIS_CORE.get(self._core_choisi()[0], RACCOURCIS_DEFAUT))
        droite.pack1(self.core_console, True, False)
        bas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.core_titre = Gtk.Label(xalign=0)
        self.core_log, sw = self._texte(160, sombre=True)
        bas.pack_start(self.core_titre, False, False, 0)
        bas.pack_start(sw, True, True, 0)
        droite.pack2(bas, True, False)
        p.pack2(droite, True, False)
        return p

    def _core_choisi(self):
        m, it = self.core_vue.get_selection().get_selected()
        return (m[it][1], m[it][2], m[it][4]) if it else (None, None, 0)

    def _core_port(self):
        return self._core_choisi()[2]

    # THE LAYER 2/3 LAUNCHER, ON ITS OWN (not tied to the launcher of the Mobile tab): pick an
    # INSTANCE among those whose firmware serves L1CTL (a socket
    # /tmp/osmocom_l2[_N] exists), pick the program, put it. One client per
    # socket: the one in place is replaced (osmo-ms-ajouter.sh changer).
    # [2026-12-04] THE PAGE IS BUILT LIKE « Telephones emules »: bold titles, a grid of choices,
    # one row of actions with the state at its end, separators, "Journal" and its list right above
    # the log. Same words too: Lancer (suggested), Programme, Vocodeur. The page used to open on a
    # folding frame with one row of four lists and four buttons, wider than the page.
    #   MS affichee            the instance the whole page is on (state, VTY console, log)
    #   Sa couche 2/3          the program and the layer 1 to put on it: Appliquer / Liberer
    # NO REDUNDANCY between the two pages: an MS is started and stopped on « Telephones emules »
    # only, the layer 2/3 of a running MS is changed here only.
    #   Le mobile du banc      MS 1 is the bench's: its step 4
    def _l23_lanceur(self, v):
        def titre(texte):
            t = Gtk.Label(xalign=0)
            t.set_markup("<b>%s</b>" % texte)
            return t

        def champ(texte):
            return Gtk.Label(label=texte, xalign=0)

        l = Gtk.Box(spacing=6)
        v.pack_start(l, False, False, 0)
        l.pack_start(titre("MS affichee"), False, False, 0)
        self.l23_inst = Gtk.ComboBoxText()
        # [2026-12-03] THE VIEW FOLLOWS THE INSTANCE. The list only holds the instances that exist now
        # (a live L1CTL socket), each with the program on it ("2 - mobile", "4 - ccch_scan"), and is
        # rebuilt by the timer when one starts, stops or changes program. Picking one moves the
        # whole tab onto it: the state line, the VTY console and the log below.
        self.l23_inst.set_tooltip_text("les MS qui existent, avec leur programme ; en choisir une bascule la console VTY et le journal "
                                       "du bas sur elle. Socket /tmp/osmocom_l2_X, VTY 4247 + 100 x (X - 1). Une nouvelle MS se lance de la page « Telephones emules ».")
        self._l23_vu = None
        self._l23_gel = False
        self.l23_inst.connect("changed", lambda *_: self._l23_choisi())
        l.pack_start(self.l23_inst, False, False, 6)
        bt = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        bt.set_tooltip_text("relit les MS en marche")
        bt.connect("clicked", lambda *_: self.l23_lister())
        l.pack_start(bt, False, False, 0)
        self.l23_l_etat = Gtk.Label(xalign=0)
        self.l23_l_etat.set_ellipsize(Pango.EllipsizeMode.END)
        l.pack_start(self.l23_l_etat, True, True, 6)

        v.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        v.pack_start(titre("Sa couche 2/3"), False, False, 0)
        g = Gtk.Grid(column_spacing=8, row_spacing=6)
        v.pack_start(g, False, False, 0)
        # THE LAYER 1 UNDER THIS MS, one choice per MS (start.sh --ms-only X --qemu | --faketrx | --virtphy)
        g.attach(champ("Couche 1"), 0, 0, 1, 1)
        self.l23_l1 = Gtk.ComboBoxText()
        for i, t in (("qemu", "QEMU (Calypso emule, par l air)"), ("faketrx", "fake_trx (side-car)"),
                     ("virtphy", "virtphy (cellule virtuelle)")):
            self.l23_l1.append(i, t)
        self.l23_l1.set_active_id("qemu")
        self.l23_l1.set_tooltip_text("QEMU : la cellule du banc, demarre avec --bts. fake_trx : le banc demarre avec --sidecar "
                                     "et FLOTTE_FAKETRX. virtphy : la cellule virtuelle, lancee au besoin.")
        self.l23_l1.set_hexpand(True)
        g.attach(self.l23_l1, 1, 0, 1, 1)
        g.attach(champ("Programme"), 0, 1, 1, 1)
        l = Gtk.Box(spacing=6)
        g.attach(l, 1, 1, 1, 1)
        self.l23_app = Gtk.ComboBoxText()
        for i, t in (("mobile", "mobile (un telephone complet)"), ("ccch_scan", "ccch_scan (ecoute du CCCH)"),
                     ("bcch_scan", "bcch_scan (lecture du BCCH)"), ("cell_log", "cell_log (journal des cellules)")):
            self.l23_app.append(i, t)
        self.l23_app.set_active_id("mobile")
        l.pack_start(self.l23_app, True, True, 0)
        # [2026-12-03] THE VOCODER, when the layer 1 is QEMU and the program the mobile: the DSP ROM
        # (voice port of the emulated Calypso) or gapk on the host (osmo-ms-ajouter.sh, 4th argument)
        self.l23_voc = self._vocodeur_choix(l)
        self.l23_l1.connect("changed", lambda *_: self._l23_voc_maj())
        self.l23_app.connect("changed", lambda *_: self._l23_voc_maj())
        self._l23_voc_maj()
        l = Gtk.Box(spacing=6)
        v.pack_start(l, False, False, 0)
        self.l23_boutons = []
        for lab, tip, f in (("Appliquer", "met ce programme (et cette couche 1) sur la MS affichee ; seul ce qui change est refait",
                             lambda: self._l23_commande("lancer")),
                            ("Liberer le socket", "plus de couche 2/3 sur cette MS ; sa couche 1 continue",
                             lambda: self._l23_commande("liberer"))):
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            l.pack_start(bt, False, False, 0)
            self.l23_boutons.append(bt)
        self.l23_boutons[0].get_style_context().add_class("suggested-action")
        note = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        note.set_text("lancer ou eteindre une MS : page « Telephones emules »")
        note.get_style_context().add_class("osmo-page-resume")
        l.pack_start(note, True, True, 6)

        v.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        l = Gtk.Box(spacing=6)
        v.pack_start(l, False, False, 0)
        l.pack_start(titre("Le mobile du banc (MS 1)"), False, False, 0)
        # [2026-12-11] the PPA bench: the mobile as osmo-all starts it (mobile -c root's mobile.cfg),
        # in a window of its tmux session when it runs, else in the background; its log in
        # /tmp/osmo-all/mobile.log. run.sh --step 4 only where a tree still has run.sh.
        if os.path.exists(RUN_SH):
            go = Gtk.Button(label="Demarrer le mobile (etape 4)")
            go.connect("clicked", lambda *_: self.lancer(["--step", "4"]))
        else:
            go = Gtk.Button(label="Demarrer le mobile")
            go.set_tooltip_text("mobile -c ~/.osmocom/bb/mobile.cfg (root), dans la session tmux osmo-all si elle tourne ; "
                                "journal %s/mobile.log" % OSMO_ALL_DIR)
            go.connect("clicked", lambda *_: self.lancer([], brut=["bash", "-c", MOBILE_PPA, OSMO_ALL_DIR]))
        stop = Gtk.Button(label="Arreter le mobile")
        r = os.path.join(RUNDIR, "mobile.pid").replace("'", "")
        stop.connect("clicked", lambda *_: self.lancer([], brut=["bash", "-c",
                     "p=$(cat '%s' 2>/dev/null || pgrep -x mobile) && kill $p && rm -f '%s' && echo mobile arrete" % (r, r)]))
        self.l23_etat = Gtk.Label(xalign=0)
        self.l23_etat.set_use_markup(True)
        l.pack_start(go, False, False, 6)
        l.pack_start(stop, False, False, 0)
        l.pack_start(self.l23_etat, True, True, 6)
        v.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        return titre

    @staticmethod
    def _l23_prog(n):
        """(program, layer 1) on instance n - "aucune" when nothing holds its socket. Files only."""
        e = {}
        try:
            with open("/run/osmo-ms/ms-%d.env" % n) as f:
                e = dict(l.strip().split("=", 1) for l in f if "=" in l)
        except (OSError, ValueError):
            pass
        if e.get("L1") in ("faketrx", "virtphy"):
            return e.get("APP") or "aucune", e["L1"]
        try:
            pid = pid_de("mobile", n) or (pid_proc_pid("ccch_scan") if n == 1 else None)
            if not pid and n != 1 and _tcp_ecoute(4247 + 100 * (n - 1)):
                return "mobile", "qemu"          # interface instance N mobile (root, its own VTY port)
            if not pid:
                raise OSError("pas de couche 3")
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                mots = f.read().decode("utf-8", "replace").split("\0")
        except (OSError, ValueError):
            return "aucune", "qemu"
        for m in mots:
            if m and not re.match(r"^(stdbuf|-oL|-eL|chrt|taskset|-f|-c|[0-9,-]+)$", m):
                return os.path.basename(m), "qemu"
        return "aucune", "qemu"

    def _l23_n(self):
        """The instance the tab is on (1, the bench's mobile, while nothing is chosen)."""
        n = self.l23_inst.get_active_id() if getattr(self, "l23_inst", None) is not None else None
        return int(n) if n and n.isdigit() else 1

    def _l23_port(self):
        """VTY of the chosen instance: only mobile and bcch_scan have one."""
        n = self._l23_n()
        if n == 1:
            return port_mobile()
        return 4247 + 100 * (n - 1) if self._l23_prog(n)[0] in ("mobile", "bcch_scan") else 0

    @staticmethod
    def _vocodeur_choix(boite):
        """The "Vocodeur" list (rom | gapk), packed in boite."""
        boite.pack_start(Gtk.Label(label="Vocodeur"), False, False, 6)
        c = Gtk.ComboBoxText()
        c.append("rom", "ROM du DSP")
        c.append("gapk", "gapk (hote)")
        c.set_active_id("rom")
        c.set_tooltip_text("qui code la voix d un mobile sur QEMU : la ROM du DSP emule (port voix du Calypso, le defaut) "
                           "ou gapk sur l hote (le mobile garde son io-handler gapk, port voix ferme)")
        boite.pack_start(c, False, False, 0)
        return c

    def _l23_voc_maj(self):
        """The vocoder only means something for a mobile on a QEMU layer 1."""
        if getattr(self, "l23_voc", None) is None or getattr(self, "l23_app", None) is None:
            return
        self.l23_voc.set_sensitive((self.l23_l1.get_active_id() or "qemu") == "qemu"
                                   and (self.l23_app.get_active_id() or "mobile") == "mobile")

    def l23_lister(self, doux=False):
        """Only what exists: a live L1CTL socket. doux (the timer): nothing is redone when the
        list has not changed, and the chosen instance stays chosen."""
        lignes = []
        for n in range(1, 17):
            if not os.path.exists("/tmp/osmocom_l2%s" % ("" if n == 1 else "_%d" % n)):
                continue
            prog, l1 = self._l23_prog(n)
            if l1 == "qemu" and not self._mo_vivant(n):
                continue                        # a socket left behind by a stopped chain
            lignes.append((str(n), "%d - %s%s" % (n, "pas de couche 2/3" if prog == "aucune" else prog,
                                                  "" if l1 == "qemu" else " (%s)" % l1)))
        if doux and lignes == self._l23_vu:
            return False
        self._l23_vu = lignes
        avant = self.l23_inst.get_active_id()
        ids = [i for i, _t in lignes]
        self._l23_gel = True
        self.l23_inst.remove_all()
        for i, t in lignes:
            self.l23_inst.append(i, t)
        apres = avant if avant in ids else ("1" if "1" in ids else ids[0] if ids else None)
        if apres:
            self.l23_inst.set_active_id(apres)
        jn = getattr(self, "l23_jn", None)
        if jn is not None:                      # the same instances, by the name of their program
            jn.remove_all()
            for i, t in lignes:
                jn.append(i, "%s (MS %s)" % (t.split(" - ", 1)[1], i))
            if apres:
                jn.set_active_id(apres)
        self._l23_gel = False
        if not ids:
            self.l23_l_etat.set_markup(style.tm('<span foreground="#888888">●</span> aucune MS en marche : demarrer le banc, '
                                       'puis lancer une MS de la page « Telephones emules »'))
        elif apres != avant or not doux:
            self._l23_choisi()
        return False

    def _l23_jn_choisi(self):
        """The "Journal" list: the tab moves onto the instance of that log."""
        n = self.l23_jn.get_active_id()
        if not self._l23_gel and n and n != self.l23_inst.get_active_id():
            self.l23_inst.set_active_id(n)      # -> _l23_choisi

    def _l23_choisi(self):
        """Another instance chosen: the state line, and the log below starts over on it."""
        if self._l23_gel:
            return
        jn, n = getattr(self, "l23_jn", None), self.l23_inst.get_active_id()
        if jn is not None and n and jn.get_active_id() != n:
            self._l23_gel = True
            jn.set_active_id(n)
            self._l23_gel = False
        self._l23_etat()
        self.tic_journaux()

    def _l23_etat(self):
        n = self.l23_inst.get_active_id()
        if not n:
            return
        l1 = _cmd(["bash", MS_AJOUTER, "l1", n], timeout=5).strip() or "arret"
        qui = _cmd(["bash", MS_AJOUTER, "l23", n], timeout=5).strip() or "inconnu"
        vty = 4247 + 100 * (int(n) - 1)
        if l1 == "arret":
            self.l23_l_etat.set_markup(style.tm('<span foreground="#888888">●</span> MS %s eteinte (socket /tmp/osmocom_l2_%s, VTY %d)') % (n, n, vty))
            return
        self.l23_l1.set_active_id(l1)
        self.l23_l_etat.set_markup('<span foreground="%s">●</span> MS %s : couche 1 %s, socket /tmp/osmocom_l2%s, %s' % (
            style.tm("#888888") if qui == "aucune" else style.tm("#50FA7B"), n, l1, "" if n == "1" else "_" + n,
            "aucune couche 2/3" if qui == "aucune" else "%s%s" % (
                GLib.markup_escape_text(qui), " (telnet 127.0.0.1 %d)" % vty if qui in ("mobile", "bcch_scan") else "")))

    def _l23_commande(self, quoi):
        n = self.l23_inst.get_active_id()
        if not n or getattr(self, "l23_occupe", False):
            return
        if n == "1":            # the bench's own instance: its step 4, as the buttons below
            self.l23_l_etat.set_text("MS 1 : utiliser « Demarrer le mobile » / « Arreter le mobile » ci-dessous")
            return
        app = self.l23_app.get_active_id() or "mobile"
        seule = 2 <= int(n) <= 5     # the MS this launcher starts and stops itself
        if quoi == "lancer":
            voc = self.l23_voc.get_active_id() or "rom"
            argv = ["lancer", n, app, self.l23_l1.get_active_id() or "qemu", voc] if seule else ["changer", n, app, voc]
        elif quoi == "liberer":
            argv = ["changer", n, "aucune"]
        else:
            return
        self.l23_occupe = True
        for bt in self.l23_boutons:
            bt.set_sensitive(False)

        def apres(_rc):
            self.l23_occupe = False
            for bt in self.l23_boutons:
                bt.set_sensitive(True)
            self.l23_lister()
        self.lancer([], argv=["bash", MS_AJOUTER] + argv, cwd=cwd_sur(REPO), root=True, env={"GSM_ROOT": GSM_ROOT}, apres=apres)

    def _onglet_l23(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        titre = self._l23_lanceur(b)
        # [2026-12-03] THE LOG SHOWN, one list right above it: "mobile (MS 1)", "ccch_scan (MS 2)"...
        # It is the "MS affichee" list by the name of the program: each follows the other.
        self.l23_jn = Gtk.ComboBoxText()
        self.l23_jn.set_tooltip_text("le journal affiche en bas : celui du programme de couche 2/3 de chaque MS en marche "
                                     "(mobile, ccch_scan, bcch_scan, cell_log)")
        self.l23_jn.connect("changed", lambda *_: self._l23_jn_choisi())
        p = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        b.pack_start(p, True, True, 0)
        haut = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        haut.pack_start(titre("Console VTY"), False, False, 0)
        haut.pack_start(self._console(self._l23_port, RACCOURCIS_MOBILE), True, True, 0)
        p.pack1(haut, True, False)
        bas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        lj = Gtk.Box(spacing=6)
        lj.pack_start(titre("Journal"), False, False, 0)
        lj.pack_start(self.l23_jn, False, False, 6)
        bas.pack_start(lj, False, False, 0)
        self.l23_log, sw = self._texte(160, sombre=True)
        bas.pack_start(sw, True, True, 0)
        p.pack2(bas, True, False)
        return b

    def _jn_core(self, proc, txt, ou, segs):
        self._jn_occupe = False
        if proc != self._core_choisi()[1]:
            return False
        self.core_titre.set_text("journal : " + ou)
        self._actualiser_journal(self.core_log, proc, txt or "", segs)
        return False

    def _jn_l23(self, txt, segs, n=1):
        self._jn_occupe = False
        if n != self._l23_n():
            return False                        # another instance was chosen meanwhile
        self._actualiser_journal(self.l23_log, "mobile" if n == 1 else "mobile-%d" % n, txt, segs)
        return False
