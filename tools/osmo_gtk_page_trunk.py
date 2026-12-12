# osmo_gtk_page_trunk.py - the page Trunk SIP.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk  # noqa: E402

from osmo_gtk_banc import REPO, cwd_sur  # noqa: E402
from osmo_gtk_journaux import _vers_la_fin_tv  # noqa: E402


# ── the air: UDP copies of the bridge ────────────────────────────────────────
# THE SIP TRUNK (tab « Trunk SIP »): what is written to TRUNK_DIR/pjsip_trunk.conf from what is
# typed in the tab. No operator, no login and no password in the repository.
TRUNK_DIR = os.environ.get("OSMO_ASTERISK_DIR", "/etc/asterisk")


TRUNK_MODELE = """; pjsip_trunk.conf - written by osmo-gtk (tab « Trunk SIP »), do not edit by hand.
; The SIP trunk of the bench: PJSIP/<number>@trunk_sip goes out, its calls come in [trunk_in].

[trunk_sip_auth]
type=auth
auth_type=userpass
username=%(user)s
password=%(mdp)s

[trunk_sip]
type=aor
contact=sip:%(serveur)s
qualify_frequency=60
qualify_timeout=5.0

[trunk_sip]
type=endpoint
transport=transport-udp
context=trunk_in
disallow=all
allow=gsm
allow=ulaw
allow=alaw
outbound_auth=trunk_sip_auth
aors=trunk_sip
from_user=%(numero)s
from_domain=%(hote)s
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
media_encryption=no
dtmf_mode=rfc4733

[trunk_sip-identify]
type=identify
endpoint=trunk_sip
match=%(hote)s
"""


TRUNK_REG = """
[trunk_sip_reg]
type=registration
transport=transport-udp
outbound_auth=trunk_sip_auth
server_uri=sip:%(serveur)s
client_uri=sip:%(user)s@%(serveur)s
contact_user=%(user)s
retry_interval=60
forbidden_retry_interval=600
expiration=300
line=yes
endpoint=trunk_sip
"""


