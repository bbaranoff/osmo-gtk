# osmo_gtk_fenetre.py - THE WINDOW of osmo-gtk (tools/osmo-ms-pont.py): its bar, its column of pages, its ticks;
# each page is a mixin of its own module (osmo_gtk_page_*.py, osmo_gtk_air.py). Taken out of osmo-ms-pont.py
# on 2026-12-12: the code is unchanged, only split.
import importlib.util
import collections
import numpy as np
import os
import re
import shlex
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gdk, Gtk, Pango  # noqa: E402

from osmo_gtk_air import Air, CADENCE_LENTE_MS, CADENCE_RAPIDE_MS, RAFALES_PAR_S  # noqa: E402
from osmo_gtk_banc import A5_SH, BANC_ARGS, ETAPES, FW_SEUL, GSM_ROOT, GTK_REPO, LAUNCH_SH, MG_DEMARRAGE, MG_SH, MS_AJOUTER, PROFIL_PPA, RUN_SH, banc_args, migre, profil_ppa  # noqa: E402
from osmo_gtk_fft import PageFft  # noqa: E402
from osmo_gtk_gmsk import recevoir  # noqa: E402
from osmo_gtk_infos import _cmd  # noqa: E402
from osmo_gtk_journaux import _JournalDefilant, _vers_la_fin_tv, colorer  # noqa: E402
from osmo_gtk_nav import NavOnglets  # noqa: E402
from osmo_gtk_procs import Racine, commande_chaine, executer, pid_de, snr_du_banc, vty  # noqa: E402
from osmo_gtk_trames import PageTrames  # noqa: E402
import osmo_gtk_style as style  # noqa: E402

_ic = importlib.util.spec_from_file_location("ic_gtk", os.path.join(os.path.dirname(os.path.realpath(__file__)), "IC-gtk.py"))
ic_gtk = importlib.util.module_from_spec(_ic)
_ic.loader.exec_module(ic_gtk)       # tools/IC-gtk.py: the chips of the phone (page "Puces")
from osmo_gtk_page_coeur import PageCoeur  # noqa: E402
from osmo_gtk_page_install import PageInstall  # noqa: E402
from osmo_gtk_page_firmware import PageFirmware  # noqa: E402
from osmo_gtk_page_mobile import PageMobile  # noqa: E402
from osmo_gtk_page_reseau import PageReseau  # noqa: E402
from osmo_gtk_page_kconfig import PageKconfig  # noqa: E402
from osmo_gtk_page_tests import PageTests  # noqa: E402
from osmo_gtk_page_notebooks import PageNotebooks  # noqa: E402
from osmo_gtk_page_wiki import PageWiki  # noqa: E402
from osmo_gtk_page_trunk import PageTrunk  # noqa: E402
from osmo_gtk_page_journaux import PageJournaux  # noqa: E402
from osmo_gtk_page_telephones import PageTelephones  # noqa: E402
from osmo_gtk_page_etat import PageEtat  # noqa: E402
from osmo_gtk_air import PageAir  # noqa: E402


