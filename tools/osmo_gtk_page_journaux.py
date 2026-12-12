# osmo_gtk_page_journaux.py - the page Journaux: every log of the bench.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_journaux import colorer, lire_journal, queue, sources_journaux  # noqa: E402
from osmo_gtk_procs import journal_etape, pid_de, pid_proc, port_mobile  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageJournaux:
    """The page Journaux: every log of the bench (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ JOURNAUX: chain (dsp, qemu, osmocon, mobile, pont...), mailbox, Osmocom ══
    def _onglet_journaux(self):
        p = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        p.set_border_width(6)
        self.jx_sources = sources_journaux()
        self.jx_store = Gtk.TreeStore(str, str, int)       # state, name, index (-1: group)
        groupes, self.jx_iters = {}, {}
        for i, (g, nom, _k, _c, _h) in enumerate(self.jx_sources):
            if g not in groupes:
                groupes[g] = self.jx_store.append(None, ["", "<b>%s</b>" % GLib.markup_escape_text(g), -1])
            self.jx_iters[i] = self.jx_store.append(groupes[g], ["", GLib.markup_escape_text(nom), i])
        vue = Gtk.TreeView(model=self.jx_store, headers_visible=False)
        vue.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(), markup=0))
        vue.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(), markup=1))
        vue.expand_all()
        vue.get_selection().connect("changed", lambda *_: self.jx_lire(force=True))
        self.jx_vue = vue
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(300, -1)
        sw.add(vue)
        p.pack1(sw, False, False)
        d = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        haut = Gtk.Box(spacing=6)
        d.pack_start(haut, False, False, 0)
        self.jx_suivre = Gtk.CheckButton(label="suivre")
        self.jx_suivre.set_active(True)
        self.jx_filtre = Gtk.SearchEntry(placeholder_text="filtre (texte ou regex)")
        self.jx_filtre.connect("search-changed", lambda *_: self.jx_lire(force=True))
        self.jx_n = Gtk.SpinButton.new_with_range(100, 20000, 100)
        self.jx_n.set_value(1000)
        self.jx_n.connect("value-changed", lambda *_: self.jx_lire(force=True))
        haut.pack_start(self.jx_suivre, False, False, 0)
        haut.pack_start(Gtk.Label(label="lignes"), False, False, 0)
        haut.pack_start(self.jx_n, False, False, 0)
        haut.pack_start(self.jx_filtre, True, True, 0)
        self.jx_ou = Gtk.Label(xalign=0, selectable=True)
        d.pack_start(self.jx_ou, False, False, 0)
        self.jx_texte, sw2 = self._texte(sombre=True)
        d.pack_start(sw2, True, True, 0)
        p.pack2(d, True, False)
        vue.get_selection().select_iter(self.jx_iters[0])
        GLib.timeout_add(1500, self._jx_tic)
        return p

    def _jx_tic(self):
        # only while the tab is shown: states of every source (file sizes, the /proc scan), then the
        # selected one re-read in a thread when followed
        if self.onglets.get_nth_page(self.onglets.get_current_page()) is not self.jx_page:
            return True
        for i, (_g, _n, k, c, _h) in enumerate(self.jx_sources):
            if k == "file":
                ok = os.path.exists(c) and os.path.getsize(c) > 0
                self.jx_store[self.jx_iters[i]][0] = '<span foreground="%s">●</span>' % (style.tm("#50FA7B") if ok else "#555")
            elif k == "osmo":
                self.jx_store[self.jx_iters[i]][0] = '<span foreground="%s">●</span>' % (
                    style.tm("#50FA7B") if pid_proc(c) else style.tm("#FF5555"))
        if self.jx_suivre.get_active() and not getattr(self, "_jx_occupe", False):
            self.jx_lire()
        return True

    def jx_lire(self, force=False):
        if not force and getattr(self, "_jx_occupe", False):
            return
        m, it = self.jx_vue.get_selection().get_selected()
        if not it or m[it][2] < 0:
            return
        source = m[it][2]
        _g, _nom, kind, cible, hint = self.jx_sources[source]
        n = int(self.jx_n.get_value())
        q = self.jx_filtre.get_text().strip()
        numero = self._jx_numero = getattr(self, "_jx_numero", 0) + 1

        def faire():
            if kind == "fenetre":
                txt, ou = "\n".join(self.journal_txt.splitlines()[-n:]) + "\n", "commandes lancees par cette fenetre"
            else:
                txt, ou = lire_journal(kind, cible, n)
            if txt is None:
                txt = "(%s absent%s)\n" % (cible, " : " + hint if hint else "")
            if q:
                nu = lambda l: re.sub(r"\x1b\[[0-9;]*m", "", l)
                try:
                    r = re.compile(q, re.I)
                    txt = "\n".join(l for l in txt.splitlines() if r.search(nu(l))) + "\n"
                except re.error:
                    txt = "\n".join(l for l in txt.splitlines() if q.lower() in nu(l).lower()) + "\n"
            GLib.idle_add(self._jx_montrer, numero, (source, n, q), txt, ou, colorer(txt))
        self._jx_occupe = True
        threading.Thread(target=faire, daemon=True).start()

    def _jx_montrer(self, numero, source, txt, ou, segs):
        if numero != self._jx_numero:
            return False
        self._jx_occupe = False
        self.jx_ou.set_text(ou)
        self._actualiser_journal(self.jx_texte, source, txt, segs)
        return False

    def tic_journaux(self):
        """Core and L23 tabs, only the one shown; files and journal read in a thread."""
        page = self.onglets.get_current_page()
        if page not in (1, 2) or getattr(self, "_jn_occupe", False):
            return True
        if page == 1:
            for row in self.core_store:
                row[0] = '<span foreground="%s">●</span>' % (style.tm("#50FA7B") if pid_proc(row[2]) else style.tm("#FF5555"))
            _nom, proc, _port = self._core_choisi()
            if not proc:
                return True

            def lire():
                txt, ou = lire_journal("osmo", proc, 300)
                GLib.idle_add(self._jn_core, proc, txt, ou, colorer(txt or ""))
        else:
            self.l23_lister(doux=True)          # the list follows what exists
            n = self._l23_n()
            if n == 1:
                p = pid_de("mobile")
                self.l23_etat.set_markup('<span foreground="%s">●</span> mobile%s  VTY %d' % (
                    style.tm("#50FA7B") if p else style.tm("#FF5555"), " (pid %d)" % p if p else "", port_mobile()))
            else:
                prog = self._l23_prog(n)[0]
                port = self._l23_port()
                self.l23_etat.set_markup('<span foreground="%s">●</span> MS %d : %s%s' % (
                    style.tm("#FF5555") if prog == "aucune" else style.tm("#50FA7B"), n,
                    "pas de couche 2/3" if prog == "aucune" else GLib.markup_escape_text(prog),
                    "  VTY %d" % port if port else ""))

            def lire(n=n):
                f = journal_etape("mobile") if n == 1 else os.path.join("/tmp/c54x-pont%d" % n, "mobile.log")
                t = queue(f, ansi=True) or "(pas de %s)\n" % f
                GLib.idle_add(self._jn_l23, t, colorer(t), n)
        self._jn_occupe = True
        threading.Thread(target=lire, daemon=True).start()
        return True
