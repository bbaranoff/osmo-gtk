# osmo_gtk_page_wiki.py - the page Wiki.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import subprocess

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk  # noqa: E402

from osmo_gtk_banc import REPO  # noqa: E402
from osmo_gtk_catalogues import PAGES_WIKI  # noqa: E402
from osmo_gtk_markdown import md_buffer, md_tags  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageWiki:
    """The page Wiki (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ WIKI ═══════════════════════════════════════════════════════════════
    def _onglet_wiki(self):
        p = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        p.set_border_width(6)
        g = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.wiki_cherche = Gtk.SearchEntry(placeholder_text="chercher dans la page")
        self.wiki_cherche.connect("activate", lambda *_: self.wiki_suivant())
        self.wiki_cherche.connect("search-changed", lambda *_: self.wiki_suivant(depuis_debut=True))
        g.pack_start(self.wiki_cherche, False, False, 0)
        self.wiki_store = Gtk.ListStore(str, str)
        for titre, chemin in PAGES_WIKI:
            self.wiki_store.append([titre, chemin])
        vue = Gtk.TreeView(model=self.wiki_store, headers_visible=False)
        vue.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(), text=0))
        vue.get_selection().connect("changed", self._wiki_ouvrir)
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(260, -1)
        sw.add(vue)
        g.pack_start(sw, True, True, 0)
        p.pack1(g, False, False)
        self.wiki_vue = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD, left_margin=16, right_margin=16,
                                     top_margin=10, cursor_visible=False)
        md_tags(self.wiki_vue.get_buffer())
        css = Gtk.CssProvider()
        css.load_from_data(style.tm(b""".md-table { border: 1px solid #343a46; margin: 6px 0 10px 0; }
.md-tete { background-color: #2b303b; border: 1px solid #343a46; }
.md-pair { background-color: #20242c; border: 1px solid #343a46; }
.md-impair { background-color: #1a1d23; border: 1px solid #343a46; }
.md-tete label, .md-pair label, .md-impair label { color: #d7dce5; }"""))
        from gi.repository import Gdk
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.wiki_vue.connect("button-release-event", self._wiki_clic)
        self.wiki_vue.connect("motion-notify-event", self._wiki_survol)
        self._wiki_vue_liste = vue
        self._wiki_fichier = None
        sw2 = Gtk.ScrolledWindow()
        sw2.add(self.wiki_vue)
        p.pack2(sw2, True, False)
        if PAGES_WIKI:
            vue.get_selection().select_path(Gtk.TreePath.new_first())
        return p

    def _wiki_ouvrir(self, sel):
        m, it = sel.get_selected()
        if not it:
            return
        self._wiki_charger(m[it][1])

    def _wiki_charger(self, chemin):
        try:
            with open(chemin, errors="replace") as f:
                texte = f.read()
        except OSError as e:
            texte = "%s\n" % e
        self._wiki_fichier = chemin
        # the tables of the previous page are widgets of the view
        for w in self.wiki_vue.get_children():
            self.wiki_vue.remove(w)
        md_buffer(self.wiki_vue.get_buffer(), texte, vue=self.wiki_vue, base=os.path.dirname(chemin),
                  ouvrir=self._wiki_lien)
        self.wiki_vue.scroll_to_iter(self.wiki_vue.get_buffer().get_start_iter(), 0, False, 0, 0)

    def _wiki_lien_sous(self, ev):
        x, y = self.wiki_vue.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(ev.x), int(ev.y))
        ok, it = self.wiki_vue.get_iter_at_location(x, y)
        if not ok:
            return None
        liens = getattr(self.wiki_vue.get_buffer(), "md_liens", {})
        for t in it.get_tags():
            if t in liens:
                return liens[t]
        return None

    def _wiki_survol(self, _w, ev):
        from gi.repository import Gdk
        win = self.wiki_vue.get_window(Gtk.TextWindowType.TEXT)
        if win:
            win.set_cursor(Gdk.Cursor.new_from_name(win.get_display(),
                                                    "pointer" if self._wiki_lien_sous(ev) else "text"))
        return False

    def _wiki_clic(self, _w, ev):
        if ev.button != 1 or self.wiki_vue.get_buffer().get_has_selection():
            return False
        cible = self._wiki_lien_sous(ev)
        if cible:
            self._wiki_lien(cible)
        return False

    def _wiki_lien(self, cible):
        """A link of the page: another Markdown page opens here, a heading
        (#...) is searched in the page, anything else goes to the desktop."""
        if cible.startswith("#"):
            mot = cible[1:].replace("-", " ")
            buf = self.wiki_vue.get_buffer()
            r = buf.get_start_iter().forward_search(mot, Gtk.TextSearchFlags.CASE_INSENSITIVE, None)
            if r:
                self.wiki_vue.scroll_to_iter(r[0], 0.0, True, 0, 0.05)
            return
        if re.match(r"^[a-z][a-z0-9+.-]*:", cible):
            subprocess.Popen(["xdg-open", cible], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        f = os.path.normpath(os.path.join(os.path.dirname(self._wiki_fichier or REPO), cible.split("#")[0]))
        if f.endswith(".md") and os.path.isfile(f):
            for k, rang in enumerate(self.wiki_store):
                if os.path.realpath(rang[1]) == os.path.realpath(f):
                    self._wiki_vue_liste.get_selection().select_path(Gtk.TreePath.new_from_indices([k]))
                    return
            self._wiki_charger(f)
        elif os.path.exists(f):
            subprocess.Popen(["xdg-open", f], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wiki_suivant(self, depuis_debut=False):
        buf = self.wiki_vue.get_buffer()
        buf.remove_tag_by_name("trouve", buf.get_start_iter(), buf.get_end_iter())
        q = self.wiki_cherche.get_text()
        if not q:
            return
        depart = buf.get_start_iter() if depuis_debut or not getattr(self, "_wiki_pos", None) else \
            buf.get_iter_at_offset(self._wiki_pos)
        r = depart.forward_search(q, Gtk.TextSearchFlags.CASE_INSENSITIVE, None) or \
            buf.get_start_iter().forward_search(q, Gtk.TextSearchFlags.CASE_INSENSITIVE, None)
        if r:
            a, z = r
            buf.apply_tag_by_name("trouve", a, z)
            self._wiki_pos = z.get_offset()
            self.wiki_vue.scroll_to_iter(a, 0.1, True, 0, 0.3)
