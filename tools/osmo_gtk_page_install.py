# osmo_gtk_page_install.py - the page Installation (operator-full, the PPA).


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import shutil
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_banc import GSM_ROOT, INSTALL_SH, REPO, cwd_sur  # noqa: E402
from osmo_gtk_infos import _cmd  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageInstall:
    """The page Installation (operator-full, the PPA) (a part of Fenetre, osmo-ms-pont.py)."""

    def _onglet_install(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.set_border_width(6)
        haut = Gtk.Box(spacing=6)
        b.pack_start(haut, False, False, 0)
        # [2026-12-10] THE BENCH OF THE PPA: operator-full installs it (apt, git or source), and its
        # status lists the modules of the core, package, state, version, origin. install.sh
        # (osmo-operator) only without it.
        self._ppa = bool(shutil.which("operator-full"))
        if self._ppa:
            boutons = (("Etat", "operator-full status : chaque module du coeur, installe ou non, version, origine",
                        lambda: self.install_verifier()),
                       ("Installer (PPA)", "sudo operator-full install apt : les paquets du dépôt apt de c54x.org (Gitea)",
                        lambda: self._install(["install", "apt"])),
                       ("Installer depuis git", "sudo operator-full install git : les depots tels qu ils sont, construits ici (long)",
                        lambda: self._install(["install", "git"])),
                       ("Simulation", "operator-full install apt --dry-run : les etapes, sans effet",
                        lambda: self._install(["install", "apt", "--dry-run"], root=False)))
        else:
            boutons = (("Verifier", "install.sh --check (sans root)", lambda: self.install_verifier()),
                       ("Installer l'etape", "install.sh --only <etape>", lambda: self._install(["--only", self._etape()])),
                       ("Reinstaller l'etape", "install.sh --only <etape> --reinstall",
                        lambda: self._install(["--only", self._etape(), "--reinstall"])),
                       ("Simulation", "install.sh --dry-run : parcourt tout, sans effet", lambda: self._install(["--dry-run"], root=False)),
                       ("Tout installer", "install.sh : toutes les etapes, dans l'ordre", lambda: self._install([])))
        for lab, tip, f in boutons:
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            haut.pack_start(bt, False, False, 0)
        self.install_racine = Gtk.Label(xalign=0)
        haut.pack_end(self.install_racine, False, False, 0)
        p = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        b.pack_start(p, True, True, 0)
        # state markup, slug, label, mandatory, after, state text
        self.install_store = Gtk.ListStore(str, str, str, str, str, str)
        vue = Gtk.TreeView(model=self.install_store)
        titres = ((0, ""), (1, "module"), (2, "paquet"), (3, "etat"), (4, "version"), (5, "origine")) if self._ppa else \
            ((0, ""), (1, "etape"), (2, "description"), (3, ""), (4, "apres"), (5, "etat"))
        for i, titre in titres:
            vue.append_column(Gtk.TreeViewColumn(titre, Gtk.CellRendererText(), **({"markup": 0} if i == 0 else {"text": i})))
        if not self._ppa:
            vue.connect("row-activated", lambda *_: self._install(["--only", self._etape()]))
        self.install_vue = vue
        sw = Gtk.ScrolledWindow()
        sw.set_size_request(-1, 260)
        sw.add(vue)
        p.pack1(sw, False, False)
        self.install_log, sw2 = self._texte(200, sombre=True)
        p.pack2(sw2, True, False)
        return b

    def _etape(self):
        m, it = self.install_vue.get_selection().get_selected()
        return m[it][1] if it else ""

    @staticmethod
    def _sans_couleur(txt):
        return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", txt)

    def install_lister(self):
        if self._ppa:
            self.install_racine.set_text("operator-full (PPA)")
            self.install_verifier()
            return
        try:
            out = subprocess.run(["bash", INSTALL_SH, "--list"], capture_output=True, text=True, timeout=20,
                                 env=dict(os.environ, NO_COLOR="1"), cwd=cwd_sur(REPO)).stdout
        except (OSError, subprocess.TimeoutExpired) as e:
            self._ecrire_install("install.sh --list : %s\n" % e)
            return
        self.install_store.clear()
        for l in self._sans_couleur(out).splitlines():
            m = re.match(r"^\s{2}(\S+)\s+(.+?)\s{2,}(obligatoire|optionnelle)(?:\s+apres:\s*(.*))?$", l)
            if m:
                self.install_store.append(["", m.group(1), m.group(2), m.group(3), m.group(4) or "", ""])
        r = re.search(r"GSM_ROOT\s*=\s*(\S+)", out)
        self.install_racine.set_text("GSM_ROOT = %s" % (r.group(1) if r else os.environ.get("GSM_ROOT", "/opt/GSM")))
        if len(self.install_store):
            self.install_vue.get_selection().select_path(Gtk.TreePath.new_first())
        self.install_verifier()

    def install_verifier(self):
        if self._ppa:
            def etat():
                try:
                    out = subprocess.run(["operator-full", "status"], capture_output=True, text=True, timeout=60,
                                         env=dict(os.environ, NO_COLOR="1")).stdout
                except (OSError, subprocess.TimeoutExpired) as e:
                    out = "operator-full status : %s\n" % e
                GLib.idle_add(self._etats_ppa, self._sans_couleur(out))
            threading.Thread(target=etat, daemon=True).start()
            return

        def faire():
            try:
                out = subprocess.run(["bash", INSTALL_SH, "--check"], capture_output=True, text=True, timeout=120,
                                     env=dict(os.environ, NO_COLOR="1"), cwd=cwd_sur(REPO)).stdout
            except (OSError, subprocess.TimeoutExpired) as e:
                out = "install.sh --check : %s\n" % e
            GLib.idle_add(self._etats_install, self._sans_couleur(out))
        threading.Thread(target=faire, daemon=True).start()

    def _etats_install(self, out):
        etats = {}
        for l in out.splitlines():
            m = re.match(r"^\[\s*(OK|----|\?|KO|!!)?\s*\]\s+(.+?)\s+\(([^)]*)\)\s*$", l)
            if m:
                etats[m.group(2)] = (m.group(1) or "?", m.group(3))
        couleurs = {"OK": style.tm("#50FA7B"), "----": style.tm("#FF5555"), "?": style.tm("#F1FA8C")}
        for row in self.install_store:
            code, txt = etats.get(row[2], ("?", ""))
            row[0] = '<span foreground="%s">●</span>' % couleurs.get(code, style.tm("#FF5555"))
            row[5] = txt
        self._remplir(self.install_log, "$ install.sh --check\n" + out)
        return False

    def _etats_ppa(self, out):
        """operator-full status: one line per module (module, package, state, version, origin)."""
        self.install_store.clear()
        for l in out.splitlines()[1:]:
            c = l.split()
            # [2026-12-11] a note of operator-full (« sources du PPA (deb-src) : ... ») is no module
            if len(c) < 3 or l.startswith(" ") or ":" in c[0] or " : " in l:
                continue
            ok = c[2].startswith("install")
            v = c[3] if len(c) > 3 else ""
            o = " ".join(c[4:]) if len(c) > 4 else ""
            self.install_store.append(['<span foreground="%s">●</span>' % style.tm("#50FA7B" if ok else "#FF5555"),
                                       c[0], c[1], c[2], v, o])
        # [2026-12-11] what operator-full status leaves out: this window, the tools, the whole PPA
        for mod, paq in (("osmo-gtk", "osmo-gtk"), ("tools", "operator-tools"), ("(tout)", "operator-ppa")):
            v = _cmd(["dpkg-query", "-W", "-f", "${db:Status-Abbrev} ${Version}", paq], timeout=5).split()
            ok = bool(v) and v[0] == "ii"
            self.install_store.append(['<span foreground="%s">●</span>' % style.tm("#50FA7B" if ok else "#888888"),
                                       mod, paq, "installé" if ok else "absent", v[1] if ok and len(v) > 1 else "",
                                       "PPA" if ok else "sudo apt install %s" % paq])
        self._remplir(self.install_log, "$ operator-full status\n" + out)
        return False

    def _ecrire_install(self, txt):
        self._ajouter_couleur(self.install_log, txt)
        return False

    def _install(self, args, root=True):
        if "--only" in args and not self._etape():
            self._ecrire_install("choisir une etape dans la liste\n")
            return
        argv = (["operator-full"] if self._ppa else ["bash", INSTALL_SH]) + args
        self._remplir(self.install_log, "$ %s%s\n" % (" ".join(argv), "   [root]" if root else ""))
        self.lancer([], argv=argv, cwd=cwd_sur(REPO) if os.path.isdir(REPO) else "/", ecrire=self._ecrire_install, root=root, env={"GSM_ROOT": GSM_ROOT},
                    apres=lambda rc: self.install_verifier())
