# osmo_gtk_page_kconfig.py - the page Kconfig: the start and build menus.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from osmo_gtk_banc import RUN_SH, START_SH, cwd_sur  # noqa: E402
from osmo_gtk_catalogues import KCONFIGS, KC_REPO, KC_VERROU, OSMO_DB, kc_arbre, kc_generateurs  # noqa: E402
from osmo_gtk_markdown import md_buffer  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageKconfig:
    """The page Kconfig: the start and build menus (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ KCONFIG: the kernel-style menu, in GTK ═════════════════════════════
    # The same Kconfig files as "start.sh --configure" (mconf, TUI) and
    # "make menuconfig", read with tools/kconfig/kconfiglib.py: the tree of
    # menus, a box per bool/tristate, a radio per choice entry, an editable
    # value per string/int/hex; the help of the selected line below. Each
    # change is re-evaluated at once (dependencies, visibility).
    def _onglet_kconfig(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.set_border_width(6)
        haut = Gtk.Box(spacing=6)
        b.pack_start(haut, False, False, 0)
        self.kc_combo = Gtk.ComboBoxText()
        for titre, *_ in KCONFIGS:
            self.kc_combo.append_text(titre)
        self.kc_combo.set_active(0)
        self.kc_combo.connect("changed", lambda *_: self.kc_charger())
        haut.pack_start(self.kc_combo, False, False, 0)
        for lab, tip, f in (("Recharger", "relit le Kconfig et la configuration enregistree", self.kc_charger),
                            ("Enregistrer", "ecrit la configuration (.config / start.config)", self.kc_enregistrer),
                            ("Enregistrer et demarrer", "start.sh --config=<fichier> --no-attach (root)", self.kc_demarrer)):
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            haut.pack_start(bt, False, False, 0)
        self.kc_cherche = Gtk.SearchEntry(placeholder_text="chercher (symbole ou texte)")
        self.kc_cherche.connect("search-changed", lambda *_: self.kc_remplir())
        haut.pack_end(self.kc_cherche, False, False, 0)
        self.kc_fichier = Gtk.Label(xalign=0, selectable=True)
        b.pack_start(self.kc_fichier, False, False, 0)
        p = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        b.pack_start(p, True, True, 0)
        # prompt, value, active, toggle visible, radio, editable, index, symbol, row background
        self.kc_store = Gtk.TreeStore(str, str, bool, bool, bool, bool, int, str, str)
        vue = Gtk.TreeView(model=self.kc_store)
        vue.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
        rt = Gtk.CellRendererToggle()
        rt.connect("toggled", self._kc_bascule)
        c = Gtk.TreeViewColumn("", rt, active=2, visible=3, radio=4, cell_background=8)
        vue.append_column(c)
        ro = Gtk.CellRendererText(ypad=4, ellipsize=Pango.EllipsizeMode.END)
        co = Gtk.TreeViewColumn("option", ro, markup=0, cell_background=8)
        co.set_expand(True)
        co.set_resizable(True)
        vue.append_column(co)
        re_ = Gtk.CellRendererText(family="Ubuntu Mono", foreground=style.tm("#6cb0ff"))
        re_.connect("edited", self._kc_edite)
        cv = Gtk.TreeViewColumn("valeur", re_, text=1, editable=5, cell_background=8)
        cv.set_resizable(True)
        cv.set_min_width(180)
        vue.append_column(cv)
        vue.append_column(Gtk.TreeViewColumn("symbole", Gtk.CellRendererText(foreground=style.tm("#8c959f"), scale=0.85,
                                                                              family="Ubuntu Mono"),
                                             text=7, cell_background=8))
        vue.get_selection().connect("changed", self._kc_aide)
        self.kc_vue = vue
        sw = Gtk.ScrolledWindow()
        sw.add(vue)
        p.pack1(sw, True, False)
        self.kc_help, sw2 = self._texte(170)
        self.kc_help.set_wrap_mode(Gtk.WrapMode.WORD)
        self.kc_help.set_monospace(False)          # the help is INTERPRETED (md_buffer), like the Wiki
        self.kc_help.set_left_margin(14)
        self.kc_help.set_right_margin(14)
        p.pack2(sw2, False, False)
        self.kc = None
        self.kc_cfg = None
        return b

    def _kc_lib(self):
        d = os.path.join(KC_REPO, "tools", "kconfig")
        if d not in sys.path:
            sys.path.insert(0, d)
        import kconfiglib
        return kconfiglib

    def kc_charger(self):
        """gen-start.sh (several seconds) and the kconfiglib parse in a thread; the tree in the GTK loop."""
        titre, kfile, cfg, gen = KCONFIGS[self.kc_combo.get_active()]
        self.kc_fichier.set_text("chargement de %s ..." % kfile)
        self.kc_store.clear()
        self.kc_gen = getattr(self, "kc_gen", 0) + 1
        g = self.kc_gen

        def faire():
            c = cfg() if callable(cfg) else cfg
            msg = ""
            try:
                arbre = kc_arbre()
            except OSError as e:
                arbre, msg = KC_REPO, "arbre Kconfig : %s\n" % e
            for cmd in kc_generateurs(gen, arbre):
                try:
                    r = subprocess.run(cmd, cwd=cwd_sur(arbre), capture_output=True, text=True, timeout=180)
                    if r.returncode:
                        msg += "%s : code %d\n%s" % (" ".join(cmd), r.returncode, r.stdout[-2000:] + r.stderr[-2000:])
                except (OSError, subprocess.TimeoutExpired) as e:
                    msg += "%s : %s" % (" ".join(cmd), e)
            kc = None
            try:
                kl = self._kc_lib()
                with KC_VERROU:
                    ancien = {k: os.environ.get(k) for k in ("srctree", "KCONFIG_CONFIG")}
                    os.environ.update(srctree=arbre, KCONFIG_CONFIG=c)
                    try:
                        kc = kl.Kconfig(kfile, warn=False)
                        if os.path.exists(c):
                            kc.load_config(c)
                    finally:
                        for k, v in ancien.items():
                            if v is None:
                                os.environ.pop(k, None)
                            else:
                                os.environ[k] = v
            except Exception as e:              # kconfiglib raises its own errors
                msg += "\nlecture de %s impossible : %s" % (kfile, e)
            GLib.idle_add(self._kc_charge, g, kc, c, kfile, msg)
        threading.Thread(target=faire, daemon=True).start()
        return False

    def _kc_charge(self, g, kc, cfg, kfile, msg):
        if g != self.kc_gen:
            return False                        # another Kconfig was chosen meanwhile
        self.kc, self.kc_cfg = kc, cfg
        self.kc_fichier.set_text("%s  ->  %s%s" % (os.path.join(KC_REPO, kfile), cfg,
                                                   "" if os.path.exists(cfg) else "  (pas encore ecrit)"))
        self.kc_remplir()
        if msg:
            self._remplir(self.kc_help, msg.strip() + "\n", bas=False)
        return False

    def kc_remplir(self):
        self.kc_store.clear()
        self.kc_noeuds = []
        if not self.kc:
            return
        kl = self._kc_lib()
        q = self.kc_cherche.get_text().strip().lower()

        def correspond(node):
            if not q:
                return True
            nom = getattr(node.item, "name", "") or ""
            return q in node.prompt[0].lower() or q in nom.lower()

        def ajout(parent, node):
            while node:
                visible = node.prompt and kl.expr_value(node.prompt[1])
                if visible:
                    if q:
                        if correspond(node):
                            self._kc_ligne(None, node, kl)
                        if node.list:
                            ajout(None, node.list)
                    else:
                        it = self._kc_ligne(parent, node, kl)
                        if node.list:
                            ajout(it, node.list)
                elif node.list and not node.prompt:
                    ajout(parent, node.list)
                node = node.next
        ajout(None, self.kc.top_node.list)
        self.kc_vue.expand_all()

    @staticmethod
    def _kc_prompt(texte):
        """A prompt as markup. The generated ones read « NAME : defaut : VALUE  (file:line) »:
        the name in bold, the default as code, where it comes from small and grey."""
        m = re.match(r"^(\S+) : defaut : (.*?)\s+\(([^()\s]+:\S*)\)$", texte)
        e = GLib.markup_escape_text
        if not m:
            return e(texte)
        return (style.tm('<b>%s</b>   <span foreground="#8b94a5">defaut</span> '
                '<tt><span background="#2b303b" foreground="#e6e9ef"> %s </span></tt>   '
                '<span size="small" foreground="#8c959f">%s</span>') % (e(m.group(1)), e(m.group(2)), e(m.group(3))))

    def _kc_ligne(self, parent, node, kl):
        it = node.item
        idx = len(self.kc_noeuds)
        self.kc_noeuds.append(node)
        p = self._kc_prompt(node.prompt[0])
        if it == kl.MENU:
            row = ['<span size="large"><b>%s</b></span>' % p, "", False, False, False, False, idx, "", style.tm("#2b303b")]
        elif it == kl.COMMENT:
            row = [style.tm('<span foreground="#8b94a5" size="small"><b>%s</b></span>') % GLib.markup_escape_text(
                node.prompt[0].upper()), "", False, False, False, False, idx, "", style.tm("#20242c")]
        elif isinstance(it, kl.Choice):
            sel = it.selection
            # the value of a choice: the TEXT of the option taken, not its symbol
            val = (sel.nodes[0].prompt[0] if sel and sel.nodes and sel.nodes[0].prompt else sel.name) if sel else ""
            row = [p if p.startswith("<b>") else "<b>%s</b>" % p, val, False, False, False, False, idx, it.name or "", None]
        else:
            t = it.orig_type
            if t in (kl.BOOL, kl.TRISTATE):
                radio = it.choice is not None
                val = kl.TRI_TO_STR[it.tri_value] if t == kl.TRISTATE else ""
                row = [p, val, it.tri_value > 0, True, radio, False, idx, it.name, None]
            else:
                row = [p, it.str_value, False, False, False, True, idx, it.name, None]
        return self.kc_store.append(parent, row)

    def _kc_noeud(self, chemin):
        return self.kc_noeuds[self.kc_store[chemin][6]]

    def _kc_bascule(self, _r, chemin):
        kl = self._kc_lib()
        sym = self._kc_noeud(chemin).item
        if not isinstance(sym, kl.Symbol):
            return
        if sym.choice is not None:
            sym.set_value(2)
        elif sym.assignable:
            a = list(sym.assignable)
            v = a[(a.index(sym.tri_value) + 1) % len(a)] if sym.tri_value in a else a[-1]
            if sym.orig_type == kl.BOOL:
                v = 0 if sym.tri_value else 2
            sym.set_value(v)
        else:
            self._remplir(self.kc_help, "%s n'est pas modifiable ici (dependances : %s)\n" % (
                sym.name, kl.expr_str(sym.direct_dep)), bas=False)
            return
        self.kc_remplir()

    def _kc_edite(self, _r, chemin, texte):
        sym = self._kc_noeud(chemin).item
        if not sym.set_value(texte):
            self._remplir(self.kc_help, "valeur refusee pour %s : %r\n" % (sym.name, texte), bas=False)
        self.kc_remplir()

    def _kc_aide(self, sel):
        """The help of the option selected, as a small Markdown page (md_buffer): its
        facts in a table, then the help text of the Kconfig."""
        m, it = sel.get_selected()
        if not it or not self.kc:
            return
        kl = self._kc_lib()
        node = self.kc_noeuds[m[it][6]]
        item = node.item

        def c(x):
            return "`%s`" % str(x).replace("`", "'").replace("|", "\\|")

        l = ["### %s" % (node.prompt[0] if node.prompt else ""), "", "| | |", "|---|---|"]
        if isinstance(item, (kl.Symbol, kl.Choice)):
            l.append("| symbole | %s |" % c("CONFIG_%s" % (item.name or "(choix)")))
            l.append("| type | %s |" % kl.TYPE_TO_STR[item.orig_type])
            l.append("| valeur | %s |" % c(item.str_value if item.str_value != "" else "(vide)"))
            l.append("| depend de | %s |" % c(kl.expr_str(node.dep)))
            if isinstance(item, kl.Symbol) and item.rev_dep is not self.kc.n:
                l.append("| selectionne par | %s |" % c(kl.expr_str(item.rev_dep)))
        l.append("| defini dans | %s |" % c("%s:%d" % (node.filename, node.linenr)))
        l += ["", getattr(node, "help", None) or "*(pas d'aide)*"]
        for w in self.kc_help.get_children():
            self.kc_help.remove(w)
        md_buffer(self.kc_help.get_buffer(), "\n".join(l) + "\n", vue=self.kc_help, base=KC_REPO)

    def kc_enregistrer(self, ensuite=None):
        if not self.kc:
            return
        cfg = self.kc_cfg
        try:
            os.makedirs(os.path.dirname(cfg), exist_ok=True)
            msg = self.kc.write_config(cfg)
            self._remplir(self.kc_help, "%s\n" % msg, bas=False)
            if ensuite:
                ensuite()
        except OSError:
            tmp = os.path.join(GLib.get_tmp_dir(), "constellation-%d.config" % os.getpid())
            self.kc.write_config(tmp)
            self.lancer([], brut=["install", "-Dm644", tmp, cfg], ecrire=self._kc_ecrire,
                        apres=lambda rc: ensuite() if ensuite and rc == 0 else None)
        self.kc_fichier.set_text("%s  ->  %s" % (KCONFIGS[self.kc_combo.get_active()][1], cfg))

    def _kc_ecrire(self, txt):
        buf = self.kc_help.get_buffer()
        buf.insert(buf.get_end_iter(), txt)
        return False

    def kc_demarrer(self):
        cfg = self.kc_cfg
        if KCONFIGS[self.kc_combo.get_active()][1] != "kconfig/start/Kconfig":
            self._remplir(self.kc_help, "« Enregistrer et demarrer » sert la configuration de demarrage ; "
                                        "le build se lance par make (onglet Infos : commandes).\n", bas=False)
            return
        start = START_SH.replace("'", "")
        c = cfg.replace("'", "")
        if not os.path.exists(RUN_SH):
            # [2026-12-11] start.sh (scheduler) runs the bench through run.sh, gone with the PPA: the
            # configuration is saved (and its globals written when osmo-db is installed), the bench
            # starts with « Demarrer le banc » (osmo-all)
            def go():
                if os.path.exists(OSMO_DB):
                    self.lancer([], brut=["python3", OSMO_DB, "globals-depuis-config", c])
                self._kc_ecrire("configuration enregistree ; le banc du PPA demarre par « Demarrer le banc » (osmo-all)\n")
            self.kc_enregistrer(ensuite=go)
            return

        def go():
            self.onglets.set_current_page(0)
            self.lancer([], brut=["bash", "-c", "python3 '%s' globals-depuis-config '%s' && "
                                  "OSMO_CONFIGURE=1 bash '%s' --config='%s' --no-attach" % (OSMO_DB.replace("'", ""), c, start, c)])
        self.kc_enregistrer(ensuite=go)