class Fenetre(PageCoeur, PageInstall, PageFirmware, PageMobile, PageReseau, PageKconfig, PageTests, PageNotebooks, PageWiki, PageTrunk, PageJournaux, PageTelephones, PageEtat, PageAir, Gtk.Window):
    A5_NOMS = ("A5/0 (en clair)", "A5/1", "A5/3", "A5/0 ou 1", "A5/0, 1 ou 3")

    def __init__(self, demo):
        super().__init__(title="Constellation - le banc, son air (I/Q), son coeur, son mobile")
        self.set_icon_name("osmo-gtk")
        ic = os.path.join(GTK_REPO, "data", "osmo-gtk.svg")      # [2026-12-11] shipped here (was osmo-operator's)
        if os.path.exists(ic):
            try:
                self.set_icon_from_file(ic)
            except GLib.Error:
                pass
        self.set_default_size(1280, 820)
        self.connect("destroy", Gtk.main_quit)
        self.air = Air()
        self.rng = np.random.default_rng()
        self.sens = "DL"
        self.gel = False
        self.points = collections.deque(maxlen=148 * 24)
        self.yeux = collections.deque(maxlen=30)
        self.dernier = None
        self.mesures = collections.deque(maxlen=50)
        self.debit = {"DL": 0.0, "UL": 0.0}
        self._cpt = (time.monotonic(), 0, 0)
        self.chaine = None
        self.journal_txt = ""           # output of the commands the window runs (Journaux tab, "Fenetre")

        # [2026-12-04] ONE LOOK (tools/osmo_gtk_style.py) AND THREE FIXED BANDS: the bar of the bench
        # on top, the column of pages on the left, the strip of the timeslots at the bottom. They
        # never scroll; each PAGE scrolls on its own when the window is smaller than it (NavOnglets),
        # so the window still has no minimum size of its own: it maximises and tiles on any screen
        # (the reason of the scrolled area that wrapped the whole window before).
        style.installer()
        racine = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(racine)
        ecran = Gdk.Screen.get_default()
        if ecran is not None:
            mon = ecran.get_display().get_primary_monitor() or ecran.get_display().get_monitor(0)
            if mon is not None:
                z = mon.get_workarea()
                self.set_default_size(min(1280, z.width), min(820, z.height))

        # the chain: buttons + one state per step
        # THE BAR OF THE BENCH, left to right: start, stop, the settings of the next start (a
        # button that says them, a popover to change them and the other starts), the state of the
        # chain, the last line the window's commands wrote, the root state.
        haut = Gtk.Box(spacing=8)
        haut.get_style_context().add_class("osmo-barre")
        racine.pack_start(haut, False, False, 0)
        self.b_go = Gtk.Button(label="Demarrer le banc")
        self.b_go.get_style_context().add_class("suggested-action")
        # [2026-12-10] THE BENCH OF THE PPA when its core is installed (migre()): osmocom (the network),
        # interface (the air), pbx when installed, then the phone (dspcon, qosmocon, mobile, in the
        # background: tools/osmo-gtk-telephone.sh). Otherwise launch.sh, from the scheduler module or
        # osmo-operator.
        # [2026-12-11] osmo-all, the bench of the PPA in one tmux session: interface, osmocom, dspcon
        # (its ROM in ~/.cache/dspcon/rom), qosmocon, mobile (-c), waiting for each socket. The
        # options of the settings popover (profil_ppa) follow it.
        if migre():
            self.b_go.set_tooltip_text("osmo-all (banc du PPA) : interface, osmocom, dspcon, qosmocon, mobile, dans la session "
                                       "tmux osmo-all ; les options des reglages (ROM, telephone, pbx) suivent")
            self.b_go.connect("clicked", lambda *_: self.lancer([], brut=["osmo-all"] + profil_ppa()))
        else:
            self.b_go.set_tooltip_text("%s --service : tout le banc (coeur, chaine, mobile, pont)" % LAUNCH_SH)
            self.b_go.connect("clicked", lambda *_: self.lancer([], brut=["bash", LAUNCH_SH, "--service"]))
        self.b_stop = Gtk.Button(label="Arreter")
        self.b_stop.get_style_context().add_class("destructive-action")
        # [2026-12-02] THE MAIN STOP STOPS EVERYTHING THIS WINDOW CAN START: the
        # bench (core, radio, mobile), a chain started alone, the phones added
        # (tab Mobile), the lone firmware (instance 4, which the bench's own
        # stop spares on purpose) and Magnetite. The 4G has its own icon.
        self.b_stop.set_tooltip_text("TOUT : le banc (coeur, radio, mobile), la chaine seule, les telephones ajoutes, le firmware seul, Magnetite")
        # (each tool only when present: a module not installed has nothing to stop)
        arrets = []
        if migre():
            arrets += ["osmo-all stop"]        # the tmux session, what is left of the phone, pbx, osmocom, interface
        else:
            arrets += ["systemctl stop osmo-banc"]
        for f, a in ((RUN_SH, "--stop"), (MS_AJOUTER, "retirer tous"), (FW_SEUL, "stop"), (MG_SH, "stop")):
            if os.path.exists(f):
                arrets.append("bash '%s' %s" % (f.replace("'", ""), a))
        self.b_stop.connect("clicked", lambda *_: self.lancer([], brut=["bash", "-c", "; ".join(arrets) + "; true"]))
        # [2026-12-11] the chain alone is a run.sh matter: shown only where a tree still has it
        self.chaine_seule = os.path.exists(RUN_SH)
        # THE CHAIN ALONE STOPS ALONE: run.sh --stop takes the Calypso chain of
        # instance 1 down (DSP, ARM, osmocon, bridge - and what hangs on it);
        # the core network, a systemd matter, is not touched.
        self.b_stop_chaine = Gtk.Button(label="Arreter la chaine seule")
        self.b_stop_chaine.set_tooltip_text("run.sh --stop : la chaine Calypso seulement ; le coeur de reseau continue")
        self.b_stop_chaine.connect("clicked", lambda *_: self.lancer(["--stop"]))
        self.b_chaine = Gtk.Button(label="Demarrer la chaine seule")
        self.b_chaine.set_tooltip_text("run.sh etapes 1, b, 2, 3, 5 : DSP, ARM, osmocon, pont, sans coeur ni mobile")
        self.b_chaine.connect("clicked", lambda *_: self.lancer([]))
        haut.pack_start(self.b_go, False, False, 0)
        haut.pack_start(self.b_stop, False, False, 0)
        # [2026-12-03] THE CIPHERING, CHOSEN BEFORE THE START. tools/osmo-chiffrement.sh writes it in
        # globals.conf and in the MSC and BSC configuration, and applies it at once through their VTY
        # when they already run. A5/0 is what a call to the TI firmware (Magnetite) needs.
        self.c_a5 = Gtk.ComboBoxText()
        self.c_a5_valeurs = ["a5 0", "a5 1", "a5 3", "a5 0 1", "a5 0 1 3"]
        for v, t in zip(self.c_a5_valeurs, self.A5_NOMS):
            self.c_a5.append_text(t)
        self.c_a5.set_tooltip_text("chiffrement du reseau : pris au demarrage, et applique a chaud au MSC et au BSC "
                                   "s ils tournent (tools/osmo-chiffrement.sh). A5/0 pour un appel vers Magnetite.")
        try:
            cur = subprocess.run(["bash", A5_SH], capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            cur = "a5 1"
        self.c_a5.set_active(self.c_a5_valeurs.index(cur) if cur in self.c_a5_valeurs else 1)
        self._c_a5_h = self.c_a5.connect("changed", lambda c: c.get_active() >= 0 and self.lancer(
            [], brut=["bash", A5_SH] + self.c_a5_valeurs[c.get_active()].split()))
        # [2026-12-04] THE VOCODER OF THE BENCH, CHOSEN BEFORE THE START. tools/osmo-banc-args.sh keeps
        # it in OSMO_BANC_ARGS (/etc/default/osmo-banc, read by osmo-banc.service): nothing for the
        # DSP ROM, --gapk for the host (osmo-gapk in the osmocom mobile; with --ms-magnetite the
        # bridge codes the voice, pont/voix_hote.py). Taken at the NEXT start of the bench.
        self.c_voc = Gtk.ComboBoxText()
        self.ppa = migre()
        if self.ppa:
            self.c_voc.append("rom", "ROM TI du DSP")
            self.c_voc.append("libre", "ROM libre du DSP")
            self.c_voc.append("aucune", "sans DSP (couche 1 gr-gsm)")
        else:
            self.c_voc.append("rom", "ROM du DSP")
            self.c_voc.append("gapk", "gapk (hote)")
        self.c_voc.set_tooltip_text("qui code la voix du banc : la ROM du DSP emule (defaut) ou gapk sur l hote (start.sh --gapk : "
                                    "le DSP ne fait que le canal ; c est ce qu il faut pour la voix d un Magnetite). Garde dans "
                                    "/etc/default/osmo-banc, pris au PROCHAIN « Demarrer le banc »")
        if self.ppa:
            self.c_voc.set_tooltip_text("le DSP du PROCHAIN « Demarrer le banc » (osmo-all --rom-ti, --rom-free, --no-rom). "
                                        "Garde dans %s" % PROFIL_PPA)
        lu = dict(x.split("=", 1) for x in self._banc_lire(["lire"]).split() if "=" in x)
        voc = lu.get("voc", "rom")
        self.c_voc.set_active_id(voc if voc in ("rom", "gapk", "libre", "aucune") else "rom")
        self._c_voc_h = self.c_voc.connect("changed", lambda c: c.get_active_id() and self._banc_args(
            ["vocodeur", c.get_active_id()]))
        # THE PHONE OF THE BENCH, same file: the osmocom mobile, or the TI firmware (Magnetite) on the
        # bridge - start.sh --bts-classique --ms-magnetite --gapk, the start that gives it its voice
        # (the bridge codes it, so the vocoder goes to gapk with it).
        self.c_ms = Gtk.ComboBoxText()
        self.c_ms.append("osmocom", "mobile osmocom")
        if self.ppa:
            self.c_ms.append("ccch_scan", "ccch_scan (ecoute du CCCH)")
        else:
            self.c_ms.append("magnetite", "Magnetite (firmware TI, voix)")
        self.c_ms.set_tooltip_text("le telephone du banc au PROCHAIN « Demarrer le banc » : le mobile osmocom (defaut), ou le "
                                   "firmware TI Magnetite sur le pont avec sa voix codee par l hote "
                                   "(start.sh --bts-classique --ms-magnetite --gapk). Garde dans /etc/default/osmo-banc")
        if self.ppa:
            self.c_ms.set_tooltip_text("la couche 3 du PROCHAIN « Demarrer le banc » : le mobile osmocom, ou ccch_scan "
                                       "(osmo-all ccch_scan). Garde dans %s" % PROFIL_PPA)
        self.c_ms.set_active_id(lu.get("ms") if lu.get("ms") in ("osmocom", "magnetite", "ccch_scan") else "osmocom")

        def telephone_choisi(c):
            if not c.get_active_id():
                return
            if c.get_active_id() == "magnetite":           # written by the same command: show it, do not run it twice
                self.c_voc.handler_block(self._c_voc_h)
                self.c_voc.set_active_id("gapk")
                self.c_voc.handler_unblock(self._c_voc_h)
            self._banc_args(["telephone", c.get_active_id()])
        self._c_ms_h = self.c_ms.connect("changed", telephone_choisi)
        # [2026-12-04] THE ASM LOGS OF THE EMULATED ARM, an option of the next start (start.sh
        # --assembly-logs, kept in OSMO_BANC_ARGS by osmo-banc-args.sh asm oui|non): QEMU -d in_asm
        # and the ring of executed blocks, in /var/tmp/c54x-pont (on the disk, not the tmpfs).
        self.c_asm = Gtk.CheckButton(label="Logs asm de l ARM")
        self.c_asm.set_tooltip_text("start.sh --assembly-logs au PROCHAIN « Demarrer le banc » : trace asm de l ARM emule "
                                    "(QEMU -d in_asm, chaque bloc a sa traduction) et anneau des blocs executes (tbring), "
                                    "dans /var/tmp/c54x-pont/qemu-asm.log et qemu-tbring. Garde dans /etc/default/osmo-banc")
        self.c_asm.set_active(lu.get("asm") == "oui")
        self._c_asm_h = self.c_asm.connect("toggled", lambda c: self._banc_args(
            ["asm", "oui" if c.get_active() else "non"]))
        # [2026-12-04] THE COMMON PROFILE, the whole line: what the red phone, « Demarrer le banc »,
        # launch.sh and start.sh (without a set-up option) all start. Written by the lists above
        # word by word, here as a whole (osmo-banc-args.sh ecrire), or reset to the default bench.
        self.e_profil = Gtk.Entry()
        self.e_profil.set_hexpand(True)
        self.e_profil.set_width_chars(36)
        self.e_profil.set_placeholder_text("(aucune option : BTS classique, mobile osmocom, ROM)")
        self.e_profil.set_tooltip_text("le PROFIL COMMUN du banc, les options de start.sh de tous les demarrages : telephone "
                                       "rouge, « Demarrer le banc », launch.sh, start.sh sans option de montage. Dans "
                                       "/etc/default/osmo-banc (OSMO_BANC_ARGS) ; en ligne de commande : start.sh --regen-profil OPTIONS")
        self.b_profil_ecrire = Gtk.Button(label="Ecrire le profil")
        self.b_profil_ecrire.set_tooltip_text("osmo-banc-args.sh ecrire : la ligne ci-dessus devient le profil commun, pris au prochain demarrage")
        self.b_profil_reset = Gtk.Button(label="Reinitialiser")
        self.b_profil_reset.set_tooltip_text("osmo-banc-args.sh reset : profil vide, le banc par defaut (BTS classique, mobile osmocom, vocodeur ROM)")

        def profil_ecrire(*_):
            try:
                mots = shlex.split(self.e_profil.get_text())
            except ValueError as e:
                self.ecrire("profil : %s\n" % e)
                return
            self._banc_args(["ecrire"] + mots)
        self.b_profil_ecrire.connect("clicked", profil_ecrire)
        self.e_profil.connect("activate", profil_ecrire)
        self.b_profil_reset.connect("clicked", lambda *_: self._banc_args(["reset"]))
        if self.ppa:
            self.e_profil.set_placeholder_text("(aucune option : ROM TI, mobile osmocom)")
            self.e_profil.set_tooltip_text("les options d osmo-all du prochain « Demarrer le banc » : --rom-ti | --rom-free | "
                                           "--no-rom, ccch_scan, pbx, grgsm. Gardees dans %s" % PROFIL_PPA)
            self.b_profil_ecrire.set_tooltip_text("la ligne ci-dessus devient les options d osmo-all du prochain demarrage")
            self.b_profil_reset.set_tooltip_text("options par defaut : pbx s il est installe, ROM TI, mobile osmocom")
        # [2026-12-04] THE START FOR THE MAGNETITE AND ITS VOICE, in one button: the script checks the
        # conditions (flash image, libgsm), sets the ones it can (Magnetite on the bridge + gapk,
        # A5/0), stops what runs and starts the bench. The lists follow, without running twice.
        self.b_go_mg = Gtk.Button(label="Demarrer le banc pour Magnetite")
        self.b_go_mg.set_tooltip_text("tools/osmo-demarrage-magnetite.sh : verifie l image flash et libgsm, met le telephone du banc "
                                      "sur Magnetite (pont, instance 1) avec le vocodeur gapk et le chiffrement A5/0, arrete ce qui "
                                      "tourne puis demarre le banc - l appel et la voix du Magnetite")

        def demarrage_magnetite(*_):
            for c, h, v in ((self.c_ms, self._c_ms_h, "magnetite"), (self.c_voc, self._c_voc_h, "gapk")):
                c.handler_block(h)
                c.set_active_id(v)
                c.handler_unblock(h)
            if "a5 0" in self.c_a5_valeurs:
                self.c_a5.handler_block(self._c_a5_h)
                self.c_a5.set_active(self.c_a5_valeurs.index("a5 0"))
                self.c_a5.handler_unblock(self._c_a5_h)
            self.lancer([], brut=["bash", MG_DEMARRAGE])
        self.b_go_mg.connect("clicked", demarrage_magnetite)
        # the settings: one button that SAYS them ("osmocom · ROM · A5/1"), a popover to change them
        self.b_reglages = Gtk.MenuButton()
        self.b_reglages.set_tooltip_text("les reglages du prochain demarrage (telephone du banc, vocodeur, chiffrement) "
                                         "et les autres demarrages : pour Magnetite, la chaine seule")
        bl = Gtk.Box(spacing=6)
        self.l_reglages = Gtk.Label()
        bl.pack_start(self.l_reglages, False, False, 0)
        bl.pack_start(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        self.b_reglages.add(bl)
        pop = Gtk.Popover()
        g = Gtk.Grid(column_spacing=10, row_spacing=6)
        g.set_border_width(12)

        def titre(texte, ligne):
            l = Gtk.Label(label=texte.upper(), xalign=0)
            l.get_style_context().add_class("osmo-reglages-titre")
            g.attach(l, 0, ligne, 2, 1)
        titre("Prochain demarrage du banc", 0)
        for ligne, (nom, c) in enumerate((("Telephone du banc", self.c_ms), ("Vocodeur", self.c_voc),
                                          ("Chiffrement", self.c_a5)), 1):
            g.attach(Gtk.Label(label=nom, xalign=0), 0, ligne, 1, 1)
            c.set_hexpand(True)
            g.attach(c, 1, ligne, 1, 1)
        g.attach(self.c_asm, 0, 4, 2, 1)
        if self.ppa:                         # QEMU's asm logs: a start.sh option, no osmo-all one
            self.c_asm.set_no_show_all(True)
        # [2026-12-11] the other starts only when they can run: the Magnetite start of the old bench
        # (osmo-banc.service, start.sh) and the chain alone (run.sh)
        if not self.chaine_seule:          # osmo-demarrage-magnetite.sh starts osmo-banc.service (start.sh, run.sh)
            self.b_go_mg.set_no_show_all(True)
        if not self.chaine_seule:
            self.b_chaine.set_no_show_all(True)
            self.b_stop_chaine.set_no_show_all(True)
        g.attach(Gtk.Label(label="Profil commun", xalign=0), 0, 5, 1, 1)
        g.attach(self.e_profil, 1, 5, 1, 1)
        bp = Gtk.Box(spacing=6)
        bp.pack_start(self.b_profil_ecrire, True, True, 0)
        bp.pack_start(self.b_profil_reset, True, True, 0)
        g.attach(bp, 1, 6, 1, 1)
        sep = Gtk.Separator()
        sep.set_margin_top(6)
        g.attach(sep, 0, 7, 2, 1)
        titre("Autres demarrages", 8)
        for ligne, b in enumerate((self.b_go_mg, self.b_chaine, self.b_stop_chaine), 9):
            b.connect("clicked", lambda *_: pop.popdown())
            g.attach(b, 0, ligne, 2, 1)
        # [2026-12-04] the light mode (tools/osmo_gtk_style.py): the colours are taken once, at start,
        # so changing it reopens the window on the page shown (the bench is not touched)
        sep2 = Gtk.Separator()
        sep2.set_margin_top(6)
        g.attach(sep2, 0, 12, 2, 1)
        titre("Fenetre", 13)
        self.c_clair = Gtk.CheckButton(label="Mode clair")
        self.c_clair.set_active(style.CLAIR)
        self.c_clair.set_tooltip_text("fond clair au lieu de la surface sombre d instrument ; la fenetre se rouvre sur la "
                                      "meme page (le banc n est pas touche). Garde dans ~/.config/osmo-gtk/theme")
        self.c_clair.connect("toggled", lambda c: self._theme_changer(c.get_active()))
        g.attach(self.c_clair, 0, 14, 2, 1)
        g.show_all()
        pop.add(g)
        pop.connect("show", lambda *_: self._profil_relire())     # what is on the disk, each time
        self.b_reglages.set_popover(pop)
        for c in (self.c_ms, self.c_voc, self.c_a5):
            c.connect("changed", lambda *_: self._reglages_dire())
        self.c_asm.connect("toggled", lambda *_: self._reglages_dire())
        self._profil_relire()
        haut.pack_start(self.b_reglages, False, False, 0)
        pastilles = Gtk.Box(spacing=4)
        pastilles.get_style_context().add_class("osmo-pastilles")
        pastilles.set_tooltip_text("la chaine Calypso de l instance 1 : chaque processus, vert s il tourne")
        haut.pack_start(pastilles, False, False, 0)
        self.etats = {}
        for n in ETAPES:
            l = Gtk.Label()
            l.set_use_markup(True)
            l.get_style_context().add_class("osmo-pastille")
            pastilles.pack_start(l, False, False, 0)
            self.etats[n] = l
        if demo:
            for b in (self.b_go, self.b_go_mg, self.b_stop, self.b_chaine, self.b_stop_chaine):
                b.set_sensitive(False)
        self.racine = Racine()
        self.b_root = Gtk.Button(label="Mot de passe root")
        self.b_root.set_tooltip_text("une seule fois pour toute la fenetre (pkexec) : chaine, installation, tests, notebooks")
        self.b_root.connect("clicked", lambda *_: self.elever())
        self.b_root.set_no_show_all(True)
        self.l_root = Gtk.Label()
        haut.pack_end(self.b_root, False, False, 0)
        haut.pack_end(self.l_root, False, False, 0)
        # the output of the commands the window runs (start, stop, chain, mobile...) goes to the
        # page Journaux ("Fenetre"); its last line shows here, between the chain and the root state
        self.l_derniere = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.l_derniere.get_style_context().add_class("osmo-derniere")
        self.l_derniere.set_tooltip_text("derniere ligne des commandes lancees par la fenetre ; "
                                         "sortie complete : page Journaux, « Fenetre : commandes lancees »")
        haut.pack_start(self.l_derniere, True, True, 0)

        # the tabs: Air (the plots), Core, L23
        # [2026-12-03] 18 tabs in one row became a left column of pages, in groups that
        # fold, with a search field (tools/osmo_gtk_nav.py: it answers the Gtk.Notebook
        # calls made below and elsewhere in this file).
        self.onglets = NavOnglets()
        racine.pack_start(self.onglets, True, True, 0)
        racine.pack_start(self._ts_bande(), False, False, 0)
        air = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.onglets.append_page(air, Gtk.Label(label="Air"))
        self.onglets.append_page(self._onglet_core(), Gtk.Label(label="Core"))
        self.onglets.append_page(self._onglet_l23(), Gtk.Label(label="L23"))
        self.jx_page = self._onglet_journaux()
        self.onglets.append_page(self.jx_page, Gtk.Label(label="Journaux"))
        # the web console (osmo-egprs-web) is no longer a web page inside the window: its
        # frames, its decoding, its cells and its recorder are GTK widgets (osmo_gtk_trames.py)
        # [2026-12-11] osmo-egprs-web is in no package of the PPA (only osmo-operator had it, in
        # /opt/GSM/osmo-egprs-web): without its unit the start says so instead of a systemctl error
        def egprs_web(apres):
            if not any(os.path.exists(d + "/osmo-egprs-web.service") for d in ("/etc/systemd/system", "/lib/systemd/system",
                                                                                "/usr/lib/systemd/system")):
                self.ecrire("osmo-egprs-web (la console Trames/FFT, port 8080) n'est dans aucun paquet du PPA : "
                            "elle vient de l'image osmo-operator. OSMO_GTK_WEB_URL : une autre console.\n")
                apres()
                return
            self.lancer([], argv=["systemctl", "start", "osmo-egprs-web"], root=True, apres=lambda _rc: apres())
        self.trames = PageTrames(self.WEB_URL, lancer_service=egprs_web)
        self.onglets.append_page(self.trames, Gtk.Label(label="Trames"))
        # [2026-12-03] the spectra of the console (its fft / spectres pages), in GTK too
        self.fft = PageFft(self.WEB_URL, lancer_service=self.trames.lancer_service)
        self.onglets.append_page(self.fft, Gtk.Label(label="FFT"))
        # [2026-12-03] the chips of the phone, their registers and what flows between them
        self.onglets.append_page(ic_gtk.Page(1, racine=lambda argv, ligne, fin: self.lancer(
            [], argv=argv, ecrire=ligne, apres=fin, root=True)), Gtk.Label(label="Puces"))
        for f, t in ((self._onglet_kconfig, "Kconfig"), (self._onglet_tests, "Tests"),
                     (self._onglet_mobile, "Mobile"), (self._onglet_reseau, "Reseau"),
                     (self._onglet_telephones, "Telephones"), (self._onglet_trunk, "Trunk SIP"),
                     (self._onglet_notebooks, "Notebooks"), (self._onglet_wiki, "Wiki"), (self._onglet_infos, "Infos"),
                     (self._onglet_install, "Installation"), (self._onglet_etat, "Etat"),
                     (self._onglet_netmon, "Network Monitor")):
            page = f()
            self.onglets.append_page(page, Gtk.Label(label=t))

        # the controls of the page: what is shown (direction, frozen or not, rate), then the noise
        # (the bench's, or the slider's), then the measures of the last burst
        bruit = Gtk.Box(spacing=8)
        air.pack_start(bruit, False, False, 0)
        bruit.pack_start(self._choix_sens(), False, False, 0)
        self.b_gel = Gtk.ToggleButton(label="Figer")
        self.b_gel.set_tooltip_text("fige les traces sur ce qui est affiche ; l air continue d etre recu")
        self.b_gel.connect("toggled", lambda b: setattr(self, "gel", b.get_active()))
        bruit.pack_start(self.b_gel, False, False, 0)
        # slow by default (it reads better); OSMO_GTK_RAPIDE=1 starts at 30 images/s
        self.periode = CADENCE_RAPIDE_MS if os.environ.get("OSMO_GTK_RAPIDE", "0") == "1" else CADENCE_LENTE_MS
        self.b_cadence = Gtk.ToggleButton(tooltip_text="cadence de l air : 30 images par seconde, ou lent (10)")
        self.b_cadence.set_active(self.periode == CADENCE_RAPIDE_MS)
        self._cadence(self.b_cadence)
        self.b_cadence.connect("toggled", self._cadence)
        bruit.pack_start(self.b_cadence, False, False, 0)
        bruit.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 2)
        self.c_bruit = Gtk.CheckButton(label="Bruit blanc, SNR (dB)")
        self.c_bruit.set_active(True)
        self.s_snr = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 40, 1)
        self.s_snr.set_value(20)
        self.s_snr.set_value_pos(Gtk.PositionType.RIGHT)
        self.s_snr.set_size_request(200, -1)
        self.l_bruit = Gtk.Label(xalign=0)
        bruit.pack_start(self.c_bruit, False, False, 0)
        bruit.pack_start(self.s_snr, False, False, 0)
        bruit.pack_start(self.l_bruit, False, False, 0)
        self.l_info = Gtk.Label(xalign=1, ellipsize=Pango.EllipsizeMode.START)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_family_new("Ubuntu Mono"))
        self.l_info.set_attributes(attrs)
        bruit.pack_start(self.l_info, True, True, 0)

        # the plots
        g = Gtk.Grid(column_spacing=6, row_spacing=6, column_homogeneous=True, row_homogeneous=True)
        air.pack_start(g, True, True, 0)
        self.z_const = self._zone(self.dessin_const)
        self.z_oeil = self._zone(self.dessin_oeil)
        self.z_iq = self._zone(self.dessin_iq)
        self.z_corr = self._zone(self.dessin_corr)
        self.z_grille = self._zone(self.dessin_grille)
        g.attach(self.z_const, 0, 0, 1, 2)
        g.attach(self.z_oeil, 1, 0, 1, 1)
        g.attach(self.z_corr, 2, 0, 1, 1)
        g.attach(self.z_iq, 1, 1, 2, 1)
        g.attach(self.z_grille, 0, 2, 3, 1)

        threading.Thread(target=self.air.demo if demo else self.air.ecouter, daemon=True).start()
        # THE AIR, TWO SPEEDS (button of the Air tab): 30 images per second, or
        # slow (10). The period is that of the timer, minus nothing: the real
        # rate is measured and shown next to the measures.
        self._cad_t, self._cad_n, self.cadence_reelle = time.monotonic(), 0, 0.0
        GLib.timeout_add(self.periode, self._tic_cadence)
        GLib.timeout_add(1000, self.tic_etats)
        GLib.timeout_add(2000, self.tic_journaux)
        # Kconfig (gen-start.sh: 5 s), Installation and Infos load at their FIRST visit, in the background
        self._vus = set()
        self.onglets.connect("switch-page", self._onglet_change)
        self.tic_etats()
        self._root_etat()
        if not demo and os.geteuid() != 0 and os.environ.get("OSMO_GTK_ROOT", "1") == "1":
            GLib.idle_add(self.elever)          # the password, once, at start (OSMO_GTK_ROOT=0: at the first root action)
        self.show_all()

    # ── Core and L23 tabs ──────────────────────────────────────────────────
    @staticmethod
    def _texte(h=-1, sombre=True):      # every output is an instrument surface (dark)
        t = Gtk.TextView(editable=False, monospace=True)
        t.set_wrap_mode(Gtk.WrapMode.NONE)
        if sombre:
            t.get_style_context().add_class("osmo-journal")
        sw = Gtk.ScrolledWindow()
        sw.set_vexpand(True)
        if h > 0:
            sw.set_size_request(-1, h)
        sw.add(t)
        return t, sw

    def _tag(self, buf, coul, gras):
        nom = "c%s%s" % (coul or "", "g" if gras else "")
        tag = buf.get_tag_table().lookup(nom)
        if tag is None:
            kw = {"foreground": coul} if coul else {}
            if gras:
                kw["weight"] = Pango.Weight.BOLD
            tag = buf.create_tag(nom, **kw)
        return tag

    def _inserer(self, t, segs):
        buf = t.get_buffer()
        for texte, coul, gras in segs:
            if coul or gras:
                buf.insert_with_tags(buf.get_end_iter(), texte, self._tag(buf, coul, gras))
            else:
                buf.insert(buf.get_end_iter(), texte)

    @staticmethod
    def _oublier_journal(t):
        """t is written directly (a command's output): the followed log shown before is gone."""
        jd = getattr(t, "_journal_defilant", None)
        if jd is not None:
            jd.txt = jd.source = jd.attente = None

    def _remplir_couleur(self, t, txt, segs=None, bas=True):
        """Like _remplir, in colour (segs: colorer(txt), computed in the worker thread)."""
        self._oublier_journal(t)
        if getattr(t, "_osmo_txt", None) == txt:
            return False
        t._osmo_txt = txt
        t.get_buffer().set_text("")
        self._inserer(t, segs if segs is not None else colorer(txt))
        if bas:
            _vers_la_fin_tv(t)
        return False

    def _ajouter_couleur(self, t, txt):
        """Appends coloured text (streamed output: tests)."""
        self._oublier_journal(t)
        t._osmo_txt = None
        self._inserer(t, colorer(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", txt) if "\x1b[" in txt and
                                      not re.search(r"\x1b\[[0-9;]*m", txt) else txt))
        _vers_la_fin_tv(t)

    def _actualiser_journal(self, t, source, txt, segs):
        if not hasattr(t, "_journal_defilant"):
            t._journal_defilant = _JournalDefilant(t, self._inserer)
        t._journal_defilant.montrer(source, txt, segs)

    @staticmethod
    def _remplir(t, txt, bas=True):
        t._osmo_txt = None                  # the coloured fill must not believe it is still shown
        Fenetre._oublier_journal(t)
        buf = t.get_buffer()
        if buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) == txt:
            return False
        buf.set_text(txt)
        if bas:
            _vers_la_fin_tv(t)
        return False

    def _console(self, port_de, raccourcis):
        """A VTY console: shortcut buttons, an entry, the output. port_de() gives the port.
        raccourcis: a list, or a function giving the list for what is selected now (the box's
        raccourcis_maj() rebuilds the buttons). "{ms}" in a command is the mobile's first MS."""
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ligne = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=12,
                            column_spacing=4, row_spacing=2, homogeneous=False)
        b.pack_start(ligne, False, False, 0)
        e = Gtk.Entry(placeholder_text="commande VTY (Entree) - « list » donne celles de ce demon")
        sortie, sw = self._texte(110)
        sortie.get_buffer().set_text("la reponse du VTY : un bouton ci-dessus, ou une commande\n")

        def executer(port, cmd):
            if "{ms}" in cmd:
                m = re.search(r"MS '([^']+)'", vty(port, ["show ms"]))
                cmd = cmd.replace("{ms}", m.group(1) if m else "1")
            return cmd, vty(port, [cmd])

        def envoyer(cmd):
            cmd = cmd.strip()
            if not cmd:
                return
            port = port_de()
            if not port:
                self._remplir(sortie, "pas de VTY pour ce demon\n")
                return
            self._remplir(sortie, "VTY %d > %s ...\n" % (port, cmd.replace(" {ms}", "")))

            def faire():
                c, r = executer(port, cmd)
                GLib.idle_add(self._remplir, sortie, "VTY %d > %s\n%s" % (port, c, r))
            threading.Thread(target=faire, daemon=True).start()

        def maj():
            for w in ligne.get_children():
                ligne.remove(w)
            for r in (raccourcis() if callable(raccourcis) else raccourcis):
                bt = Gtk.Button(label=r.replace(" {ms}", ""))
                bt.connect("clicked", lambda _b, c=r: envoyer(c))
                ligne.add(bt)
            ligne.show_all()
        maj()
        b.raccourcis_maj = maj
        e.connect("activate", lambda w: (envoyer(w.get_text()), w.set_text("")))
        b.pack_start(e, False, False, 0)
        b.pack_start(sw, True, True, 0)
        return b

    def _zone(self, f):
        z = Gtk.DrawingArea()
        z.connect("draw", lambda w, cr: f(cr, w.get_allocated_width(), w.get_allocated_height()))
        return z

    def _choix_sens(self):
        b = Gtk.Box(spacing=0)
        b.get_style_context().add_class("linked")
        r1 = Gtk.RadioButton.new_with_label(None, "Descendant")
        r2 = Gtk.RadioButton.new_with_label_from_widget(r1, "Montant")
        r1.set_tooltip_text("ce que la BTS emet vers le mobile (DL)")
        r2.set_tooltip_text("ce que le mobile emet vers la BTS (UL)")
        for r in (r1, r2):
            r.set_mode(False)               # drawn as two linked buttons, one pressed
            b.pack_start(r, False, False, 0)
        r1.connect("toggled", lambda r: r.get_active() and self._sens("DL"))
        r2.connect("toggled", lambda r: r.get_active() and self._sens("UL"))
        return b

    def _theme_changer(self, clair):
        """Keeps the mode and reopens the window in it, on the page shown."""
        try:
            style.theme_ecrire("clair" if clair else "sombre")
        except OSError as e:
            self.ecrire("mode %s : %s\n" % ("clair" if clair else "sombre", e))
            return
        # the command, next to this module (since the split, __file__ is osmo_gtk_fenetre.py, not the script)
        script = os.path.join(os.path.dirname(os.path.realpath(__file__)), "osmo-ms-pont.py")
        argv, saute = [sys.executable, script], False
        for a in sys.argv[1:]:                  # the same options, without the page asked at start
            if saute:
                saute = False
            elif a == "--onglet":
                saute = True
            elif not a.startswith("--onglet="):
                argv.append(a)
        try:
            page = self.onglets.get_nth_page(self.onglets.get_current_page())
            nom = self.onglets.get_tab_label_text(page) if page is not None else None
            if nom:
                argv += ["--onglet", nom]
        except Exception:      # the page is only a convenience
            pass
        env = dict(os.environ)
        env.pop("OSMO_GTK_THEME", None)     # the choice just written wins
        subprocess.Popen(argv, env=env, start_new_session=True)
        Gtk.main_quit()

    def _profil_relire(self):
        """The common profile as it is on the disk: the line, and the lists and box that read it
        (without running their commands again)."""
        self.e_profil.set_text(self._banc_lire(["profil"]).strip())
        lu = dict(x.split("=", 1) for x in self._banc_lire(["lire"]).split() if "=" in x)
        for c, h, v, defaut in ((self.c_ms, self._c_ms_h, lu.get("ms"), "osmocom"),
                                (self.c_voc, self._c_voc_h, lu.get("voc"), "rom")):
            c.handler_block(h)
            c.set_active_id(v if v else defaut)
            c.handler_unblock(h)
        self.c_asm.handler_block(self._c_asm_h)
        self.c_asm.set_active(lu.get("asm") == "oui")
        self.c_asm.handler_unblock(self._c_asm_h)
        self._reglages_dire()
        return False

    def _banc_lire(self, args):
        """osmo-banc-args.sh lire|profil, or its PPA counterpart."""
        if getattr(self, "ppa", migre()):
            return banc_args(args)
        return _cmd(["bash", BANC_ARGS] + args, timeout=5)

    def _banc_args(self, args):
        """Changes a start option: in the window's file on the PPA bench, else osmo-banc-args.sh (root)."""
        if self.ppa:
            self.ecrire(banc_args(args))
            GLib.idle_add(self._profil_relire)
            return
        self.lancer([], brut=["bash", BANC_ARGS] + args, apres=lambda _rc: GLib.idle_add(self._profil_relire))

    def _reglages_dire(self):
        """The settings button says what the next start will take."""
        a5 = self.c_a5.get_active()
        self.l_reglages.set_text("%s · %s · %s" % (
            {"magnetite": "Magnetite", "ccch_scan": "ccch_scan"}.get(self.c_ms.get_active_id(), "osmocom"),
            {"gapk": "gapk", "libre": "ROM libre", "aucune": "sans DSP"}.get(self.c_voc.get_active_id(), "ROM"),
            self.A5_NOMS[a5].replace(" (en clair)", "") if a5 >= 0 else "A5/?")
            + (" · asm" if self.c_asm.get_active() else ""))

    def _sens(self, s):
        self.sens = s
        self.points.clear()
        self.yeux.clear()
        self.mesures.clear()
        self.dernier = None

    # ── the chain ──────────────────────────────────────────────────────────
    def ecrire(self, txt):
        self.journal_txt = (self.journal_txt + txt)[-400000:]
        lignes = [l for l in txt.splitlines() if l.strip()]
        if lignes:
            self.l_derniere.set_text(lignes[-1].strip())
        return False

    def lancer(self, args, brut=None, argv=None, ecrire=None, apres=None, cwd=None, root=True, env=None):
        """Runs a command, its output into ecrire, apres(rc) at the end. root: through the ONE root
        helper of the window (password asked once). Without argv: the chain (commande_chaine)."""
        ecrire = ecrire or self.ecrire
        if argv is None:
            argv, env0 = commande_chaine(args, brut)
            env = dict(env0, **(env or {}))
            ecrire("$ %s\n" % " ".join(argv))
        env = dict({"NO_COLOR": "1"}, **(env or {}))
        cwd = cwd or os.path.dirname(RUN_SH)
        if not os.path.isdir(cwd):          # a tree not installed (osmo-operator gone, module absent): run from the root of the bench
            cwd = GSM_ROOT if os.path.isdir(GSM_ROOT) else "/"

        def ligne(t):
            GLib.idle_add(ecrire, re.sub(r"\x1b\[[0-9;]*m", "", t))

        def fin(rc):
            GLib.idle_add(ecrire, "[fin, code %s]\n" % rc)
            if apres:
                GLib.idle_add(apres, rc)
            GLib.idle_add(self._root_etat)
        threading.Thread(target=executer, args=(self.racine, argv, env, cwd, ligne, fin, root), daemon=True).start()

    def _onglet_change(self, nb, page, _n):
        t = nb.get_tab_label_text(page)
        if t in self._vus:
            return
        self._vus.add(t)
        f = {"Kconfig": self.kc_charger, "Installation": self.install_lister, "Infos": self.infos_actualiser,
             "Telephones": self.tel_actualiser, "Mobile": self.mo_ouvrir, "L23": self.l23_lister,
             "Reseau": self.rs_actualiser, "Etat": self.etat_lancer, "Trames": self.trames.connecter, "FFT": self.fft.connecter}.get(t)
        if f:
            GLib.idle_add(f)

    # the root state, in the top bar
    def _root_etat(self):
        if os.geteuid() == 0:
            self.l_root.set_markup(style.tm('<span foreground="#50FA7B">● root</span>'))
            self.b_root.hide()
        elif self.racine.disponible():
            self.l_root.set_markup(style.tm('<span foreground="#50FA7B">● root (mot de passe donne)</span>'))
            self.b_root.hide()
        else:
            self.l_root.set_markup(style.tm('<span foreground="#FF5555">● pas root</span>'))
            self.b_root.show()
        return False

    def elever(self):
        """Asks for the root password now (once for the whole window)."""
        self.l_root.set_markup(style.tm('<span foreground="#F1FA8C">● mot de passe root...</span>'))
        threading.Thread(target=lambda: (self.racine.demarrer(), GLib.idle_add(self._root_etat)), daemon=True).start()
        return False

    def tic_etats(self):
        for n in ETAPES:
            p = pid_de(n)
            self.etats[n].set_markup('<span foreground="%s">●</span> %s' % (style.tm("#50FA7B") if p else style.tm("#FF5555"), n))
        snr = snr_du_banc()
        if snr is not None:
            self.s_snr.set_value(snr)
            self.l_bruit.set_text("(celui du banc : CALYPSO_BSP_SNR_DB=%g)" % snr)
        else:
            self.l_bruit.set_text("")
        return True

    # ── processing ─────────────────────────────────────────────────────────
    def _tic_cadence(self):
        self.tic()
        # the real rate, over the last second
        t = time.monotonic()
        self._cad_n += 1
        if t - self._cad_t >= 1.0:
            self.cadence_reelle = self._cad_n / (t - self._cad_t)
            self._cad_t, self._cad_n = t, 0
        # nothing is drawn outside the Air tab: no need to wake up 30 times a second
        visible = self.onglets.get_current_page() == 0
        GLib.timeout_add(self.periode if visible else CADENCE_LENTE_MS, self._tic_cadence)
        return False

    def _cadence(self, bouton):
        """The button of the Air tab: 30 images per second, or the slow rate (10)."""
        rapide = bouton.get_active()
        self.periode = CADENCE_RAPIDE_MS if rapide else CADENCE_LENTE_MS
        bouton.set_label("30 img/s" if rapide else "lent (10 img/s)")

    def tic(self):
        t = time.monotonic()
        with self.air.lock:
            t0, d0, u0 = self._cpt
            if t - t0 >= 1.0:
                self.debit = {"DL": (self.air.compte["DL"] - d0) / (t - t0), "UL": (self.air.compte["UL"] - u0) / (t - t0)}
                self._cpt = (t, self.air.compte["DL"], self.air.compte["UL"])
            lot = list(self.air.file[self.sens])
            self.air.file[self.sens].clear()
            autre = "UL" if self.sens == "DL" else "DL"
            lot_autre = list(self.air.file[autre])
            self.air.file[autre].clear()
        if self.onglets.get_current_page() != 0:
            return True                 # the air is only demodulated and drawn while it is looked at
        if not hasattr(self, "iq_sens"):
            self.iq_sens = {"DL": None, "UL": None}     # last burst of each direction, for the I/Q plot
        if not self.gel and lot_autre:
            # the other direction only feeds the I/Q plot (MS above, BTS below): its last burst
            snr = self.s_snr.get_value() if self.c_bruit.get_active() else None
            for fn, tn, bits in reversed(lot_autre[-8:]):
                r = recevoir(bits, snr, self.rng)
                r["fn"], r["tn"] = fn, tn
                if "const" in r or self.iq_sens[autre] is None:
                    self.iq_sens[autre] = r
                    if "const" in r:
                        break
        if not self.gel:
            snr = self.s_snr.get_value() if self.c_bruit.get_active() else None
            # as many bursts per second at both speeds
            for fn, tn, bits in lot[-max(2, int(RAFALES_PAR_S * self.periode / 1000)):]:
                r = recevoir(bits, snr, self.rng)
                r["fn"], r["tn"] = fn, tn
                if "const" in r:
                    self.points.extend(r["const"])
                    self.mesures.append((r["snr"], r["evm"]))
                    self.yeux.append(r["os"].real / max(1e-9, np.max(np.abs(r["os"].real))))
                    self.yeux_n = getattr(self, "yeux_n", 0) + 1
                    self.dernier = r
                elif self.dernier is None:
                    self.dernier = r
            if self.dernier is not None:
                self.iq_sens[self.sens] = self.dernier
            for z in (self.z_const, self.z_oeil, self.z_iq, self.z_corr):
                z.queue_draw()
        self.z_grille.queue_draw()
        d = self.dernier
        snr_m = np.mean([m[0] for m in self.mesures]) if self.mesures else float("nan")
        evm_m = np.mean([m[1] for m in self.mesures]) if self.mesures else float("nan")
        self.l_info.set_text("%s  fn %-7s tn %s  %s%s   SNR %5.1f dB  EVM %5.1f %%   DL %4.0f/s  UL %4.0f/s   %2.0f img/s" % (
            self.sens, d["fn"] if d else "-", d["tn"] if d else "-", d["type"] if d else "-",
            (" TSC%d" % d["tsc"]) if d and d["tsc"] is not None else "", snr_m, evm_m,
            self.debit["DL"], self.debit["UL"], self.cadence_reelle))
        return True
