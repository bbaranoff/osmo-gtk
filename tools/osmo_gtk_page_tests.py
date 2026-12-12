# osmo_gtk_page_tests.py - the page Tests.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_catalogues import CONDITIONS, TESTS  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageTests:
    """The page Tests (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ TESTS ══════════════════════════════════════════════════════════════
    def _onglet_tests(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.set_border_width(6)
        haut = Gtk.Box(spacing=6)
        b.pack_start(haut, False, False, 0)
        for lab, tip, f in (
                ("Lancer", "le test choisi, ou tout son groupe", lambda: self.tests_suite(self._tests_choisis())),
                ("Tests seuls", "ceux qui ne demandent ni banc, ni installation", lambda: self.tests_suite(
                    [i for i, t in enumerate(TESTS) if t[5] == ""])),
                ("Tests sur le banc lance", "ceux qui lisent la pile en cours", lambda: self.tests_suite(
                    [i for i, t in enumerate(TESTS) if t[5] == "banc"])),
                ("Arreter la suite", "le test en cours finit, les suivants ne partent pas", lambda: setattr(self, "test_file", []))):
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            haut.pack_start(bt, False, False, 0)
        self.test_bilan = Gtk.Label(xalign=0)
        haut.pack_end(self.test_bilan, False, False, 0)
        p = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        b.pack_start(p, True, True, 0)
        # state, name, condition, command, index (-1: a group)
        self.test_store = Gtk.TreeStore(str, str, str, str, int)
        self.test_iters = {}
        groupes = {}
        for i, (g, nom, argv, cwd, _root, cond) in enumerate(TESTS):
            if g not in groupes:
                groupes[g] = self.test_store.append(None, ["", "<b>%s</b>" % GLib.markup_escape_text(g), "", "", -1])
            self.test_iters[i] = self.test_store.append(groupes[g], ["", GLib.markup_escape_text(nom),
                                                                     CONDITIONS[cond], " ".join(argv), i])
        vue = Gtk.TreeView(model=self.test_store)
        vue.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(), markup=0))
        vue.append_column(Gtk.TreeViewColumn("test", Gtk.CellRendererText(), markup=1))
        vue.append_column(Gtk.TreeViewColumn("condition", Gtk.CellRendererText(foreground="#888"), text=2))
        vue.get_selection().connect("changed", lambda s: self._test_decrire())
        vue.connect("row-activated", lambda *_: self.tests_suite(self._tests_choisis()))
        vue.set_tooltip_column(3)
        vue.expand_all()
        self.test_vue = vue
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(560, -1)
        sw.add(vue)
        p.pack1(sw, False, False)
        self.test_log, sw2 = self._texte(sombre=True)
        p.pack2(sw2, True, False)
        self.test_sorties = {}
        self.test_file = []
        self.test_rc = {}
        return b

    def _test_choisi(self):
        m, it = self.test_vue.get_selection().get_selected()
        return m[it][4] if it and m[it][4] >= 0 else None

    def _tests_choisis(self):
        m, it = self.test_vue.get_selection().get_selected()
        if not it:
            return []
        if m[it][4] >= 0:
            return [m[it][4]]
        c = m.iter_children(it)
        out = []
        while c:
            out.append(m[c][4])
            c = m.iter_next(c)
        return out

    def _test_decrire(self):
        i = self._test_choisi()
        if i is None:
            return
        if i in self.test_sorties:
            self._remplir_couleur(self.test_log, self.test_sorties[i])
            return
        _g, nom, argv, cwd, root, cond = TESTS[i]
        fichier = next((os.path.join(cwd, a) for a in argv if a.endswith((".sh", ".py")) and
                        os.path.exists(os.path.join(cwd, a))), None)
        entete = []
        if fichier:
            with open(fichier, errors="replace") as f:
                for l in f.readlines()[1:70]:
                    if not l.startswith("#"):
                        break
                    entete.append(l[1:].rstrip())
        self._remplir(self.test_log, "%s\n$ (cd %s && %s)%s\ncondition : %s\n\n%s\n" % (
            nom, cwd, " ".join(argv), "   [root]" if root else "", CONDITIONS[cond],
            "\n".join(entete) or "(pas d'en-tete)"), bas=False)

    def _test_etat(self, i, markup):
        self.test_store[self.test_iters[i]][0] = markup

    def test_lancer(self, i, apres=None):
        if i is None:
            return
        _g, nom, argv, cwd, root, _cond = TESTS[i]
        self._test_etat(i, style.tm('<span foreground="#F1FA8C">●</span>'))
        self.test_sorties[i] = "$ (cd %s && %s)%s\n" % (cwd, " ".join(argv), "   [root]" if root else "")
        self.test_vue.get_selection().select_iter(self.test_iters[i])
        self._remplir_couleur(self.test_log, self.test_sorties[i])

        def ecrire(txt, i=i):
            self.test_sorties[i] += txt
            if len(self.test_sorties[i]) > 2000000:
                self.test_sorties[i] = self.test_sorties[i][-1500000:]
            if self._test_choisi() == i:
                self._ajouter_couleur(self.test_log, txt)
            return False

        def fini(rc, i=i):
            self.test_rc[i] = rc
            self._test_etat(i, '<span foreground="%s">●</span> %s' % (style.tm("#50FA7B") if rc == 0 else style.tm("#FF5555"), rc))
            ok = sum(1 for v in self.test_rc.values() if v == 0)
            self.test_bilan.set_text("%d reussis, %d en echec" % (ok, len(self.test_rc) - ok))
            if apres:
                apres(rc)
        self.lancer([], argv=list(argv), cwd=cwd, ecrire=ecrire, apres=fini, root=root)

    def tests_suite(self, liste):
        """Runs the tests one after the other (each waits for the previous one)."""
        self.test_file = list(liste)
        for i in self.test_file:
            self._test_etat(i, '<span foreground="#888">en attente</span>')
        self._test_suivant()

    def _test_suivant(self):
        if self.test_file:
            self.test_lancer(self.test_file.pop(0), apres=lambda rc: self._test_suivant())
