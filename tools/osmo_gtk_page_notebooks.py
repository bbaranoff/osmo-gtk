# osmo_gtk_page_notebooks.py - the page Notebooks: cells run by a kernel of the window.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import json
import os
import re
import signal
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_banc import REPO  # noqa: E402
from osmo_gtk_catalogues import NOTEBOOKS  # noqa: E402
from osmo_gtk_markdown import NB_CSS, NOYAU, md_buffer, py_colorer  # noqa: E402
from osmo_gtk_procs import executer  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageNotebooks:
    """The page Notebooks: cells run by a kernel of the window (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ NOTEBOOKS: the wiki's Jupyter notebooks, runnable here ═════════════
    # One python3 per notebook acts as the kernel: the cells share its
    # namespace (the helpers of the first cell serve the next ones), a
    # %%bash cell runs in bash, the value of a last expression is printed,
    # as in Jupyter. "Interrompre" sends SIGINT to its process group.
    def _onglet_notebooks(self):
        from gi.repository import Gdk
        css = Gtk.CssProvider()
        css.load_from_data(NB_CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        haut = Gtk.Box(spacing=6)
        haut.get_style_context().add_class("nb-barre")
        b.pack_start(haut, False, False, 0)
        self.nb_combo = Gtk.ComboBoxText()
        for f in NOTEBOOKS:
            self.nb_combo.append_text(os.path.basename(f))
        self.nb_combo.connect("changed", lambda *_: self.nb_ouvrir())
        haut.pack_start(self.nb_combo, False, False, 0)
        for lab, icone, f in (("Tout executer", "media-playback-start-symbolic", self.nb_tout),
                              ("Interrompre", "media-playback-stop-symbolic", self.nb_interrompre),
                              ("Redemarrer le noyau", "view-refresh-symbolic", self.nb_redemarrer),
                              ("Enregistrer", "document-save-symbolic", self.nb_enregistrer)):
            bt = Gtk.Button(label=lab, image=Gtk.Image.new_from_icon_name(icone, Gtk.IconSize.BUTTON),
                            always_show_image=True)
            bt.connect("clicked", lambda _b, f=f: f())
            haut.pack_start(bt, False, False, 0)
        self.nb_etat = Gtk.Label(xalign=0)
        self.nb_etat.get_style_context().add_class("nb-pastille")
        haut.pack_end(self.nb_etat, False, False, 0)
        self.nb_boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.nb_boite.set_border_width(18)
        self.nb_boite.set_margin_start(40)
        self.nb_boite.set_margin_end(40)
        self.nb_sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                        vscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        fond = Gtk.EventBox()
        fond.get_style_context().add_class("nb-fond")
        fond.add(self.nb_boite)
        self.nb_sw.add(fond)
        b.pack_start(self.nb_sw, True, True, 0)
        self.nb_noyau = None
        self.nb_cellules = []
        self.nb_file = []
        self.nb_courante = None
        self.nb_compteur = 0
        if NOTEBOOKS:
            self.nb_combo.set_active(0)
        return b

    def _nb_classe(self, k, classe):
        """The look of a code cell: '', nb-encours, nb-ok or nb-ko."""
        ctx = self.nb_cellules[k]["carte"].get_style_context()
        for c in ("nb-encours", "nb-ok", "nb-ko"):
            ctx.remove_class(c)
        if classe:
            ctx.add_class(classe)

    def nb_ouvrir(self):
        i = self.nb_combo.get_active()
        if i < 0:
            return
        self.nb_redemarrer(silence=True)
        for w in self.nb_boite.get_children():
            self.nb_boite.remove(w)
        self.nb_chemin = NOTEBOOKS[i]
        with open(self.nb_chemin) as f:
            self.nb_json = json.load(f)
        self.nb_cellules = []
        self.nb_compteur = 0
        base = os.path.dirname(self.nb_chemin)

        def lien(u):
            subprocess.Popen(["xdg-open", u], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        for n, c in enumerate(self.nb_json.get("cells", [])):
            src = "".join(c.get("source", []))
            if c.get("cell_type") == "markdown":
                # the same interpreter as the Wiki tab: headings, tables, images, links
                t = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD,
                                 left_margin=6, right_margin=6)
                t.get_style_context().add_class("nb-md")
                md_buffer(t.get_buffer(), src, vue=t, base=base, ouvrir=lien)
                self.nb_boite.pack_start(t, False, False, 0)
                continue
            if c.get("cell_type") != "code":
                continue
            carte = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            carte.get_style_context().add_class("nb-carte")
            ligne = Gtk.Box(spacing=8)
            ligne.get_style_context().add_class("nb-entete")
            bt = Gtk.Button(label="▶", tooltip_text="executer cette cellule")
            bt.get_style_context().add_class("nb-run")
            num = Gtk.Label(label="[ ]", xalign=0)
            num.get_style_context().add_class("nb-num")
            statut = Gtk.Label(xalign=1)
            ligne.pack_start(bt, False, False, 0)
            ligne.pack_start(num, False, False, 0)
            ligne.pack_end(statut, False, False, 4)
            carte.pack_start(ligne, False, False, 0)
            code = Gtk.TextView(monospace=True)
            code.get_style_context().add_class("nb-code")
            code.get_buffer().set_text(src)
            py_colorer(code.get_buffer())
            code.get_buffer().connect("changed", py_colorer)
            # a long line scrolls inside its cell; the page itself never
            # scrolls sideways, so the text of the Markdown cells wraps
            sw_code = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                         vscrollbar_policy=Gtk.PolicyType.NEVER)
            sw_code.set_margin_start(8)
            sw_code.set_margin_end(8)
            sw_code.set_margin_bottom(8)
            sw_code.add(code)
            carte.pack_start(sw_code, False, False, 0)
            sortie = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.CHAR, cursor_visible=False)
            sortie.get_style_context().add_class("nb-sortie")
            sortie.set_margin_start(8)
            sortie.set_margin_end(8)
            sortie.set_margin_bottom(8)
            sortie.set_no_show_all(True)
            carte.pack_start(sortie, False, False, 0)
            k = len(self.nb_cellules)
            self.nb_cellules.append({"code": code, "sortie": sortie, "statut": statut, "index": n,
                                     "carte": carte, "num": num})
            bt.connect("clicked", lambda _b, k=k: self.nb_executer([k]))
            self.nb_boite.pack_start(carte, False, False, 0)
        self.nb_boite.show_all()
        self.nb_etat.set_text("%d cellules de code" % len(self.nb_cellules))

    def _nb_noyau(self):
        """The kernel of the notebook (started on demand, BLOCKING the first time: password). As root
        through the window's helper, so that the cells that use sudo / $SUDO or start the bench work."""
        if self.nb_noyau is not None:
            return self.nb_noyau
        gen = self.nb_gen = getattr(self, "nb_gen", 0) + 1
        tampon = [""]

        def ligne(t):
            if gen != self.nb_gen:
                return
            for l in (tampon[0] + t).splitlines(True):
                if not l.endswith("\n"):
                    tampon[0] = l
                    return
                im = re.match(r"\x00IMG (\S+)", l)
                m = re.match(r"\x00FIN (\d+) (-?\d+)", l)
                if im:
                    GLib.idle_add(self._nb_image, im.group(1))
                elif m:
                    GLib.idle_add(self._nb_fin, int(m.group(1)), int(m.group(2)))
                else:
                    GLib.idle_add(self._nb_sortie, l)
            tampon[0] = ""

        def fin(_rc):
            if gen == self.nb_gen:
                self.nb_noyau = None
                GLib.idle_add(self._nb_mort)
        self.nb_noyau = executer(self.racine, ["/usr/bin/python3", "-u", "-c", NOYAU], {"PYTHONUNBUFFERED": "1"},
                                 REPO, ligne, fin, root=True, stdin=True)
        return self.nb_noyau

    def nb_executer(self, liste):
        self.nb_file.extend(liste)
        for k in liste:
            self.nb_cellules[k]["statut"].set_markup('<span foreground="#888">en attente</span>')
        if self.nb_courante is None:
            self._nb_suivante()

    def nb_tout(self):
        self.nb_executer(list(range(len(self.nb_cellules))))

    def _nb_suivante(self):
        if not self.nb_file:
            self.nb_courante = None
            self.nb_etat.set_text("au repos")
            return
        k = self.nb_file.pop(0)
        c = self.nb_cellules[k]
        self.nb_courante = k
        buf = c["code"].get_buffer()
        src = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        c["sortie"].get_buffer().set_text("")
        c["sortie"].show()
        c["statut"].set_markup('<span foreground="%s">● en cours</span>' % style.JAUNE)
        c["num"].set_text("[*]")
        self._nb_classe(k, "nb-encours")
        self.nb_etat.set_text("cellule %d / %d" % (k + 1, len(self.nb_cellules)))
        def envoyer():
            try:
                n = self._nb_noyau()
                if n is None:
                    raise OSError("noyau non demarre")
                n.ecrire(json.dumps({"id": k, "code": src}) + "\n")
            except (OSError, ValueError) as e:
                GLib.idle_add(self._nb_sortie, "noyau : %s\n" % e)
                GLib.idle_add(self._nb_fin, k, 1)
        threading.Thread(target=envoyer, daemon=True).start()

    def _nb_sortie(self, txt):
        if self.nb_courante is None:
            return False
        v = self.nb_cellules[self.nb_courante]["sortie"]
        buf = v.get_buffer()
        buf.insert(buf.get_end_iter(), re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", txt))
        if buf.get_line_count() > 3000:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_line(buf.get_line_count() - 3000))
        return False

    def _nb_image(self, chemin):
        if self.nb_courante is None:
            return False
        try:
            from gi.repository import GdkPixbuf
            pb = GdkPixbuf.Pixbuf.new_from_file(chemin)
        except GLib.Error as e:
            return self._nb_sortie("image %s : %s\n" % (chemin, e))
        try:
            os.unlink(chemin)
        except OSError:
            pass
        buf = self.nb_cellules[self.nb_courante]["sortie"].get_buffer()
        buf.insert_pixbuf(buf.get_end_iter(), pb)
        buf.insert(buf.get_end_iter(), "\n")
        return False

    def _nb_fin(self, k, rc):
        if k < len(self.nb_cellules):
            self.nb_cellules[k]["statut"].set_markup('<span foreground="%s">● %s</span>' % (
                (style.VERT, "ok") if rc == 0 else (style.ROUGE, "code %d" % rc)))
            self.nb_compteur += 1
            self.nb_cellules[k]["num"].set_text("[%d]" % self.nb_compteur)
            self._nb_classe(k, "nb-ok" if rc == 0 else "nb-ko")
        if rc != 0:
            for j in self.nb_file:
                self.nb_cellules[j]["statut"].set_text("")
            self.nb_file = []           # stop at the first failing cell, as "Run all" does
        self.nb_courante = None
        self._nb_suivante()
        return False

    def _nb_mort(self):
        if self.nb_courante is not None:
            self._nb_sortie("[noyau arrete]\n")
            self._nb_fin(self.nb_courante, 1)
        return False

    def nb_interrompre(self):
        if self.nb_noyau is not None:
            self.nb_noyau.signal(signal.SIGINT)

    def nb_redemarrer(self, silence=False):
        n, self.nb_noyau = self.nb_noyau, None
        self.nb_gen = getattr(self, "nb_gen", 0) + 1        # what the old kernel still says is ignored
        self.nb_file = []
        if n is not None:
            n.signal(signal.SIGTERM)
        self.nb_courante = None
        if not silence:
            self.nb_etat.set_text("noyau redemarre")
            for c in self.nb_cellules:
                c["statut"].set_text("")

    def nb_enregistrer(self):
        """Writes the edited code back into the .ipynb (outputs left out)."""
        cells = self.nb_json.get("cells", [])
        for c in self.nb_cellules:
            buf = c["code"].get_buffer()
            src = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
            cells[c["index"]]["source"] = src.splitlines(True)
        try:
            with open(self.nb_chemin, "w") as f:
                json.dump(self.nb_json, f, ensure_ascii=False, indent=1)
                f.write("\n")
            self.nb_etat.set_text("enregistre : %s" % os.path.basename(self.nb_chemin))
        except OSError as e:
            self.nb_etat.set_text("non enregistre : %s" % e)
