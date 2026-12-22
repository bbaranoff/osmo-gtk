# osmo_gtk_page_navigateur.py - the page Navigateur: a web browser in the window (WebKitGTK).
#
# IT DOES NOT USE THE ADDRESS OF THE COMPUTER. It goes out by the GPRS of a phone of the bench, the one
# chosen in the bar: a SOCKS5 proxy per phone (interface, scripts/gprs-socks.py: 127.0.0.1:10800+N,
# /run/osmo-gprs/N holds its address) that connects from the PDP context of the phone; the names are
# resolved at the other end of the radio, by the gateway of the GGSN. No phone attached: nothing is loaded, never by the computer instead. Only the pages of
# this machine (127.0.0.1: osmo-web) are read directly.
#
# One view: back, forward, reload / stop, home, the address bar (an address or words to search), the
# text search (Ctrl+F), the zoom (Ctrl +, -, 0). A link asking for a new window opens here. The
# engine is only loaded at the FIRST visit of the page: a window that never comes here pays nothing,
# and without gir1.2-webkit2-4.1 the page says what to install. Cookies and cache:
# ~/.local/share/osmo-gtk/web and ~/.cache/osmo-gtk/web.
import html
import os
import re
import socket
import subprocess
import time
import urllib.parse

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

RECHERCHE = os.environ.get("OSMO_GTK_RECHERCHE", "https://duckduckgo.com/?q=%s")
ACCUEIL = "about:accueil"
LIENS = (("osmo-web, le banc dans le navigateur", "http://127.0.0.1:8080/"),
         ("c54x.org", "https://c54x.org/"),
         ("Osmocom", "https://osmocom.org/"),
         ("Les specifications 3GPP", "https://www.3gpp.org/ftp/Specs/archive/"))


GPRS_ETAT = "/run/osmo-gprs"
SANS_GPRS = ("Aucun telephone en GPRS n est choisi. Le navigateur ne sort jamais par l adresse de l ordinateur : "
             "attachez un telephone (sudo interface instance 2 gprs), puis choisissez-le en haut a droite.")
LOCAUX = ["127.0.0.1", "localhost", "::1"]


def telephones():
    """[(N, address)] of the phones with an open PDP context whose proxy answers."""
    r = []
    try:
        noms = sorted((n for n in os.listdir(GPRS_ETAT) if n.isdigit()), key=int)
    except OSError:
        return r
    for n in noms:
        try:
            with open(os.path.join(GPRS_ETAT, n)) as f:
                ip = f.read(64).strip()
            socket.create_connection(("127.0.0.1", 10800 + int(n)), 0.3).close()
        except (OSError, ValueError):
            continue
        r.append((int(n), ip))
    return r


def est_local(uri):
    return (urllib.parse.urlsplit(uri).hostname or "") in LOCAUX or uri.startswith(("file:", "about:"))


def taille(n):
    for u in ("o", "Ko", "Mo"):
        if n < 1000:
            return ("%d %s" if u == "o" else "%.1f %s") % (n, u)
        n /= 1000
    return "%.1f Go" % n


def adresse(texte):
    """What the address bar holds -> the URI to load: an address as it is, a host with http(s)
    in front (http for this machine and the numeric addresses), anything else is searched."""
    t = texte.strip()
    if not t or t == ACCUEIL:
        return ACCUEIL
    if re.match(r"^(https?|file)://", t, re.I) or t == "about:blank":
        return t
    if t.startswith("/") and os.path.exists(t):
        return GLib.filename_to_uri(t, None)
    m = re.match(r"^(\[[0-9a-fA-F:]+\]|[\w.-]+)(:\d{1,5})?([/?#]\S*)?$", t)
    if m:
        hote = m.group(1)
        local = hote == "localhost" or hote.startswith("[") or re.fullmatch(r"\d+(\.\d+){3}", hote)
        if local or m.group(2) or re.search(r"\.[^\W\d_]{2,}$|\.xn--[\w-]+$", hote):
            return ("http://" if local or "." not in hote else "https://") + t
    return RECHERCHE % urllib.parse.quote_plus(t)


