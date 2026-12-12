# osmo_gtk_page_reseau.py - the page Reseau: the WAN tunnel (WireGuard), LoRa.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import glob
import os

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_banc import BANC_ARGS, REPO, WG_SH, cwd_sur  # noqa: E402
from osmo_gtk_infos import _cmd  # noqa: E402
from osmo_gtk_nav import SectionRepliable  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


class PageReseau:
    """The page Reseau: the WAN tunnel (WireGuard), LoRa (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ RESEAU: the WAN (WireGuard) and the LoRa link ═══════════════════════
    # WAN: tools/osmo-wg.sh - this node's address (10.99.0.1, the hub, by
    # default), its UDP port, its keys; an INVITATION file made here and opened
    # in the osmo-gtk of the other node replaces every exchange of keys.
    # LoRa: the voice of the inter-node call on a RNode (start.sh --lora N).
    # Both also say how the BENCH starts (tools/osmo-banc-args.sh).
    def _onglet_reseau(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        b.set_border_width(6)
        self.rs_occupe = False
        cadre = SectionRepliable(" WAN - le tunnel WireGuard entre les noeuds ")
        b.pack_start(cadre, False, False, 0)
        g = Gtk.Grid(column_spacing=8, row_spacing=6)
        g.set_border_width(8)
        cadre.add(g)

        def ligne(r, texte, w, aide=None):
            lab = Gtk.Label(label=texte, xalign=0)
            g.attach(lab, 0, r, 1, 1)
            g.attach(w, 1, r, 1, 1)
            if aide:
                h = Gtk.Label(xalign=0)
                h.set_markup(style.tm('<span foreground="#888888">%s</span>') % aide)
                g.attach(h, 2, r, 1, 1)
        self.rs_etat = Gtk.Label(xalign=0)
        g.attach(self.rs_etat, 0, 0, 3, 1)
        self.rs_adresse = Gtk.Entry(text="10.99.0.1", width_chars=16)
        ligne(1, "Adresse de ce noeud", self.rs_adresse, "10.99.0.1 = le hub (par defaut) ; 10.99.0.N pour un autre noeud")
        self.rs_port = Gtk.Entry(text="51820", width_chars=8)
        ligne(2, "Port d ecoute (UDP)", self.rs_port, "WireGuard ecoute sur ce port, sur toutes les adresses de la machine")
        self.rs_privee = Gtk.Entry(width_chars=46, visibility=False,
                                   placeholder_text="vide = garder celle de la machine (creee ici si absente)")
        ligne(3, "Cle privee", self.rs_privee, "ne quitte jamais cette machine")
        self.rs_publique = Gtk.Entry(width_chars=46, editable=False)
        ligne(4, "Cle publique", self.rs_publique, "celle que les autres noeuds connaissent")
        l = Gtk.Box(spacing=6)
        g.attach(l, 0, 5, 3, 1)
        self.rs_boutons = []
        for lab, tip, f in (("Appliquer", "wg regler : ecrit l adresse, le port (et la cle si elle est donnee), monte le tunnel", self.rs_appliquer),
                            ("Monter", "wg up", lambda: self._rs_wg(["up"])),
                            ("Arreter", "wg down", lambda: self._rs_wg(["down"]))):
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            l.pack_start(bt, False, False, 0)
            self.rs_boutons.append(bt)
        l = Gtk.Box(spacing=6)
        g.attach(l, 0, 6, 3, 1)
        self.rs_public_ip = Gtk.Entry(width_chars=22, placeholder_text="adresse publique de ce hub")
        self.rs_public_ip.set_tooltip_text("l adresse (ou le nom) par laquelle l autre noeud joint cette machine ; vide = son adresse locale")
        for lab, tip, f in (("Inviter un noeud...", "sur le hub : accepte un noeud de plus et ecrit SON fichier de configuration", self.rs_inviter),
                            ("Ouvrir une invitation...", "sur l autre noeud : prend le fichier recu du hub, le tunnel est monte", self.rs_importer)):
            bt = Gtk.Button(label=lab)
            bt.set_tooltip_text(tip)
            bt.connect("clicked", lambda _b, f=f: f())
            l.pack_start(bt, False, False, 0)
            self.rs_boutons.append(bt)
        l.pack_start(self.rs_public_ip, False, False, 0)
        l = Gtk.Box(spacing=6)
        g.attach(l, 0, 7, 3, 1)
        self.rs_wan = Gtk.CheckButton(label="Le banc demarre en WAN, noeud")
        self.rs_wan.set_tooltip_text("start.sh --wan --node N --hub-ip <hub> a chaque demarrage du banc")
        l.pack_start(self.rs_wan, False, False, 0)
        self.rs_noeud = Gtk.SpinButton.new_with_range(1, 254, 1)
        l.pack_start(self.rs_noeud, False, False, 0)
        l.pack_start(Gtk.Label(label="hub"), False, False, 0)
        self.rs_hub = Gtk.Entry(text="10.99.0.1", width_chars=14)
        l.pack_start(self.rs_hub, False, False, 0)
        bt = Gtk.Button(label="Enregistrer")
        bt.connect("clicked", lambda *_: self._rs_args(["wan", str(self.rs_noeud.get_value_as_int()), self.rs_hub.get_text().strip()]
                                                       if self.rs_wan.get_active() else ["wan", "non"]))
        l.pack_start(bt, False, False, 0)
        self.rs_boutons.append(bt)

        cadre = SectionRepliable(" LoRa - la voix de l appel entre deux noeuds, par radio (RNode) ")
        b.pack_start(cadre, False, False, 0)
        l = Gtk.Box(spacing=6)
        l.set_border_width(8)
        cadre.add(l)
        self.rs_lora = Gtk.ComboBoxText()
        for i, t in (("non", "pas de LoRa"), ("1", "ce noeud est le noeud LoRa 1"), ("2", "ce noeud est le noeud LoRa 2")):
            self.rs_lora.append(i, t)
        self.rs_lora.set_active_id("non")
        l.pack_start(self.rs_lora, False, False, 0)
        l.pack_start(Gtk.Label(label="Radio"), False, False, 6)
        self.rs_lora_port = Gtk.ComboBoxText()
        self.rs_lora_port.set_tooltip_text("le port serie du RNode (Heltec V3) ; automatique = le premier trouve")
        l.pack_start(self.rs_lora_port, False, False, 0)
        bt = Gtk.Button(label="Enregistrer")
        bt.set_tooltip_text("start.sh --lora N [--lora-port=...] a chaque demarrage du banc")
        bt.connect("clicked", lambda *_: self.rs_lora_enregistrer())
        l.pack_start(bt, False, False, 0)
        self.rs_boutons.append(bt)
        self.rs_lora_etat = Gtk.Label(xalign=0)
        l.pack_start(self.rs_lora_etat, False, False, 6)

        self.rs_log, sw = self._texte(160, sombre=True)
        b.pack_start(sw, True, True, 0)
        return b

    def _rs_ecrire(self, txt):
        self._ajouter_couleur(self.rs_log, txt)
        return False

    def _rs_occupe(self, oui):
        self.rs_occupe = oui
        for bt in self.rs_boutons:
            bt.set_sensitive(not oui)

    def rs_actualiser(self):
        """What is in place: the tunnel (root: /etc/wireguard is closed), the bench options, the serial ports."""
        ports = sorted(glob.glob("/dev/serial/by-id/*") + glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
        avant = self.rs_lora_port.get_active_id()
        self.rs_lora_port.remove_all()
        self.rs_lora_port.append("auto", "automatique")
        for p in ports:
            self.rs_lora_port.append(p, os.path.basename(p))
        self.rs_lora_etat.set_markup('<span foreground="%s">●</span> %s' % (
            (style.tm("#50FA7B"), "%d port(s) serie" % len(ports)) if ports else (style.tm("#F1FA8C"), "aucune radio branchee")))
        a = dict(x.split("=", 1) for x in _cmd(["bash", BANC_ARGS, "lire"], timeout=5).split() if "=" in x)
        self.rs_wan.set_active(a.get("wan", "non") != "non")
        if a.get("wan", "non").isdigit():
            self.rs_noeud.set_value(int(a["wan"]))
        self.rs_hub.set_text(a.get("hub", "10.99.0.1"))
        self.rs_lora.set_active_id(a.get("lora", "non") if a.get("lora") in ("1", "2") else "non")
        port = a.get("port", "auto")
        self.rs_lora_port.set_active_id(port if port in ports else avant if avant in ports else "auto")
        if self.rs_occupe:
            return False
        self._rs_occupe(True)
        recu = []

        def apres(_rc):
            self._rs_occupe(False)
            d = dict(l.split("=", 1) for l in "".join(recu).splitlines() if "=" in l)
            role = next((l for l in "".join(recu).splitlines() if l.split(" ")[0] in ("hub", "noeud", "aucun")), "aucun arrete")
            if d.get("adresse"):
                self.rs_adresse.set_text(d["adresse"])
            if d.get("port"):
                self.rs_port.set_text(d["port"])
            self.rs_publique.set_text(d.get("publique", ""))
            monte = role.endswith("monte")
            self.rs_etat.set_markup('<span foreground="%s">●</span> %s' % (
                style.tm("#50FA7B") if monte else style.tm("#FF5555") if not role.startswith("aucun") else style.tm("#888888"),
                "ce noeud est le hub, tunnel monte" if role == "hub monte" else
                "ce noeud est le hub, tunnel arrete" if role.startswith("hub") else
                "pas encore de tunnel : « Appliquer » fait de ce noeud le hub 10.99.0.1, ou « Ouvrir une invitation »" if role.startswith("aucun") else
                GLib.markup_escape_text(role.replace("monte", "- tunnel monte").replace("arrete", "- tunnel arrete"))))
        self.lancer([], argv=["bash", "-c", 'bash "$0" lire; bash "$0" role', WG_SH], cwd=cwd_sur(REPO),
                    ecrire=lambda t: recu.append(t) and False, root=True, apres=apres)
        return False

    def _rs_wg(self, args, env=None):
        if self.rs_occupe:
            return
        self._rs_occupe(True)
        self._remplir(self.rs_log, "$ wg %s   [root]\n" % " ".join(args))

        def apres(_rc):
            self._rs_occupe(False)
            self.rs_privee.set_text("")
            self.rs_actualiser()
        self.lancer([], argv=["bash", WG_SH] + args, cwd=cwd_sur(REPO), ecrire=self._rs_ecrire, root=True, env=env, apres=apres)

    def rs_appliquer(self):
        cle = self.rs_privee.get_text().strip()
        self._rs_wg(["regler", self.rs_adresse.get_text().strip(), self.rs_port.get_text().strip() or "51820"],
                    env={"OSMO_WG_CLE": cle} if cle else None)

    def _rs_fichier(self, titre, action, nom=None):
        d = Gtk.FileChooserDialog(title=titre, transient_for=self, action=action)
        d.add_buttons("Annuler", Gtk.ResponseType.CANCEL, "Choisir", Gtk.ResponseType.OK)
        if nom:
            d.set_current_name(nom)
            d.set_do_overwrite_confirmation(True)
        f = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        return f

    def rs_inviter(self):
        f = self._rs_fichier("Enregistrer l invitation du nouveau noeud", Gtk.FileChooserAction.SAVE, "osmo-wg-noeud.conf")
        if f:
            ep = self.rs_public_ip.get_text().strip()
            self._rs_wg(["inviter"] + ([ep] if ep else []) + [f if f.endswith(".conf") else f + ".conf"])

    def rs_importer(self):
        f = self._rs_fichier("Ouvrir l invitation recue du hub", Gtk.FileChooserAction.OPEN)
        if f:
            self._rs_wg(["importer", f])

    def _rs_args(self, args):
        if self.rs_occupe:
            return
        self._rs_occupe(True)
        self._remplir(self.rs_log, "$ osmo-banc-args.sh %s   [root]\n" % " ".join(args))

        def apres(_rc):
            self._rs_occupe(False)
        self.lancer([], argv=["bash", BANC_ARGS] + args, cwd=cwd_sur(REPO), ecrire=self._rs_ecrire, root=True, apres=apres)

    def rs_lora_enregistrer(self):
        n, p = self.rs_lora.get_active_id() or "non", self.rs_lora_port.get_active_id() or "auto"
        self._rs_args(["lora", "non"] if n == "non" else ["lora", n] + ([p] if p != "auto" else []))
