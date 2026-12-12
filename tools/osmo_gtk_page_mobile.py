# osmo_gtk_page_mobile.py - the page Mobile: the emulated phones, their programs, their logs.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import subprocess

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from osmo_gtk_banc import ADDITION, C123_GTK, FW_SEUL, GSM_ROOT, MG_ENV, MG_IMG, MS_AJOUTER, REPO, RUN_SH, START_SH, cwd_sur  # noqa: E402
from osmo_gtk_procs import instance_vivante, journal_etape, pid_de  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageMobile:
    """The page Mobile: the emulated phones, their programs, their logs (a part of Fenetre, osmo-ms-pont.py)."""

    @staticmethod
    def _mo_marque(n):
        """What was loaded in instance n: ("seul" | "ms", model, file), from the mark its launcher
        left in the RUNDIR (osmo-firmware-seul.sh: firmware-seul; osmo-ms-ajouter.sh: firmware-ms)."""
        d = "/tmp/c54x-pont%s" % ("" if str(n) == "1" else n)
        for genre in ("seul", "ms"):
            try:
                with open("%s/firmware-%s" % (d, genre)) as f:
                    mots = f.read(200).split()
            except OSError:
                continue
            return genre, mots[0] if mots else "", mots[1] if len(mots) > 1 else ""
        # [2026-12-04] THE MAGNETITE OF THE BENCH (start.sh --ms-magnetite, « Demarrer le banc pour Magnetite »)
        # leaves no mark: it is the phone of the bench itself, and it was taken for the osmocom
        # mobile (its empty osmocon.log, the C123 image). Its QEMU runs a flash image (-drive
        # if=pflash), which no osmocom firmware does: ("banc", "magnetite", ...).
        try:
            with open(d + "/qemu.pid") as f, open("/proc/%d/cmdline" % int(f.read().split()[0]), "rb") as c:
                if b"if=pflash" in c.read():
                    return "banc", "magnetite", "c139-flash.img"
        except (OSError, ValueError, IndexError):
            pass
        return None

    def _mo_skin_de(self, marque):
        k = self.mo_skin.get_active_id() or "auto"
        if k != "auto":
            return k
        k = self.FW_SKINS.get(marque[1]) if marque else None
        return k if k and k in self._skins() else "auto"

    def mo_lancer(self):
        """« Lancer »: the chosen firmware in the chosen instance. With a program, the MS (its SIM,
        its layer 2/3 over the layer1: osmo-ms-ajouter.sh lancer); with « aucun », the firmware
        alone (osmo-firmware-seul.sh start). What ran in the instance is stopped first."""
        c, x = self._fw_choisi(), self.mo_x.get_active_id() or ""
        if c is None or not c[2] or not x.isdigit() or x == "1":
            return
        app = self.mo_app.get_active_id() or "mobile"
        if self._fw_app(c) == "magnetite" and not os.path.exists(RUN_SH):
            # [2026-12-11] the PPA bench: the flash image in instance X (qosmocon -n, ti925t), alone
            self._mo_commande(["start", "magnetite", c[1]], script=FW_SEUL, env={"OSMO_FW_INSTANCE": x}, voulu=x)
        elif self._fw_app(c) == "magnetite":
            # as the bench does it: start.sh --ms-only X --ms-magnetite --gapk | --vocoder-rom
            self._mo_commande(["--ms-only", x, "--ms-magnetite",
                               "--gapk" if (self.mo_voc.get_active_id() or "gapk") == "gapk" else "--vocoder-rom"],
                              script=START_SH,
                              env={"MAGNETITE_FLASH": os.path.join(GSM_ROOT, "firmware", "magnetite", c[1])}, voulu=x)
        elif app == "aucun" or self._fw_app(c) != "layer1":
            self._mo_commande(["start", c[0], c[1]], script=FW_SEUL, env={"OSMO_FW_INSTANCE": x}, voulu=x)
        else:
            self._mo_commande(["lancer", x, app, "qemu", self.mo_voc.get_active_id() or "rom", "%s/%s" % (c[0], c[1])])

    def mo_arreter(self):
        x = self.mo_x.get_active_id() or ""
        if not x.isdigit() or x == "1":
            return
        m = self._mo_marque(x)
        if m and m[0] == "seul":
            self._mo_commande(["stop"], script=FW_SEUL, env={"OSMO_FW_INSTANCE": x})
        else:
            self._mo_commande(["arreter", x])

    def mo_ajouter(self):
        """One more phone (instances 5 and up), on the chosen firmware when it is a layer1."""
        c = self._fw_choisi()
        fw = ["--firmware", "%s/%s" % (c[0], c[1])] if c and c[2] and self._fw_app(c) == "layer1" else []
        self._mo_commande(["ajouter", "--sans-ecran"] + fw)

    def mg_installer(self):
        if self.mg_occupe:
            return
        self.mg_occupe = True
        self.fw_note.set_markup(style.tm('<span foreground="#F1FA8C">●</span> installation de Magnetite en cours (long : la sortie est ci-dessous)...'))

        def apres(_rc):
            self.mg_occupe = False
            self.fw_lister()
            self.fw_note.set_text("Magnetite installe : il est dans la liste des telephones." if os.path.isfile(MG_IMG) else
                                  "Installation non aboutie : l image %s n existe pas (sortie : page Journaux, « Fenetre »)." % MG_IMG)
        self._mo_commande(["--magnetite"], script=os.path.join(ADDITION, "addition.sh"), apres=apres)

    # ══ MOBILE: the phones and their firmwares - ONE launcher, one phone shown ══
    # [2026-12-04] The tabs « Firmware » and « Mobile » are one. ONE launcher: the phone model
    # and the firmware (two lists read from $GSM_ROOT/firmware/board and the Magnetite images,
    # tools/osmo-firmware-seul.sh liste), the instance (with what runs there), the layer-2/3
    # program and the vocoder. « Lancer » starts
    #   - a layer1 with a program: the MS, its SIM and its layer 2/3 (osmo-ms-ajouter.sh lancer
    #     X APP qemu VOC MODEL/FILE), same BTS, same ARFCN, socket /tmp/osmocom_l2_X;
    #   - any firmware with « aucun » (rssi, hello_world, menu, loader, Magnetite, or a layer1
    #     left without layer 2/3): the firmware alone (osmo-firmware-seul.sh start).
    # « Ajouter un telephone » is osmo-ms-ajouter.sh ajouter: one more phone with its own SIM
    # (instances 5 and up), on the chosen firmware when it is a layer1.
    # ONE phone shown: the photo of the chosen instance with its live screen and its keys is
    # tools/osmo-c123-gtk.py --plug, embedded here (Gtk.Socket), in the skin of its board; next to
    # it the output of the running command, then the osmocon log of that instance (the serial
    # console put back into text for a lone firmware, the rvinterf traces for Magnetite).
    MO_PROGRAMMES = (("mobile", "mobile (un telephone complet)"), ("ccch_scan", "ccch_scan (ecoute du CCCH)"),
                     ("bcch_scan", "bcch_scan (lecture du BCCH)"), ("cell_log", "cell_log (journal des cellules)"),
                     ("aucun", "aucun (le firmware seul)"))

    def _onglet_mobile(self):
        # [2026-12-04] TWO COLUMNS. On the left THE PHONE SHOWN, full height on the instrument
        # surface: which one, its photo and live screen, its skin, switching it off. On the right
        # what one DOES, top to bottom: launch a phone (a form: model, firmware, instance, program,
        # vocoder), the phones added on the cell of the bench, then the log of the phone shown.
        # The long sentences that explained each block are the tooltips of their titles.
        b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.mo_page = b
        self.mo_proc = None
        self.mo_occupe = False
        self.mg_occupe = False
        self.fw_elfs = {}           # model -> [(file, app, variant, launchable, note)]
        self.fw_marche = False

        def titre(texte, aide):
            t = Gtk.Label(xalign=0)
            t.set_markup("<b>%s</b>" % texte)
            t.set_tooltip_text(aide)
            return t

        def champ(texte):
            return Gtk.Label(label=texte, xalign=0)

        # ── left: the phone shown ───────────────────────────────────────────
        gauche = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.pack_start(gauche, False, False, 0)
        gauche.pack_start(titre("Telephone affiche", "le telephone montre ici, avec son ecran vivant et son clavier ; "
                                "son journal est a droite"), False, False, 0)
        self.mo_qui = Gtk.ComboBoxText()
        self.mo_qui.connect("changed", lambda *_: self.mo_afficher())
        gauche.pack_start(self.mo_qui, False, False, 0)
        self.mo_cadre = Gtk.ScrolledWindow()
        self.mo_cadre.get_style_context().add_class("osmo-instrument")
        self.mo_cadre.set_size_request(290, 300)
        gauche.pack_start(self.mo_cadre, True, True, 0)
        l = Gtk.Box(spacing=6)
        gauche.pack_start(l, False, False, 0)
        self.mo_skin = self._skin_choix(l, self.mo_afficher)
        self.mo_b_retirer = Gtk.Button(label="Eteindre ce telephone")
        self.mo_b_retirer.set_tooltip_text("eteint le telephone affiche, s il a ete ajoute d ici")
        self.mo_b_retirer.connect("clicked", lambda *_: self.mo_retirer())
        gauche.pack_start(self.mo_b_retirer, False, False, 0)

        # ── right: launch a phone ───────────────────────────────────────────
        droite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.pack_start(droite, True, True, 0)
        droite.pack_start(titre("Lancer un telephone emule",
                                "un firmware dans une instance : un telephone emule de plus a cote du banc (il ecoute l air "
                                "du banc s il tourne), seul ou avec sa couche 2/3"), False, False, 0)
        g = Gtk.Grid(column_spacing=8, row_spacing=6)
        droite.pack_start(g, False, False, 0)
        g.attach(champ("Telephone"), 0, 0, 1, 1)
        self.fw_modele = Gtk.ComboBoxText()
        self.fw_modele.set_tooltip_text("les dossiers de %s, et Magnetite (le vrai firmware TI du C139) s il est installe"
                                        % os.path.join(GSM_ROOT, "firmware", "board"))
        self.fw_modele.connect("changed", lambda *_: self._fw_modele_choisi())
        self.fw_modele.set_hexpand(True)
        g.attach(self.fw_modele, 1, 0, 1, 1)
        g.attach(champ("Firmware"), 0, 1, 1, 1)
        self.fw_fichier = Gtk.ComboBoxText()
        self.fw_fichier.set_tooltip_text("les .elf du telephone choisi : application (variante)")
        self.fw_fichier.connect("changed", lambda *_: self._fw_fichier_choisi())
        self.fw_fichier.set_hexpand(True)
        g.attach(self.fw_fichier, 1, 1, 1, 1)
        bt = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        bt.set_tooltip_text("relit les firmwares presents sur le disque et les telephones en marche")
        bt.connect("clicked", lambda *_: self.mo_ouvrir())
        g.attach(bt, 2, 0, 1, 1)
        g.attach(champ("Instance"), 0, 2, 1, 1)
        # EVERY INSTANCE, WITH WHAT RUNS THERE NOW: the list is rebuilt by _mo_tic when an instance
        # starts or stops (1 is the bench's own: shown, nothing is launched in it from here)
        self.mo_x = Gtk.ComboBoxText()
        self._mo_x_vu = None
        self.mo_x.set_tooltip_text("l instance Calypso (MS X) ou tourne ce firmware : son socket est /tmp/osmocom_l2_X ; plusieurs "
                                   "firmwares = plusieurs instances. La liste suit ce qui tourne dans chacune : prendre une "
                                   "instance libre (2 et 3 sont aussi celles du mobile du banc et du telephone du TS1 ; "
                                   "ce qui tourne dans l instance choisie est arrete d abord)")
        g.attach(self.mo_x, 1, 2, 1, 1)
        g.attach(champ("Programme"), 0, 3, 1, 1)
        l = Gtk.Box(spacing=6)
        g.attach(l, 1, 3, 1, 1)
        self.mo_app = Gtk.ComboBoxText()
        for i, t in self.MO_PROGRAMMES:
            self.mo_app.append(i, t)
        self.mo_app.set_active_id("mobile")
        self._mo_app_genre = "layer1"
        self.mo_app.set_tooltip_text("la couche 2/3 posee sur un firmware layer1 (start.sh --ms-only X --<programme>) ; rssi, "
                                     "hello_world, menu, loader et Magnetite n en ont pas : « aucun », liste grisee. Elle se "
                                     "change aussi de la page « Couche 2/3 », en choisissant cette instance")
        l.pack_start(self.mo_app, True, True, 0)
        self.mo_voc = self._vocodeur_choix(l)       # these MS are QEMU chains
        self.mo_voc.set_tooltip_text("qui code la voix : la ROM du DSP emule ou gapk sur l hote. Mobile sur un layer1 : ROM par "
                                     "defaut. Magnetite : gapk par defaut (le codec ROM ne tient pas le temps reel dans le DSP "
                                     "emule ; la voix est alors codee par le pont si le banc tourne en --ms-magnetite --gapk). "
                                     "Grise quand rien ne parle (ccch_scan, bcch_scan, cell_log, firmware seul)")
        self._mo_voc_genre = None
        self._mo_pret = False
        self.mo_app.connect("changed", lambda *_: self._mo_voc_maj())
        self.mo_voc.connect("changed", lambda *_: self._mo_voc_maj())

        l = Gtk.Box(spacing=6)
        droite.pack_start(l, False, False, 0)
        self.mo_b_x_lancer = Gtk.Button(label="Lancer")
        self.mo_b_x_lancer.get_style_context().add_class("suggested-action")
        self.mo_b_x_lancer.set_tooltip_text("lance ce firmware dans l instance choisie, avec ce programme (ou seul) ; "
                                            "rien du banc n est relance")
        self.mo_b_x_lancer.connect("clicked", lambda *_: self.mo_lancer())
        l.pack_start(self.mo_b_x_lancer, False, False, 0)
        self.mo_b_x_arreter = Gtk.Button(label="Arreter l instance")
        self.mo_b_x_arreter.set_tooltip_text("arrete l instance choisie seulement ; le banc n est pas touche")
        self.mo_b_x_arreter.connect("clicked", lambda *_: self.mo_arreter())
        l.pack_start(self.mo_b_x_arreter, False, False, 0)
        # ANY MS, not only 2..5: the swap applies to the phone SHOWN below (the
        # bench's mobile, an added phone, a lone layer1) - else to the instance chosen here
        # [2026-12-04] no "Changer le programme" here any more: the layer 2/3 of a phone that runs
        # is changed on the page « Couche 2/3 » (one place for it); here a phone is started and stopped
        self.fw_etat = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        l.pack_start(self.fw_etat, True, True, 6)
        self.fw_note = Gtk.Label(xalign=0, wrap=True)
        self.fw_note.get_style_context().add_class("osmo-page-resume")
        droite.pack_start(self.fw_note, False, False, 0)
        self.mg_b_installer2 = Gtk.Button(label="Installer FreeCalypso Magnetite (le vrai firmware du C139)")
        self.mg_b_installer2.set_tooltip_text("addition.sh --magnetite : Wine, compilateur TI, compilation ; long, une seule fois. "
                                              "Il apparait ensuite dans la liste des telephones.")
        self.mg_b_installer2.set_halign(Gtk.Align.START)
        self.mg_b_installer2.set_no_show_all(True)
        self.mg_b_installer2.connect("clicked", lambda *_: self.mg_installer())
        droite.pack_start(self.mg_b_installer2, False, False, 0)

        # ── right: the phones added on the cell of the bench ────────────────
        droite.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        l = Gtk.Box(spacing=6)
        droite.pack_start(l, False, False, 0)
        l.pack_start(titre("Sur la cellule du banc", "un telephone de plus sur le reseau, comme en allumer un : sa carte SIM, "
                           "son numero, il s inscrit sur la cellule du banc"), False, False, 0)
        self.mo_b_ajouter = Gtk.Button(label="Ajouter un telephone")
        self.mo_b_ajouter.set_tooltip_text("osmo-ms-ajouter.sh ajouter : le banc doit tourner (la cellule est sa radio). "
                                           "Il prend le firmware choisi ci-dessous si c est un layer1, sinon celui du banc")
        self.mo_b_ajouter.connect("clicked", lambda *_: self.mo_ajouter())
        l.pack_start(self.mo_b_ajouter, False, False, 6)
        self.mo_b_tous = Gtk.Button(label="Eteindre les telephones ajoutes")
        self.mo_b_tous.connect("clicked", lambda *_: self._mo_commande(["retirer", "tous"]))
        l.pack_start(self.mo_b_tous, False, False, 0)
        self.mo_etat = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        l.pack_start(self.mo_etat, True, True, 6)

        # ── right: the log of the phone shown ───────────────────────────────
        droite.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
        l = Gtk.Box(spacing=6)
        droite.pack_start(l, False, False, 0)
        # WHICH LOG next to the phone (the photo and its live screen stay in both cases)
        l.pack_start(titre("Journal", "le journal du telephone affiche a gauche"), False, False, 0)
        self.mo_journal = Gtk.ComboBoxText()
        self.mo_journal.append("osmocon", "osmocon (le firmware)")
        self.mo_journal.append("l23", "couche 2/3 (mobile.log)")
        self.mo_journal.set_active_id("osmocon")
        self.mo_journal.set_tooltip_text("le journal montre a droite du telephone : osmocon (la console du firmware), la couche 2/3 de "
                                         "l instance (mobile.log : mobile, ccch_scan, bcch_scan, cell_log ; pour Magnetite ses traces "
                                         "rvinterf), et quand l instance les a : QEMU (l ARM emule et ses peripheriques) et DSP "
                                         "(c54x_exe). Le telephone reste affiche dans tous les cas")
        self._mo_journal_vu = [("osmocon", "osmocon (le firmware)"), ("l23", "couche 2/3 (mobile.log)")]
        self._mo_journal_h = self.mo_journal.connect("changed", lambda *_: self._mo_journal_choisi())
        l.pack_start(self.mo_journal, False, False, 6)
        self.mo_log_titre = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.mo_log_titre.get_style_context().add_class("osmo-page-resume")
        l.pack_start(self.mo_log_titre, True, True, 0)
        self.mo_log, sw = self._texte(200, sombre=True)
        droite.pack_start(sw, True, True, 0)
        self.mo_log_vu = None
        self._mo_x_remplir()

        def instance_choisie(*_):
            if self.mo_x.get_active_id():       # not the empty moment of a rebuilt list
                self._mo_boutons()
                self.fw_etat_lire()
        self.mo_x.connect("changed", instance_choisie)
        b.connect("destroy", lambda *_: self._mo_fermer())
        GLib.timeout_add(1000, self._mo_tic)
        GLib.timeout_add(3000, self._fw_tic)
        return b

    def mo_ouvrir(self):
        """The tab opens (or « Relire »): the firmwares on the disk, then the phones that run."""
        self.fw_lister()
        self.mo_lister()

    @staticmethod
    def _mo_vivant(n):
        """Instance n runs (pid of its DSP; a root process seen from the desktop user: EPERM = alive)."""
        # [2026-12-11] pid_de: the RUNDIR of an instance, and for the bench's own (1) the PPA
        # bench's c54x_exe, or its QEMU alone (osmo-all --no-rom)
        return bool(pid_de("dsp", n) or (n == 1 and pid_de("qemu")) or (n != 1 and instance_vivante(n)))

    MO_INSTANCES = (1, 2, 3, 4, 5, 6)   # from 1, the bench's own (shown, not launched from here)

    def _mo_occupant(self, n):
        """What runs in instance n, in a few words ("" = free). Files only, no root needed."""
        e = {}
        try:
            with open("/run/osmo-ms/ms-%d.env" % n) as f:      # written by osmo-ms-ajouter.sh (L1=, APP=)
                e = dict(l.strip().split("=", 1) for l in f if "=" in l)
        except (OSError, ValueError):
            pass
        if e.get("L1") in ("faketrx", "virtphy"):           # no Calypso chain: no dsp.pid to look at
            return "%s (%s)" % (e.get("APP") or "MS", e["L1"])
        if not self._mo_vivant(n):
            return ""
        if n == 1:
            m = self._mo_marque(1)
            return "le banc (%s)" % ("sa radio" if os.path.exists("/tmp/c54x-pont2/air.pid") else
                                     "Magnetite" if m and m[1] == "magnetite" else "son mobile")
        d = "/tmp/c54x-pont%d" % n
        if os.path.exists(d + "/firmware-seul"):            # the mark of tools/osmo-firmware-seul.sh
            try:
                with open(d + "/firmware-seul") as f:
                    nom = f.read(120).strip()   # "model file", written at launch
            except OSError:
                nom = ""
            return "firmware seul (%s)" % nom if nom else "firmware seul"
        if e.get("APP"):
            return e["APP"]
        quoi = {2: "le mobile du banc", 3: "la 2e radio"}.get(n, "en marche")
        try:
            with open(d + "/firmware-ms") as f:             # the mark of tools/osmo-ms-ajouter.sh: the firmware chosen
                nom = f.read(120).strip()
        except OSError:
            nom = ""
        return "MS (%s)" % nom if nom else quoi

    def _mo_x_remplir(self):
        """The MS list: one line per instance with its occupant; rebuilt only when it changes."""
        lignes = []
        for n in self.MO_INSTANCES:
            quoi = self._mo_occupant(n)
            lignes.append((str(n), "%d - %s" % (n, quoi or "libre")))
        if lignes == self._mo_x_vu:
            return
        self._mo_x_vu = lignes
        avant = self.mo_x.get_active_id()
        self.mo_x.remove_all()
        for i, t in lignes:
            self.mo_x.append(i, t)
        libres = [i for i, t in lignes if t.endswith(" - libre")]
        libres = [i for i in libres if i != "1"]            # 1 is never a place to start an MS
        self.mo_x.set_active_id(avant or (("5" if "5" in libres else libres[-1]) if libres else "5"))

    def _mo_vivants(self):
        return [n for n in range(1, 17) if self._mo_vivant(n)], self._mg_pid() is not None

    def mo_lister(self, doux=False, choisir=None):
        """doux: called by the timer - the phone shown stays in place if it still runs.
        choisir: the MS just launched ("Lancer cette MS") - it enters the Telephone menu and becomes
        the phone shown. While a command runs (mo_occupe) the menu follows what starts, but no screen
        is opened: the right pane shows the command, the screen comes when it has finished."""
        choisir = choisir or getattr(self, "_mo_voulu", None)
        roles = {1: "la radio du banc (ou son mobile)", 2: "le mobile du banc", 3: "la 2e radio", 4: "le firmware seul",
                 13: "firmware seul", 14: "firmware seul", 15: "firmware seul", 16: "firmware seul"}
        avant = self.mo_qui.get_active_id()
        self._mo_gel = True
        self.mo_qui.remove_all()
        vivants = [n for n in range(1, 17) if self._mo_vivant(n)]
        for n in vivants:
            # what really runs there (a mobile launched from here, a lone firmware), else its usual role
            quoi = self._mo_occupant(n) if n in self.MO_INSTANCES else ""
            self.mo_qui.append(str(n), "%d - %s" % (n, quoi or roles.get(n, "telephone ajoute")))
        if self._mg_pid() is not None:
            self.mo_qui.append("mg", "Magnetite C139")
        self._mo_gel = False
        ids = [str(n) for n in vivants] + (["mg"] if self._mg_pid() is not None else [])
        ajoutes = [n for n in vivants if 5 <= n <= 12]
        self.mo_etat.set_markup('<span foreground="%s">●</span> %s' % (
            (style.tm("#50FA7B"), "%d telephone(s) ajoute(s) : %s" % (len(ajoutes), ", ".join(map(str, ajoutes)))) if ajoutes
            else (style.tm("#888888"), "aucun telephone ajoute")))
        self._mo_vivants_vu = (vivants, self._mg_pid() is not None)
        self._mo_x_remplir()
        if self.mo_occupe:
            self._mo_gel = True                 # a command runs: the menu only, the screen afterwards
            if ids:
                self.mo_qui.set_active_id(choisir if choisir in ids else avant if avant in ids else ids[0])
            self._mo_gel = False
        elif choisir in ids:
            self._mo_voulu = None
            self._mo_gel = True
            self.mo_qui.set_active_id(choisir)
            self._mo_gel = False
            self.mo_afficher()                  # even if it was already the active line: its screen is (re)opened
        elif ids and doux and avant in ids and self.mo_proc is not None and self.mo_proc.poll() is None:
            self._mo_gel = True                 # same phone, still running: its screen is not redone
            self.mo_qui.set_active_id(avant)
            self._mo_gel = False
        elif ids:
            # the newest added phone first, else the bench's mobile, else what runs
            self.mo_qui.set_active_id(avant if avant in ids else str(ajoutes[-1]) if ajoutes else "2" if "2" in ids else ids[0])
            if self.mo_proc is None:
                self.mo_afficher()              # same line as before (no "changed"): its screen was closed by a command
        else:
            self._mo_fermer()
            self.mo_log_titre.set_text("Aucun telephone en marche : demarrer le banc, puis « Ajouter un telephone » ou « Lancer ».")
        self._mo_boutons()
        return False

    def _mo_boutons(self):
        q = self.mo_qui.get_active_id() or ""
        self.mo_b_ajouter.set_sensitive(not self.mo_occupe)
        self.mo_b_retirer.set_sensitive(not self.mo_occupe and q.isdigit() and 5 <= int(q) <= 12)
        self.mo_b_tous.set_sensitive(not self.mo_occupe)
        c, x = self._fw_choisi(), self.mo_x.get_active_id() or ""
        ici = not self.mo_occupe and x.isdigit() and x != "1"      # 1 is the bench's own
        self.mo_b_x_lancer.set_sensitive(ici and bool(c and c[2]))
        self.mo_b_x_arreter.set_sensitive(ici)
        # the program swap is for a layer1: « ms-magnetite » is not a program one can put over it
        self.mg_b_installer2.set_sensitive(not self.mo_occupe)

    def _mo_cible(self):
        """The instance the program swap applies to: the phone shown (2 and up), else the MS chosen."""
        q = self.mo_qui.get_active_id() or ""
        return q if q.isdigit() and int(q) >= 2 else (self.mo_x.get_active_id() or "5")

    def _mo_fermer(self):
        p, self.mo_proc = self.mo_proc, None
        if p is not None and p.poll() is None:
            p.terminate()
        c = self.mo_cadre.get_child()
        if c is not None:
            self.mo_cadre.remove(c)

    def mo_afficher(self):
        """The chosen phone in the left frame; on the right the log picked in « Journal »."""
        if getattr(self, "_mo_gel", False):
            return
        q = self.mo_qui.get_active_id()
        self._mo_fermer()
        self._mo_boutons()
        self.mo_log_vu = None
        if not q:
            return
        prise = Gtk.Socket()
        self.mo_cadre.add(prise)
        self.mo_cadre.show_all()
        if not prise.get_realized():
            prise.realize()
        argv = ["/usr/bin/python3", C123_GTK, "--plug", str(prise.get_id()), "--hauteur", "500"]
        env = dict(os.environ)
        if q == "mg":
            argv += ["--modele", "c139"]
            env.update(MG_ENV)
        else:
            argv += ["--instance", q, "--modele", self._mo_skin_de(self._mo_marque(q))]
        self._mo_log_choisir()
        try:
            self.mo_proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:
            self.mo_log_titre.set_text("ecran du telephone : %s" % e)
        self._mo_log_lire()

    def _mo_log_choisir(self):
        """The log of the phone shown, by the « Journal » list: osmocon (the firmware side: the osmocon
        log, the serial console put back into text for a lone firmware, the rvinterf traces for
        Magnetite) or the layer 2/3 of the instance (mobile.log, whatever the program)."""
        q = self.mo_qui.get_active_id()
        if not q:
            return
        self.mo_log_console = False
        self.mo_log_absent = None
        m = ("seul", "magnetite", "") if q == "mg" else self._mo_marque(q)   # what its launcher loaded there
        d = "/dev/shm/magnetite" if q == "mg" else "/tmp/c54x-pont%s" % ("" if q == "1" else q)

        def fj(nom):
            """[2026-12-11] the log of the bench's own phone (instance 1) on the PPA bench: osmo-all's
            and interface's (journal_etape), unless a bench from before wrote the RUNDIR."""
            if q == "1" and not os.path.exists("%s/%s.log" % (d, nom)):
                return journal_etape(nom)
            return "%s/%s.log" % (d, nom)
        mg = bool(m and m[1] == "magnetite")
        # [2026-12-04] THE LIST FOLLOWS THE PHONE SHOWN: QEMU and DSP are offered when the instance
        # has these logs (a Calypso chain; not faketrx / virtphy). For a Magnetite of an instance
        # the firmware entry IS QEMU's log, so it is not listed twice.
        mg_inst = mg and q != "mg"
        choix = [("osmocon", "firmware (journal de QEMU)" if mg_inst else "osmocon (le firmware)"),
                 ("l23", "couche 2/3 (traces rvinterf)" if mg else "couche 2/3 (mobile.log)")]
        if not mg_inst and os.path.exists(fj("qemu")):
            choix.append(("qemu", "QEMU (l ARM emule)"))
        if os.path.exists(fj("dsp")):
            choix.append(("dsp", "DSP (c54x_exe)"))
        # the bridge is the one of the bench (it serves instance 1, and the others through the
        # air); the air writes its own air.log (relay between Calypsos) or speaks in the log of
        # the bridge that launched it (lines « air : », shown alone)
        pont = next((c for c in (fj("pont"), "/dev/shm/pont.log") if os.path.exists(c)), None) if q != "mg" else None
        air = d + "/air.log" if os.path.exists(d + "/air.log") else None
        if pont:
            choix.append(("pont", "pont (BTS <-> telephones)"))
        if air or pont:
            choix.append(("air", "air (les autres instances)"))
        if choix != self._mo_journal_vu:
            self._mo_journal_vu = choix
            avant = self.mo_journal.get_active_id()
            self.mo_journal.handler_block(self._mo_journal_h)
            self.mo_journal.remove_all()
            for i, t in choix:
                self.mo_journal.append(i, t)
            self.mo_journal.set_active_id(avant if avant in [i for i, _t in choix] else "osmocon")
            self.mo_journal.handler_unblock(self._mo_journal_h)
        j = self.mo_journal.get_active_id() or "osmocon"
        self.mo_log_filtre = None
        if j in ("pont", "air"):
            self.mo_log_chemin = pont if j == "pont" or not air else air
            if j == "air" and not air:
                self.mo_log_filtre = "air"
            self.mo_log_titre.set_text("%s : %s" % (
                "pont" if j == "pont" else "air" if air else "air (ses lignes dans le journal du pont)", self.mo_log_chemin))
            return
        if j in ("qemu", "dsp"):
            self.mo_log_chemin = fj(j)
            self.mo_log_titre.set_text("%s : %s" % ("QEMU (ARM, peripheriques)" if j == "qemu" else "DSP C54x (c54x_exe)",
                                                    self.mo_log_chemin))
            return
        l23 = j == "l23"
        if l23:
            self.mo_log_chemin = fj("mobile")
            prog = "aucune" if q == "mg" else self._l23_prog(int(q))[0]
            genre = "couche 2/3 (%s)" % ("pas de programme" if prog == "aucune" else prog)
            if mg:
                # the layer 2/3 of a Magnetite is in the firmware: its traces (RVTMUX), decoded by rvinterf
                self.mo_log_chemin = d + "/rvinterf.log"
                genre = "couche 2/3 dans le firmware Magnetite (traces rvinterf)"
                self.mo_log_absent = ("Magnetite : la couche 2/3 est dans le firmware, ses traces sont decodees par rvinterf,\n"
                                      "qui n est pas installe ici (/opt/GSM/fc-host-tools ; « Demarrer le banc pour Magnetite » le compile).\n"
                                      "Le journal du firmware : « osmocon (le firmware) ».\n")
            elif m and m[0] == "seul":
                self.mo_log_absent = ("Firmware seul (%s %s) : pas de couche 2/3 sur cette instance.\n"
                                      "Sa console : journal « osmocon (le firmware) ».\n" % m[1:])
            elif prog == "aucune":
                self.mo_log_absent = ("Pas de couche 2/3 sur cette instance : la lancer avec « Changer le programme du "
                                      "telephone affiche ».\n")
        elif mg:
            # Magnetite has no osmocon: the log of its firmware is QEMU's (UART, SIM, keypad...), as
            # before rvinterf was installed; the rvinterf traces are the « couche 2/3 » entry.
            # scripts/magnetite-c139.sh (q == "mg") only has rvinterf.log.
            self.mo_log_chemin = os.path.join(d, "rvinterf.log" if q == "mg" else "qemu.log")
            genre = "traces du firmware Magnetite"
        else:
            self.mo_log_chemin = fj("osmocon")
            self.mo_log_console = bool(m and m[0] == "seul")
            genre = "console du firmware %s %s" % m[1:] if self.mo_log_console else \
                "osmocon (%s %s)" % m[1:] if m else "osmocon"
        self.mo_log_titre.set_text("%s : %s" % (genre, self.mo_log_chemin))

    def _mo_journal_choisi(self):
        """« Journal » changed: the right pane only - the phone and its screen are not touched."""
        if self.mo_occupe or not self.mo_qui.get_active_id():
            return                              # a command runs: its output stays, the choice applies after
        self.mo_log_vu = None
        self._mo_log_choisir()
        self._mo_log_lire()

    def _mo_log_lire(self):
        ch = getattr(self, "mo_log_chemin", None)
        if not ch:
            return
        try:
            st = os.stat(ch)
            if (st.st_size, st.st_mtime_ns) == self.mo_log_vu:
                return
            self.mo_log_vu = (st.st_size, st.st_mtime_ns)
            console = getattr(self, "mo_log_console", False)    # a lone firmware: its serial console as text
            filtre = getattr(self, "mo_log_filtre", None)       # only the lines starting with this word
            debut = max(0, st.st_size - (160000 if console else 600000 if filtre else 24000))
            with open(ch, "rb") as f:
                f.seek(debut)
                txt = f.read().decode("utf-8", "replace")
            if console:
                txt = self._fw_console(txt.split("\n", 1)[-1] if debut else txt)
            if filtre:
                txt = "\n".join([l for l in txt.split("\n") if l.startswith(filtre)][-400:]) + "\n"
        except OSError as e:
            if self.mo_log_vu != "x":
                self.mo_log_vu = "x"
                self._remplir(self.mo_log, getattr(self, "mo_log_absent", None) or "(journal pas encore la : %s)\n" % e)
            return
        # [2026-12-04] the followed log (osmocon, QEMU, DSP, bridge...): follows while its scrollbar is
        # at the bottom, stays put while read higher up -- _remplir sent it back down at every tick
        txt = re.sub(r"\x1b\[[0-9;]*m", "", txt)
        self._actualiser_journal(self.mo_log, (ch, filtre, console), txt, [(txt, None, False)])

    def _mo_tic(self):
        if self.onglets.get_tab_label_text(self.onglets.get_nth_page(self.onglets.get_current_page())) == "Mobile":
            self._mo_log_lire()
            # the instances followed: both lists (MS, Telephone) when one starts or stops
            self._mo_x_remplir()
            # also while a command runs: the MS being launched enters the Telephone menu as soon as its
            # chain is alive (mo_lister then touches the menu only)
            if self._mo_vivants() != getattr(self, "_mo_vivants_vu", None):
                self.mo_lister(doux=True)
        return True

    def _mo_commande(self, args, script=MS_AJOUTER, env=None, voulu=None, apres=None):
        """One root command of the tab at a time (osmo-ms-ajouter.sh, or another script: the lone
        firmware, the Magnetite installation), its output in the right pane."""
        if self.mo_occupe:
            return
        self.mo_occupe = True
        # the MS this command starts (lancer X, changer N, start in X): the one the Telephone menu must show next
        self._mo_voulu = voulu or (args[1] if len(args) > 1 and args[0] in ("lancer", "changer") and str(args[1]).isdigit() else None)
        self._mo_boutons()
        self._mo_fermer()
        argv = ["bash", script] + args
        apres_cmd = apres
        self.mo_log_chemin = None
        self.mo_log_titre.set_text("$ %s   [root]" % " ".join(argv))
        self._remplir(self.mo_log, "")

        def apres(rc):
            self.mo_occupe = False
            if apres_cmd:
                apres_cmd(rc)
            self.mo_lister()
            self._mo_voulu = None       # launch failed: nothing to jump to later
            self.fw_etat_lire()
        self.lancer([], argv=argv, cwd=cwd_sur(REPO), ecrire=lambda t: self._ajouter_couleur(self.mo_log, t) and False,
                    root=True, env=dict({"GSM_ROOT": GSM_ROOT}, **(env or {})), apres=apres)

    def mo_retirer(self):
        q = self.mo_qui.get_active_id() or ""
        if q.isdigit() and 5 <= int(q) <= 12:
            self._mo_commande(["retirer", q])