def page_accueil():
    liens = "".join('<li><a href="%s">%s</a><small>%s</small></li>' % (html.escape(u, True), html.escape(n), html.escape(u))
                    for n, u in LIENS)
    return ("<!doctype html><meta charset=utf-8><title>Accueil</title><style>body{background:#1a1d23;color:#d7dce5;"
            "font:16px sans-serif;max-width:40em;margin:12vh auto}a{color:#7fb4ff;text-decoration:none}li{list-style:none;"
            "margin:.9em 0}ul{padding:0}small{display:block;color:#8a93a3}</style><h1>Navigateur</h1><ul>%s</ul>" % liens)


class PageNavigateur:
    """The page Navigateur (a part of Fenetre, osmo-ms-pont.py)."""

    def _onglet_navigateur(self):
        self.web = None
        self.web_boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.web_boite.connect("map", self._web_creer)
        return self.web_boite

    def _web_creer(self, *_):
        if self.web is not None or self.web_boite.get_children():
            return
        b = self.web_boite
        try:
            gi.require_version("WebKit2", "4.1")
            from gi.repository import WebKit2
        except (ValueError, ImportError):
            b.pack_start(Gtk.Label(label="Il manque le moteur web : sudo apt install gir1.2-webkit2-4.1",
                                   selectable=True), True, True, 0)
            b.show_all()
            return
        self._WebKit2 = WebKit2
        donnees = os.path.join(GLib.get_user_data_dir(), "osmo-gtk", "web")
        cache = os.path.join(GLib.get_user_cache_dir(), "osmo-gtk", "web")
        os.makedirs(donnees, mode=0o700, exist_ok=True)
        self.web_donnees = WebKit2.WebsiteDataManager(base_data_directory=donnees, base_cache_directory=cache)
        ctx = WebKit2.WebContext.new_with_website_data_manager(self.web_donnees)
        ctx.get_cookie_manager().set_persistent_storage(os.path.join(donnees, "cookies.sqlite"),
                                                        WebKit2.CookiePersistentStorage.SQLITE)
        ctx.connect("download-started", self._web_telecharge)
        self.web_tel = None                     # the phone it goes out by (N), None: no way out
        self._web_sortie(None)                  # closed BEFORE the view exists
        self.web = WebKit2.WebView.new_with_context(ctx)
        reglages = self.web.get_settings()
        for nom in ("enable-webrtc", "enable-dns-prefetching"):     # both would go around the proxy
            if reglages.find_property(nom):
                reglages.set_property(nom, False)

        barre = Gtk.Box(spacing=4)
        self.web_barre = barre

        def bouton(icone, bulle, action):
            x = Gtk.Button.new_from_icon_name(icone, Gtk.IconSize.BUTTON)
            x.set_tooltip_text(bulle)
            x.connect("clicked", lambda *_: action())
            barre.pack_start(x, False, False, 0)
            return x
        self.web_prec = bouton("go-previous-symbolic", "page precedente (Alt+Gauche)", self.web.go_back)
        self.web_suiv = bouton("go-next-symbolic", "page suivante (Alt+Droite)", self.web.go_forward)
        self.web_recharge = bouton("view-refresh-symbolic", "recharger (F5) ; arreter pendant un chargement",
                                   self._web_recharger)
        bouton("go-home-symbolic", "accueil", lambda: self.web_ouvrir(ACCUEIL))
        self.web_adresse = Gtk.Entry(placeholder_text="adresse, ou mots a chercher (Ctrl+L)")
        self.web_adresse.set_input_purpose(Gtk.InputPurpose.URL)
        self.web_adresse.connect("activate", lambda e: self.web_ouvrir(e.get_text()))
        barre.pack_start(self.web_adresse, True, True, 0)
        self.web_choix = Gtk.ComboBoxText()
        self.web_choix.set_tooltip_text("le telephone dont le navigateur prend l adresse IP (son GPRS) ; jamais celle de l ordinateur")
        self.web_choix.connect("changed", self._web_choisi)
        barre.pack_start(self.web_choix, False, False, 0)
        self.web_bt_tel = Gtk.MenuButton(image=Gtk.Image.new_from_icon_name("folder-download-symbolic", Gtk.IconSize.BUTTON))
        self.web_bt_tel.set_tooltip_text("telechargements (Ctrl+J)")
        self.web_bt_tel.set_popover(self._web_panneau())
        barre.pack_start(self.web_bt_tel, False, False, 0)
        b.pack_start(barre, False, False, 0)

        self.web_cherche = Gtk.SearchEntry(placeholder_text="chercher dans la page")
        self.web_cherche.connect("search-changed", self._web_chercher)
        self.web_cherche.connect("activate", lambda *_: self.web.get_find_controller().search_next())
        self.web_cherche.connect("stop-search", lambda *_: self._web_chercher_fin())
        self.web_cherche.set_no_show_all(True)
        b.pack_start(self.web_cherche, False, False, 0)
        # a view asks for no size of its own: without one the page's scroller gives it nothing
        self.web.set_size_request(320, 240)
        b.pack_start(self.web, True, True, 0)
        self.web_etat = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        b.pack_start(self.web_etat, False, False, 0)

        v = self.web
        v.connect("notify::uri", self._web_uri)
        v.connect("notify::title", lambda *_: self.web_etat.set_text(v.get_title() or ""))
        v.connect("notify::estimated-load-progress", self._web_avance)
        v.connect("load-changed", lambda *_: self._web_boutons())
        v.connect("load-failed", self._web_echec)
        v.connect("load-failed-with-tls-errors", self._web_echec_tls)
        v.connect("mouse-target-changed", self._web_survol)
        v.connect("create", self._web_nouvelle)
        v.connect("decide-policy", self._web_decide)
        v.connect("web-process-terminated", lambda *_: self.web_etat.set_text("la page s est arretee : F5 pour la recharger"))
        b.connect("key-press-event", self._web_touche)
        b.show_all()
        self._web_connus = None
        self._web_telephones()
        GLib.timeout_add(3000, self._web_telephones)
        self.web_ouvrir(ACCUEIL)

    # ── the way out: the GPRS of a phone ───────────────────────────────────
    def _web_sortie(self, n):
        """Every load of the engine through the proxy of phone n. n None: a port where nobody
        listens, so that nothing can leave."""
        W = self._WebKit2
        self.web_tel = n
        p = W.NetworkProxySettings.new("socks5://127.0.0.1:%d" % (10800 + n if n else 1), LOCAUX)
        self.web_donnees.set_network_proxy_settings(W.NetworkProxyMode.CUSTOM, p)

    def _web_telephones(self):
        """The list of the phones, kept up to date. A phone that leaves closes the way out: another
        one is never taken in its place without being asked."""
        if not self.web_boite.get_mapped() and self._web_connus is not None:
            return True
        t = telephones()
        if t == self._web_connus:
            return True
        premier = not self._web_connus
        self._web_connus = t
        garde = self.web_tel
        self.web_choix.handler_block_by_func(self._web_choisi)
        self.web_choix.remove_all()
        for n, ip in t:
            self.web_choix.append(str(n), "Telephone %d - %s" % (n, ip))
        if not t:
            self.web_choix.append("", "aucun GPRS")
        self.web_choix.handler_unblock_by_func(self._web_choisi)
        if garde is None and premier and t:
            garde = t[0][0]
        if garde in [n for n, _ in t]:
            self.web_choix.set_active_id(str(garde))
        else:
            self.web_choix.set_active_id("" if not t else None)
            self._web_sortie(None)
        return True

    def _web_choisi(self, c):
        n = c.get_active_id()
        n = int(n) if n else None
        if n != self.web_tel:
            self._web_sortie(n)
            if n:
                self.web_etat.set_text("sortie par le telephone %d (GPRS)" % n)

    # ── the downloads ──────────────────────────────────────────────────────
    def _web_panneau(self):
        self.web_liste = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        vide = Gtk.Label(label="aucun telechargement", margin=16)
        vide.show()
        self.web_liste.set_placeholder(vide)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                max_content_height=360)
        sw.set_size_request(420, 60)
        sw.add(self.web_liste)
        bas = Gtk.Box(spacing=6)
        ouvrir = Gtk.Button(label="Ouvrir le dossier")
        ouvrir.connect("clicked", lambda *_: self._web_xdg(self._web_dossier()))
        vider = Gtk.Button(label="Effacer la liste")
        vider.set_tooltip_text("les lignes terminees ; les fichiers restent")
        vider.connect("clicked", lambda *_: [self.web_liste.remove(x) for x in self.web_liste.get_children() if x.osmo_fini])
        bas.pack_start(ouvrir, True, True, 0)
        bas.pack_start(vider, True, True, 0)
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        b.pack_start(sw, True, True, 0)
        b.pack_start(bas, False, False, 0)
        b.show_all()
        p = Gtk.Popover()
        p.add(b)
        return p

    @staticmethod
    def _web_dossier():
        return GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.expanduser("~")

    @staticmethod
    def _web_xdg(chemin):
        subprocess.Popen(["xdg-open", chemin], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ── what the bar does ──────────────────────────────────────────────────
    def web_ouvrir(self, texte):
        u = adresse(texte)
        if u == ACCUEIL:
            self.web.load_html(page_accueil(), None)
            self.web_adresse.set_text("")
        elif self.web_tel is None and not est_local(u):
            self._web_erreur(u, SANS_GPRS)
        else:
            self.web.load_uri(u)
            self.web.grab_focus()

    def _web_recharger(self):
        if self.web.is_loading():
            self.web.stop_loading()
        elif (self.web.get_uri() or "about:blank") == "about:blank":
            self.web_ouvrir(ACCUEIL)
        else:
            self.web.reload()

    def _web_uri(self, *_):
        u = self.web.get_uri() or ""
        self.web_adresse.set_text("" if u == "about:blank" else u)

    def _web_avance(self, *_):
        p = self.web.get_estimated_load_progress()
        self.web_adresse.set_progress_fraction(0 if p >= 1 else p)

    def _web_boutons(self):
        self.web_prec.set_sensitive(self.web.can_go_back())
        self.web_suiv.set_sensitive(self.web.can_go_forward())
        self.web_recharge.get_image().set_from_icon_name(
            "process-stop-symbolic" if self.web.is_loading() else "view-refresh-symbolic", Gtk.IconSize.BUTTON)
        sur = (self.web.get_uri() or "").startswith("https:")
        self.web_adresse.set_icon_from_icon_name(Gtk.EntryIconPosition.PRIMARY,
                                                 "channel-secure-symbolic" if sur else None)

    # ── what the page asks ─────────────────────────────────────────────────
    def _web_erreur(self, uri, texte):
        self.web.load_alternate_html(
            "<!doctype html><meta charset=utf-8><title>Echec</title><body style='background:#1a1d23;color:#d7dce5;"
            "font:16px sans-serif;margin:12vh auto;max-width:40em'><h2>Page non chargee</h2><p>%s</p><p><code>%s</code></p>"
            % (html.escape(texte), html.escape(uri)), uri, None)
        return True

    def _web_echec(self, _v, _ev, uri, err):
        W = self._WebKit2
        # a stopped load, or one that became a download, is no error
        if err.matches(W.NetworkError.quark(), W.NetworkError.CANCELLED) or \
                err.matches(W.PolicyError.quark(), W.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE):
            return False
        return self._web_erreur(uri, SANS_GPRS if self.web_tel is None and not est_local(uri) else err.message)

    def _web_echec_tls(self, _v, uri, _certificat, _erreurs):
        return self._web_erreur(uri, "Le certificat de ce site n est pas valable : la page n est pas ouverte.")

    def _web_survol(self, _v, cible, _mod):
        self.web_etat.set_text(cible.get_link_uri() if cible.context_is_link() else (self.web.get_title() or ""))

    def _web_decide(self, _v, decision, genre):
        """What the engine cannot show, or what the site sends as a file, is downloaded."""
        if genre != self._WebKit2.PolicyDecisionType.RESPONSE:
            return False
        entetes = decision.get_response().get_http_headers()
        joint = (entetes.get_one("Content-Disposition") or "") if entetes else ""
        if decision.is_mime_type_supported() and not joint.lower().startswith("attachment"):
            return False
        decision.download()
        return True

    def _web_nouvelle(self, _v, action):
        u = action.get_request().get_uri()
        if u and re.match(r"^https?://", u, re.I):
            self.web.load_uri(u)
        return None

    def _web_telecharge(self, _ctx, d):
        """A line in the panel: name, progress, rate, then Annuler or Ouvrir."""
        ligne = Gtk.ListBoxRow(activatable=False)
        ligne.osmo_fini, ligne.osmo_t = False, time.monotonic()
        g = Gtk.Grid(column_spacing=8, row_spacing=2, margin=6)
        nom = Gtk.Label(label=os.path.basename(urllib.parse.urlsplit(d.get_request().get_uri()).path) or "fichier",
                        xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.MIDDLE)
        avance = Gtk.ProgressBar(hexpand=True)
        etat = Gtk.Label(label="en attente", xalign=0)
        bt = Gtk.Button(label="Annuler", valign=Gtk.Align.CENTER)
        g.attach(nom, 0, 0, 1, 1)
        g.attach(avance, 0, 1, 1, 1)
        g.attach(etat, 0, 2, 1, 1)
        g.attach(bt, 1, 0, 1, 3)
        ligne.add(g)
        ligne.show_all()
        self.web_liste.prepend(ligne)
        geste = bt.connect("clicked", lambda *_: d.cancel())

        def destination(x, propose):
            # a free name in the download folder: nothing there is ever overwritten
            base = os.path.basename((propose or "").replace("\\", "/")).lstrip(".") or "fichier"
            racine, ext = os.path.splitext(base)
            dossier, k, c = self._web_dossier(), 1, base
            os.makedirs(dossier, exist_ok=True)
            while os.path.exists(os.path.join(dossier, c)):
                c, k = "%s (%d)%s" % (racine, k, ext), k + 1
            x.osmo_chemin = os.path.join(dossier, c)
            nom.set_text(c)
            nom.set_tooltip_text(x.osmo_chemin)
            x.set_destination(GLib.filename_to_uri(x.osmo_chemin, None))
            return True

        def recu(x, _n):
            r, dt = x.get_received_data_length(), max(time.monotonic() - ligne.osmo_t, 0.1)
            total = x.get_response().get_content_length() if x.get_response() else 0
            if total:
                avance.set_fraction(min(1.0, r / total))
            else:
                avance.pulse()
            etat.set_text("%s%s - %s/s" % (taille(r), " sur " + taille(total) if total else "", taille(r / dt)))

        def rate(x, err):
            ligne.osmo_fini = x.osmo_rate = True
            avance.hide()
            etat.set_text("annule" if err.matches(self._WebKit2.DownloadError.quark(),
                                                  self._WebKit2.DownloadError.CANCELLED_BY_USER) else "rate : " + err.message)
            bt.hide()

        def fini(x):
            if x.osmo_rate:
                return
            ligne.osmo_fini = True
            avance.hide()
            etat.set_text("termine - %s" % taille(x.get_received_data_length()))
            bt.disconnect(geste)
            bt.set_label("Ouvrir")
            bt.connect("clicked", lambda *_: self._web_xdg(x.osmo_chemin))
            self.web_etat.set_text("telecharge : %s" % nom.get_text())
        d.osmo_rate = False
        for signal, f in (("decide-destination", destination), ("received-data", recu), ("failed", rate), ("finished", fini)):
            d.connect(signal, f)
        self.web_bt_tel.get_popover().popup()

    # ── keys, text search ──────────────────────────────────────────────────
    def _web_chercher(self, *_):
        t, f = self.web_cherche.get_text(), self.web.get_find_controller()
        if t:
            o = self._WebKit2.FindOptions
            f.search(t, o.CASE_INSENSITIVE | o.WRAP_AROUND, 1000)
        else:
            f.search_finish()

    def _web_chercher_fin(self):
        self.web.get_find_controller().search_finish()
        self.web_cherche.hide()
        self.web.grab_focus()

    def _web_touche(self, _w, ev):
        ctrl, alt = ev.state & Gdk.ModifierType.CONTROL_MASK, ev.state & Gdk.ModifierType.MOD1_MASK
        k = Gdk.keyval_name(ev.keyval)
        if ctrl and k in ("l", "L"):
            self.web_adresse.grab_focus()
        elif ctrl and k in ("j", "J"):
            self.web_bt_tel.get_popover().popup()
        elif ctrl and k in ("f", "F"):
            self.web_cherche.show()
            self.web_cherche.grab_focus()
        elif ctrl and k in ("plus", "equal", "KP_Add"):
            self.web.set_zoom_level(min(4.0, self.web.get_zoom_level() * 1.1))
        elif ctrl and k in ("minus", "KP_Subtract"):
            self.web.set_zoom_level(max(0.3, self.web.get_zoom_level() / 1.1))
        elif ctrl and k in ("0", "KP_0"):
            self.web.set_zoom_level(1.0)
        elif k == "F5" or (ctrl and k in ("r", "R")):
            self._web_recharger()
        elif alt and k == "Left":
            self.web.go_back()
        elif alt and k == "Right":
            self.web.go_forward()
        else:
            return False
        return True
