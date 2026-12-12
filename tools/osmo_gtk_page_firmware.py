# osmo_gtk_page_firmware.py - the phone skins and the firmwares (page Mobile, its firmware half).


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import glob
import os
import re
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_banc import FW_INSTANCE, FW_MODELES, FW_SEUL, GSM_ROOT, GTK_REPO, MG_PID, REPO, cwd_sur  # noqa: E402
from osmo_gtk_infos import _cmd  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageFirmware:
    """The phone skins and the firmwares (page Mobile, its firmware half) (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ THE FIRMWARES of the Mobile tab (its launcher: _onglet_mobile) ═════
    # tools/osmo-firmware-seul.sh lists them (liste) and reads the state of an instance (status):
    # the two lists are what it finds on the disk when the tab opens ("Relire" reads them again),
    # "Lancer" is greyed for a file the bench cannot load, with the reason below. Root actions go
    # through the window's helper, their output into the tab; the screens open as the desktop user.
    # THE SKINS of the phone window: the ones present in data/ (a photo zone file
    # <skin>-zones.json) that osmo-c123-gtk.py knows. With more than one, two
    # arrows next to the list switch from one to the next.
    SKINS_NOMS = {"c123": "Motorola C123", "c139": "Motorola C139", "c115": "Motorola C115",
                  "j100": "Sony Ericsson J100i", "k220": "Sony Ericsson K220i", "c155": "Motorola C155 (dessin)",
                  "dpl10": "Pirelli DP-L10 (dessin)"}

    def _skins(self):
        # every data/<skin>-zones.json: a skin dropped there shows without touching this file
        d = os.path.join(GTK_REPO, "data")
        ks = sorted(os.path.basename(f)[:-len("-zones.json")] for f in glob.glob(os.path.join(d, "*-zones.json")))
        for k in ks:
            self.SKINS_NOMS.setdefault(k, k.upper())
        return ks

    def _skin_choix(self, boite, change):
        """Packs « Habillage », the list and - with several skins - the two arrows; returns the list."""
        boite.pack_start(Gtk.Label(label="Habillage"), False, False, 0)
        combo = Gtk.ComboBoxText()
        combo.append("auto", "selon le firmware")
        skins = self._skins()
        for k in skins:
            combo.append(k, self.SKINS_NOMS[k])
        combo.set_active_id("auto")
        combo.set_tooltip_text("la photo du telephone autour de son ecran")
        ids = ["auto"] + skins

        def tourner(pas):
            i = ids.index(combo.get_active_id() or "auto")
            combo.set_active_id(ids[(i + pas) % len(ids)])
        if len(skins) > 1:
            for fleche, pas, tip in (("go-previous-symbolic", -1, "habillage precedent"), ("go-next-symbolic", 1, "habillage suivant")):
                bt = Gtk.Button.new_from_icon_name(fleche, Gtk.IconSize.BUTTON)
                bt.set_tooltip_text(tip)
                bt.connect("clicked", lambda _b, pas=pas: tourner(pas))
                boite.pack_start(bt, False, False, 0)
                if pas == -1:
                    boite.pack_start(combo, True, True, 0)
        else:
            boite.pack_start(combo, True, True, 0)
        combo.connect("changed", lambda *_: change())
        return combo

    def fw_lister(self):
        """The models and their firmwares, read from the disk (osmo-firmware-seul.sh liste)."""
        try:
            r = subprocess.run(["bash", FW_SEUL, "liste"], capture_output=True, text=True, timeout=20,
                               env=dict(os.environ, GSM_ROOT=GSM_ROOT), cwd=cwd_sur(REPO))
            out, err = r.stdout, r.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            out, err = "", "%s liste : %s\n" % (FW_SEUL, e)
        elfs = {}
        for l in out.splitlines():
            c = l.split("\t")
            if len(c) >= 5:
                elfs.setdefault(c[0], []).append((os.path.basename(c[3]), c[1], c[2], c[4] == "oui", c[5] if len(c) > 5 else ""))
        avant = self.fw_modele.get_active_id()
        self.mg_b_installer2.set_visible("magnetite" not in elfs)
        self.fw_elfs = elfs
        self.fw_modele.remove_all()
        for m in sorted(elfs):
            self.fw_modele.append(m, "%s  -  %s" % (FW_MODELES[m], m) if m in FW_MODELES else m)
        if elfs:
            self.fw_modele.set_active_id(avant if avant in elfs else "compal_e88" if "compal_e88" in elfs else sorted(elfs)[0])
        else:
            self.fw_fichier.remove_all()
            self.fw_note.set_text((err.strip() + "\n" if err.strip() else "") +
                                  "Aucun firmware dans %s : les installer d abord (onglet Installation)."
                                  % os.path.join(GSM_ROOT, "firmware", "board"))
            self._mo_boutons()
        self.fw_etat_lire()
        return False

    def _fw_modele_choisi(self):
        liste = self.fw_elfs.get(self.fw_modele.get_active_id() or "", [])
        self.fw_fichier.remove_all()
        for fichier, app, variante, ok, _note in liste:
            self.fw_fichier.append(fichier, fichier if variante == "flash" else
                                   "%s (%s)%s" % (app, variante or "?", "" if ok else "  -  non lancable ici"))
        noms = [f[0] for f in liste]
        lancables = [f[0] for f in liste if f[3]]
        # the layer1 of a mobile first, else the application "that works", else the first loadable
        defaut = next((f for f in ("layer1.highram.elf", "rssi.highram.elf") if f in lancables), (lancables or noms or [None])[0])
        if defaut:
            self.fw_fichier.set_active_id(defaut)
        else:
            self._fw_fichier_choisi()

    def _fw_choisi(self):
        """(model, file, launchable, note) of the two lists, or None."""
        m, f = self.fw_modele.get_active_id(), self.fw_fichier.get_active_id()
        for fichier, _app, _variante, ok, note in self.fw_elfs.get(m or "", []):
            if fichier == f:
                return m, fichier, ok, note
        return None

    def _fw_app(self, c):
        """The application of a (model, file, ...) choice: "layer1", "rssi", "magnetite"..."""
        for fichier, app, _variante, _ok, _note in self.fw_elfs.get(c[0], []) if c else []:
            if fichier == c[1]:
                return app
        return ""

    def _fw_fichier_choisi(self):
        c = self._fw_choisi()
        # THE PROGRAM LIST FOLLOWS THE KIND OF FIRMWARE (rebuilt when the kind changes, the choice
        # kept within a kind): a layer1 takes a layer-2/3 program; Magnetite is « ms-magnetite »
        # (where the others say « mobile »: its stack is in the firmware, start.sh --ms-only X
        # --ms-magnetite); the others speak no L1CTL: « aucun ».
        genre = self._mo_genre()
        if genre != getattr(self, "_mo_app_genre", None):
            self._mo_app_genre = genre
            self.mo_app.remove_all()
            for i, t in {"layer1": self.MO_PROGRAMMES,
                         "magnetite": (("ms-magnetite", "ms-magnetite (le telephone complet, pile dans le firmware)"),),
                         }.get(genre, (("aucun", "aucun (le firmware seul)"),)):
                self.mo_app.append(i, t)
            self.mo_app.set_active(0)
            if genre == "magnetite" and "2" in [i for i, _t in (self._mo_x_vu or [])]:
                self.mo_x.set_active_id("2")    # where start.sh --ms-magnetite puts it
        self.mo_app.set_sensitive(genre == "layer1")
        self._mo_pret = False
        if c is None:
            self.fw_note.set_text("")
        elif not c[2]:
            self.fw_note.set_markup(style.tm('<span foreground="#FF5555">Non lancable ici</span> : %s. Choisir une variante highram.')
                                    % GLib.markup_escape_text(c[3]))
        elif c[3]:
            self.fw_note.set_markup(style.tm('<span foreground="#F1FA8C">Attention</span> : %s.') % GLib.markup_escape_text(c[3]))
        else:
            self._mo_pret = True
        self._mo_voc_maj()
        self._mo_boutons()

    # THE RULE OF THE LAUNCHER, in one place (the firmware decides, then the program):
    #   layer1     a layer-2/3 program goes over it (mobile, ccch_scan, bcch_scan, cell_log, or
    #              « aucun »); the vocoder only counts for the mobile (the scanners do not speak):
    #              ROM of the DSP by default, gapk on the host.
    #   Magnetite  the stack is in the firmware: no program; the vocoder counts: gapk (the host,
    #              the default: the ROM codec does not keep up in the emulated DSP) or ROM.
    #   the others (rssi, hello_world, menu, loader...): no program, no voice - ROM, greyed.
    def _mo_genre(self):
        c = self._fw_choisi()
        g = self._fw_app(c) if c else ""
        return g if g in ("layer1", "magnetite") else "autre"

    def _mo_voc_maj(self):
        if getattr(self, "mo_voc", None) is None:
            return
        genre = self._mo_genre()
        app = self.mo_app.get_active_id() or "mobile"
        if genre != getattr(self, "_mo_voc_genre", None):       # the default follows the KIND of firmware;
            self._mo_voc_genre = genre                          # within a kind the choice made is kept
            self.mo_voc.set_active_id("gapk" if genre == "magnetite" else "rom")
        self.mo_voc.set_sensitive(genre == "magnetite" or (genre == "layer1" and app == "mobile"))
        if getattr(self, "_mo_pret", False):
            voc = {"rom": "ROM du DSP", "gapk": "gapk (hote)"}.get(self.mo_voc.get_active_id() or "rom")
            if genre == "magnetite":
                quoi = "Magnetite (start.sh --ms-only %s --ms-magnetite %s), vocodeur %s" % (
                    self.mo_x.get_active_id() or "2", "--gapk" if self.mo_voc.get_active_id() == "gapk" else "--vocoder-rom", voc)
            elif genre == "layer1" and app == "mobile":
                quoi = "le layer1 puis mobile dessus, vocodeur %s" % voc
            elif genre == "layer1" and app != "aucun":
                quoi = "le layer1 puis %s dessus (pas de voix)" % app
            else:
                quoi = "le firmware seul (ni couche 2/3 ni voix)"
            self.fw_note.set_text("Pret : « Lancer » demarre %s ; le telephone s affiche tout seul." % quoi)

    @staticmethod
    def _mg_pid():
        """Pid of the Magnetite QEMU if it lives (root process seen from the desktop user: EPERM = alive)."""
        try:
            with open(MG_PID) as f:
                p = int(f.read().strip())
            os.kill(p, 0)
        except PermissionError:
            return p
        except (OSError, ValueError):
            return None
        return p

    def _fw_tic(self):
        if self.onglets.get_nth_page(self.onglets.get_current_page()) is self.mo_page:
            self.fw_etat_lire()
        return True

    def fw_etat_lire(self):
        """State of the chosen instance (osmo-firmware-seul.sh status, no root), read in a thread:
        the firmware loaded there, whoever launched it."""
        if getattr(self, "_fw_lecture", False):
            return
        self._fw_lecture = True
        inst = self._fw_inst()

        def faire():
            GLib.idle_add(self._fw_etat_montrer, _cmd(["env", "OSMO_FW_INSTANCE=%s" % inst, "bash", FW_SEUL, "status"], timeout=10))
        threading.Thread(target=faire, daemon=True).start()

    def _fw_inst(self):
        """The instance chosen in the launcher (FW_INSTANCE while it is not built)."""
        c = getattr(self, "mo_x", None)
        n = c.get_active_id() if c is not None else None
        return n if n and n.isdigit() else str(FW_INSTANCE)

    def _fw_etat_montrer(self, out):
        self._fw_lecture = False
        premiere = (out.splitlines() or [""])[0].replace("[firmware seul] ", "")
        self.fw_marche = premiere.startswith("en marche")
        air = "sur l air du banc" in out
        self.fw_etat.set_markup('<span foreground="%s">●</span> %s%s' % (
            style.tm("#50FA7B") if self.fw_marche else style.tm("#FF5555"), GLib.markup_escape_text(premiere or "etat inconnu"),
            " - sur l air du banc" if air else ""))
        self.fw_etat.set_tooltip_text(out)
        self._mo_boutons()
        return False

    # ── the serial console of a lone firmware: osmocon prints what the phone sends as
    # « got N bytes from modem, data looks like: 4c 61 ... »; those bytes are put back into
    # text, the other lines (osmocon's own) are shown as they are ────────────
    _FW_OCTETS = re.compile(r"^got \d+ bytes from modem, data looks like: ((?:[0-9a-f]{2} )+)")

    def _fw_console(self, txt):
        sortie = []
        for l in txt.split("\n"):
            m = self._FW_OCTETS.match(l)
            if m:
                sortie.append(bytes.fromhex(m.group(1).replace(" ", "")).decode("latin1"))
            elif not l.startswith("got "):
                sortie.append(l + "\n")
        return "".join(c for c in "".join(sortie) if c in "\n\t" or 32 <= ord(c) < 127)

    # one skin per board (the osmocom-bb directory of the firmware): « selon le firmware »
    # shows the phone the firmware was built for, when its photo is in data/
    FW_SKINS = {"compal_e88": "c123", "compal_e86": "c139", "compal_e99": "c155", "pirelli_dpl10": "dpl10",
                "se_j100": "j100", "se_k2xx": "k220", "magnetite": "c139"}
