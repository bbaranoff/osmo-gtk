# osmo_gtk_page_telephones.py - the page Telephones: invitations and accounts of real phones.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import json
import os
import subprocess
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gdk, GdkPixbuf, Gtk, Pango  # noqa: E402

from osmo_gtk_banc import REPO, cwd_sur  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageTelephones:
    """The page Telephones: invitations and accounts of real phones (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ INFOS: the most the machine and the bench can say ══════════════════
    # ── Telephones: the phones of the node (Network Monitor, Android / postmarketOS) ──
    # One tab for what was only in a terminal: the invitation of a NAMED user as
    # a QR code (osmo-inscription --nouveau-qrcode), the accounts and who is on
    # line, the way out to the outside, the phone that lends its SIM (proxy) and
    # the Bluetooth line. Talks to the osmo-inscription service of THIS machine
    # (http://127.0.0.1:8088/admin/..., local only).
    TEL_API = "http://127.0.0.1:%s" % os.environ.get("OSMO_INSCRIPTION_PORT", "8088")

    def _tel_http(self, chemin, corps=None):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.TEL_API + chemin, data=None if corps is None else json.dumps(corps).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode() or "{}")
            except ValueError:
                return {"ok": False, "error": "HTTP %d" % e.code}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": "service osmo-inscription injoignable (%s)" % e}

    def _tel_fil(self, chemin, corps, suite):
        threading.Thread(target=lambda: GLib.idle_add(suite, self._tel_http(chemin, corps)), daemon=True).start()

    def _onglet_telephones(self):
        p = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        p.set_border_width(6)
        # left: the invitation and its QR code
        g = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        g.set_size_request(380, -1)
        t = Gtk.Label(xalign=0)
        t.set_markup("<b>Inviter un telephone</b>")
        g.pack_start(t, False, False, 0)
        aide = Gtk.Label(xalign=0, wrap=True)
        aide.set_text("Un pseudo par personne (obligatoire), puis le QR code : dans Network Monitor "
                      "(Android ou postmarketOS), « Demarrage rapide » puis « Scanner le QR code ». "
                      "L invitation sert une fois.")
        g.pack_start(aide, False, False, 0)
        ligne = Gtk.Box(spacing=6)
        self.tel_pseudo = Gtk.Entry(placeholder_text="pseudo de la personne")
        self.tel_pseudo.connect("activate", lambda *_: self.tel_inviter())
        ligne.pack_start(self.tel_pseudo, True, True, 0)
        b = Gtk.Button(label="Creer le QR code")
        b.connect("clicked", lambda *_: self.tel_inviter())
        ligne.pack_start(b, False, False, 0)
        g.pack_start(ligne, False, False, 0)
        # the address of the bench put in the QR code: the phone must reach it from where it
        # is. The local one only works on the Wi-Fi of the bench, the tunnel's one from anywhere
        # (with the WireGuard tunnel up on the phone).
        ligne = Gtk.Box(spacing=6)
        ligne.pack_start(Gtk.Label(label="Le telephone joint le banc par", xalign=0), False, False, 0)
        self.tel_reseau = Gtk.ComboBoxText()
        self.tel_reseau.set_tooltip_text("L adresse du banc mise dans le QR code. Reseau local : le telephone doit "
                                         "etre sur le Wi-Fi du banc. Tunnel WireGuard : de partout, tunnel actif "
                                         "sur le telephone.")
        for ident, texte in self._tel_adresses():
            self.tel_reseau.append(ident, texte)
        self.tel_reseau.set_active(0)
        ligne.pack_start(self.tel_reseau, True, True, 0)
        g.pack_start(ligne, False, False, 0)
        self.tel_qr = Gtk.Image()
        g.pack_start(self.tel_qr, False, False, 6)
        self.tel_lien = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.tel_lien.set_line_wrap_mode(Pango.WrapMode.CHAR)
        g.pack_start(self.tel_lien, False, False, 0)
        self.tel_copier = Gtk.Button(label="Copier le lien")
        self.tel_copier.set_sensitive(False)
        self.tel_copier.connect("clicked", lambda *_: Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(
            getattr(self, "_tel_lien", ""), -1))
        g.pack_start(self.tel_copier, False, False, 0)
        p.pack1(g, False, False)
        # right: accounts, proxy, Bluetooth
        d = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        haut = Gtk.Box(spacing=6)
        bt = Gtk.Button(label="Actualiser")
        bt.connect("clicked", lambda *_: self.tel_actualiser())
        haut.pack_start(bt, False, False, 0)
        self.tel_demarrage = Gtk.Button(label="Demarrer le service")
        self.tel_demarrage.set_tooltip_text("Demarre osmo-inscription (port 8088, reseau local de confiance uniquement).")
        self.tel_demarrage.connect("clicked", self.tel_demarrer)
        haut.pack_start(self.tel_demarrage, False, False, 0)
        self._tel_demarrage_en_cours = False
        self.tel_heure = Gtk.Label(xalign=0)
        haut.pack_start(self.tel_heure, False, False, 0)
        d.pack_start(haut, False, False, 0)
        # number, pseudo, state markup, way out, on line
        self.tel_store = Gtk.ListStore(str, str, str, bool)
        vue = Gtk.TreeView(model=self.tel_store)
        for i, titre in ((2, ""), (0, "poste"), (1, "pseudo")):
            r = Gtk.CellRendererText()
            vue.append_column(Gtk.TreeViewColumn(titre, r, **({"markup": i} if i == 2 else {"text": i})))
        rt = Gtk.CellRendererToggle()
        rt.connect("toggled", self._tel_sortie)
        vue.append_column(Gtk.TreeViewColumn("sortie vers l exterieur", rt, active=3))
        sw = Gtk.ScrolledWindow()
        sw.add(vue)
        d.pack_start(sw, True, True, 0)
        self.tel_vue = vue
        vue.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        # the clean-up: selected phones, those that are off line, everything
        menage = Gtk.Box(spacing=6)
        for texte, quoi, aide in (
                ("Effacer la selection", "selection", "Retire les postes selectionnes (Ctrl ou Maj pour plusieurs)."),
                ("Effacer les hors ligne", "hors_ligne", "Retire tous les postes qui ne sont pas en ligne en ce moment."),
                ("Tout effacer", "tous", "Retire TOUS les postes : chaque telephone devra etre reinvite."),
                ("Effacer les invitations", "invitations", "Annule les invitations en attente, jamais utilisees.")):
            bm = Gtk.Button(label=texte)
            bm.set_tooltip_text(aide + " Les numeros redeviennent libres.")
            bm.connect("clicked", self._tel_effacer, quoi)
            menage.pack_start(bm, False, False, 0)
        d.pack_start(menage, False, False, 0)
        self.tel_invits = Gtk.Label(xalign=0, wrap=True)
        d.pack_start(self.tel_invits, False, False, 0)
        self.tel_proxy = Gtk.Label(xalign=0, wrap=True)
        d.pack_start(self.tel_proxy, False, False, 0)
        bas = Gtk.Box(spacing=6)
        self.tel_bt = Gtk.Label(xalign=0, wrap=True)
        bas.pack_start(self.tel_bt, True, True, 0)
        ba = Gtk.Button(label="Associer un telephone (Bluetooth)")
        ba.set_tooltip_text("Le noeud devient visible 3 min ; associez-le depuis les reglages Bluetooth du "
                            "telephone, ou depuis l onglet Proxy de l appli. La ligne se met en place seule.")
        ba.connect("clicked", lambda *_: self._tel_fil("/admin/bluetooth/associer", {}, lambda r: self.tel_actualiser()))
        bas.pack_start(ba, False, False, 0)
        d.pack_start(bas, False, False, 0)
        p.pack2(d, True, False)
        GLib.timeout_add_seconds(5, self._tel_tic, p)
        return p

    def _tel_tic(self, page):
        if self.onglets.get_nth_page(self.onglets.get_current_page()) is page:
            self.tel_actualiser()
        return True

    def tel_demarrer(self, *_):
        if self._tel_demarrage_en_cours:
            return False
        self._tel_demarrage_en_cours = True
        self.tel_demarrage.set_sensitive(False)
        self.tel_heure.set_text("Demarrage de osmo-inscription...")
        self.lancer([], argv=["systemctl", "start", "osmo-inscription.service"],
                    cwd=cwd_sur(REPO), root=True, apres=self._tel_demarre)
        return False

    def _tel_demarre(self, rc):
        self._tel_demarrage_en_cours = False
        self.tel_demarrage.set_sensitive(True)
        if rc != 0:
            self.tel_heure.set_text("Demarrage refuse ou en echec (code %s) : journalctl -u osmo-inscription" % rc)
            self.ecrire("osmo-inscription : journalctl -u osmo-inscription -n 50 --no-pager\n")
        else:
            self.tel_actualiser()
        return False

    def tel_actualiser(self):
        if not self._tel_demarrage_en_cours:
            self._tel_fil("/admin/etat", None, self._tel_montrer)
        return False

    def _tel_montrer(self, e):
        if self._tel_demarrage_en_cours:
            return False
        if not e.get("ok"):
            self.tel_demarrage.show()
            self.tel_heure.set_text(e.get("error", "erreur"))
            return False
        self.tel_demarrage.hide()
        self.tel_heure.set_text("noeud %s - releve a %s" % (e.get("noeud") or "?", time.strftime("%H:%M:%S")))
        lignes = [[c["num"], c["pseudo"],
                   '<span foreground="%s">●</span>' % (style.VERT if c["en_ligne"] else style.GRIS),
                   c["sortie"]] for c in e.get("comptes", [])]
        if lignes != [list(r) for r in self.tel_store]:      # unchanged: the selection stays
            self.tel_store.clear()
            for li in lignes:
                self.tel_store.append(li)
        inv = e.get("invitations", [])
        self.tel_invits.set_text("Invitations en attente : " + (", ".join(
            "%s… (%s)" % (i["debut"], i["pseudo"] or "sans pseudo") for i in inv) or "aucune"))
        px = e.get("proxy", {})
        self.tel_proxy.set_text("Pret de SIM (SMS) : " + (
            "poste %s, vers %s, %d SMS en attente" % (px.get("user"), px.get("dest") or "?", px.get("attente", 0))
            if px.get("actif") else "aucun telephone ne prete sa SIM"))
        b = e.get("bluetooth", {})
        li = b.get("ligne")
        if b.get("fenetre"):
            txt = "le noeud « %s » attend un telephone (encore %d s)" % ((b.get("adaptateur") or {}).get("nom", "?"), b["fenetre"])
        elif li:
            nom = next((x["nom"] for x in b.get("appaires", []) if x["adresse"] == li["adresse"]), li["adresse"])
            txt = "%s, %s" % (nom, ("connecte, ligne libre" if li.get("etat") == "Free" else "en appel")
                              if li.get("connecte") else "hors de portee")
        else:
            txt = b.get("message") or "aucun telephone associe"
        self.tel_bt.set_text("Ligne Bluetooth (appels) : " + txt)
        return False

    def _tel_effacer(self, _b, quoi):
        m, chemins = self.tel_vue.get_selection().get_selected_rows()
        nums = [m[c][0] for c in chemins]
        corps, question = {
            "selection": ({"nums": nums}, "Effacer %s ?" % (", ".join(nums) or "(aucun poste selectionne)")),
            "hors_ligne": ({"hors_ligne": True}, "Effacer tous les postes hors ligne ?"),
            "tous": ({"tous": True}, "Effacer TOUS les postes du noeud ?"),
            "invitations": ({"invitations": True}, "Annuler les invitations en attente ?"),
        }[quoi]
        if quoi == "selection" and not nums:
            self.tel_heure.set_text("selectionnez d abord un ou plusieurs postes")
            return
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                                buttons=Gtk.ButtonsType.OK_CANCEL, text=question)
        dlg.format_secondary_text("Un poste efface ne peut plus se connecter : son telephone devra scanner une "
                                  "nouvelle invitation. Les numeros redeviennent libres.")
        ok = dlg.run() == Gtk.ResponseType.OK
        dlg.destroy()
        if ok:
            self._tel_fil("/admin/effacer", corps, self._tel_efface)

    def _tel_efface(self, r):
        self.tel_actualiser()
        if r.get("ok"):
            self.tel_heure.set_text("effaces : %s, %d invitation(s)" % (" ".join(r.get("postes", [])) or "aucun poste",
                                                                        r.get("invitations", 0)))
        else:
            self.tel_heure.set_text(r.get("error", "erreur"))
        return False

    def _tel_sortie(self, _r, chemin):
        it = self.tel_store.get_iter(chemin)
        num, oui = self.tel_store[it][0], not self.tel_store[it][3]
        self._tel_fil("/admin/sortie", {"num": num, "oui": oui}, lambda r: self.tel_actualiser())

    @staticmethod
    def _tel_adresses():
        """The addresses of the bench a phone can be told to join: (id, text) for the list. The id
        is the address ("" = the one osmo-inscription picks itself, the default route's)."""
        choix = [("", "le reseau local (Wi-Fi du banc)")]
        try:
            r = subprocess.run(["ip", "-4", "-br", "addr"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return choix
        for li in r.splitlines():
            c = li.split()
            if len(c) < 3 or c[0] == "lo" or c[0].startswith(("docker", "br-", "veth", "virbr", "tun", "apn")):
                continue
            ip = c[2].split("/")[0]
            if c[0].startswith("wg"):
                choix.append((ip, "le tunnel WireGuard (%s)" % ip))
            else:
                choix.append((ip, "%s (%s)" % (c[0], ip)))
        return choix

    def tel_inviter(self):
        pseudo = self.tel_pseudo.get_text().strip()
        if not pseudo:
            self.tel_lien.set_text("Il faut un pseudo : pas d invitation sans nom.")
            return
        self._tel_fil("/admin/invitation", {"pseudo": pseudo, "noeud": self.tel_reseau.get_active_id() or ""},
                      self._tel_invite)

    def _tel_invite(self, r):
        if not r.get("ok"):
            self.tel_qr.clear()
            self.tel_copier.set_sensitive(False)
            self.tel_lien.set_text(r.get("error", "erreur"))
            return False
        self._tel_lien = r["lien"]
        self.tel_lien.set_text(r["lien"])
        self.tel_copier.set_sensitive(True)
        self.tel_pseudo.set_text("")
        try:        # the PNG goes through a pipe: the secret never lands in a file
            png = subprocess.run(["qrencode", "-o", "-", "-s", "7", "-m", "3", r["lien"]],
                                 capture_output=True, check=True, timeout=10).stdout
            ld = GdkPixbuf.PixbufLoader.new_with_type("png")
            ld.write(png)
            ld.close()
            self.tel_qr.set_from_pixbuf(ld.get_pixbuf())
        except (OSError, subprocess.SubprocessError, GLib.Error) as err:
            self.tel_qr.clear()
            self.tel_lien.set_text("%s\n(QR code impossible : %s - apt install qrencode)" % (r["lien"], err))
        self.tel_actualiser()
        return False