class PageTrunk:
    """The page Trunk SIP (a part of Fenetre, osmo-ms-pont.py)."""

    # ══ TRUNK SIP: the way out to the public network, typed here ════════════
    def _onglet_trunk(self):
        """The SIP trunk of the bench (an account at a SIP operator). NOTHING of it is in the
        repository: server, SIP login and password are typed here and written to
        /etc/asterisk/pjsip_trunk.conf (root, mode 640, included by pjsip.conf), then Asterisk
        is reloaded. The dialplan reaches it as PJSIP/<number>@trunk_sip; its calls arrive in
        [trunk_in]."""
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        b.set_border_width(10)
        g = Gtk.Grid(column_spacing=10, row_spacing=6)
        b.pack_start(g, False, False, 0)
        self.tk = {}
        for i, (cle, lab, aide, secret) in enumerate((
                ("serveur", "Serveur SIP", "le registrar de l operateur, par exemple sip.exemple.net (ou hote:port)", False),
                ("user", "Identifiant SIP", "le login SIP du compte chez l operateur", False),
                ("mdp", "Mot de passe SIP", "il n est ecrit que dans /etc/asterisk/pjsip_trunk.conf (root, 640)", True),
                ("numero", "Numero presente", "facultatif : le numero montre a l appele (defaut : l identifiant)", False))):
            l = Gtk.Label(label=lab, xalign=1)
            e = Gtk.Entry(width_chars=42, placeholder_text=aide)
            if secret:
                e.set_visibility(False)
                e.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            g.attach(l, 0, i, 1, 1)
            g.attach(e, 1, i, 1, 1)
            self.tk[cle] = e
        self.tk_reg = Gtk.CheckButton(label="s enregistrer aupres de l operateur (appels entrants)")
        self.tk_reg.set_active(True)
        g.attach(self.tk_reg, 1, 4, 1, 1)
        ligne = Gtk.Box(spacing=6)
        b.pack_start(ligne, False, False, 0)
        for lab, cls, f in (("Ecrire le trunk et recharger Asterisk", "suggested-action", self.tk_ecrire),
                            ("Etat", None, self.tk_etat), ("Retirer le trunk", "destructive-action", self.tk_retirer)):
            bt = Gtk.Button(label=lab)
            if cls:
                bt.get_style_context().add_class(cls)
            bt.connect("clicked", lambda _b, f=f: f())
            ligne.pack_start(bt, False, False, 0)
        self.tk_sortie, sw = self._texte(160)
        b.pack_start(sw, True, True, 0)
        self._remplir(self.tk_sortie, "Le trunk n est ecrit nulle part dans le depot : renseigner le compte, puis "
                                      "« Ecrire le trunk ».\n« Etat » montre ce qu Asterisk en dit (sans le mot de passe).\n")
        return b

    def _tk_dire(self, txt):
        buf = self.tk_sortie.get_buffer()
        buf.insert(buf.get_end_iter(), txt)
        _vers_la_fin_tv(self.tk_sortie)
        return False

    def tk_ecrire(self):
        v = {k: e.get_text().strip() for k, e in self.tk.items()}
        v["mdp"] = self.tk["mdp"].get_text()
        err = []
        if not re.match(r"^[A-Za-z0-9.-]+(:\d+)?$", v["serveur"]):
            err.append("serveur : un nom d hote ou une adresse (hote ou hote:port)")
        if not re.match(r"^[\w.@+-]+$", v["user"]):
            err.append("identifiant : lettres, chiffres, . @ + - _")
        if not v["mdp"] or re.search(r"[\r\n;]", v["mdp"]):
            err.append("mot de passe : requis, sans retour a la ligne ni point-virgule (commentaire d Asterisk)")
        if v["numero"] and not re.match(r"^[\w.+-]+$", v["numero"]):
            err.append("numero presente : chiffres, +, lettres")
        if err:
            return self._remplir(self.tk_sortie, "Refuse :\n  " + "\n  ".join(err) + "\n")
        v["numero"] = v["numero"] or v["user"]
        v["hote"] = v["serveur"].split(":")[0]
        conf = TRUNK_MODELE % v + ((TRUNK_REG % v) if self.tk_reg.get_active() else "")
        # through a file of the user's own (0600), installed by root, then removed
        fd, tmp = __import__("tempfile").mkstemp(prefix="trunk-", suffix=".conf")
        with os.fdopen(fd, "w") as f:
            f.write(conf)
        cmd = ("install -m 640 -o asterisk -g asterisk '%(t)s' %(d)s/pjsip_trunk.conf 2>/dev/null "
               "|| install -m 640 '%(t)s' %(d)s/pjsip_trunk.conf; rc=$?; rm -f '%(t)s'; [ $rc = 0 ] || exit $rc; "
               "grep -q '^#tryinclude pjsip_trunk.conf' %(d)s/pjsip.conf "
               "|| printf '\\n; the SIP trunk, written by osmo-gtk (tab Trunk SIP)\\n#tryinclude pjsip_trunk.conf\\n' >> %(d)s/pjsip.conf; "
               "asterisk -rx 'module reload res_pjsip.so' >/dev/null 2>&1; sleep 3; "
               "echo 'trunk ecrit : %(d)s/pjsip_trunk.conf'; asterisk -rx 'pjsip show registrations' 2>&1 | tail -n 6"
               % {"t": tmp, "d": TRUNK_DIR})
        self.tk["mdp"].set_text("")
        self._remplir(self.tk_sortie, "ecriture du trunk %s@%s ...\n" % (v["user"], v["serveur"]))
        self.lancer([], argv=["bash", "-c", cmd], cwd=cwd_sur(REPO), ecrire=self._tk_dire)

    def tk_etat(self):
        self._remplir(self.tk_sortie, "")
        self.lancer([], argv=["bash", "-c",
                              "[ -f %(d)s/pjsip_trunk.conf ] && echo 'trunk : '$(sed -n 's/^client_uri=//p; s/^contact=//p' %(d)s/pjsip_trunk.conf | head -n 1) "
                              "|| echo 'pas de trunk ecrit (%(d)s/pjsip_trunk.conf)'; "
                              "asterisk -rx 'pjsip show registrations' 2>&1 | tail -n 8; "
                              "asterisk -rx 'pjsip show endpoint trunk_sip' 2>&1 | grep -E 'Endpoint:|Contact:|Unable' | head -n 4"
                              % {"d": TRUNK_DIR}], cwd=cwd_sur(REPO), ecrire=self._tk_dire)

    def tk_retirer(self):
        self._remplir(self.tk_sortie, "")
        self.lancer([], argv=["bash", "-c",
                              "rm -f %(d)s/pjsip_trunk.conf && asterisk -rx 'module reload res_pjsip.so' >/dev/null 2>&1; "
                              "echo 'trunk retire : plus de sortie SIP vers l exterieur'" % {"d": TRUNK_DIR}],
                    cwd=cwd_sur(REPO), ecrire=self._tk_dire)
