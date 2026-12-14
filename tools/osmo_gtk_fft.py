#!/usr/bin/env python3
"""The page « Spectres » of osmo-gtk: the air of the bench as gr-gsm receives it.

[2026-12-14] The spectra are those of THE RADIO OF THE INTERFACE (rtl_tcp 127.0.0.1:1234, what the
command « grgsm » gives to grgsm_capture / grgsm_livemon): the downlink carrier of the cell and
its uplink carrier, read by osmo_moteur.Spectres (one more client of the radio, 1 MS/s, Welch PSD).
Two views and nothing else: the curve, or the curve and its waterfall (palette turbo).
The web console (osmo-egprs-web) that computed them from the IQ FIFOs of the bridge is gone.
Nothing is read while the page is hidden.
"""
import threading

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402
import osmo_gtk_style as style  # noqa: E402  (the light mode: style.tr)
import osmo_moteur as moteur  # noqa: E402

PERIODE_MS = 200
LIGNES = 220            # height of a waterfall, in spectra
DYNAMIQUE = 80.0        # dB shown under the top of the scale
HAUT_DB = 40.0          # the top of the scale, unless a carrier is stronger


class Spectre(Gtk.DrawingArea):
    """One source: the curve on top, the waterfall under it."""

    def __init__(self, titre, cascade=False):
        super().__init__()
        self.cascade = cascade              # the waterfall under the curve
        self.titre, self.note = titre, "en attente"
        self.psd, self.bas, self.haut = None, 0.0, 1.0
        self.rate, self.arfcn = None, None
        self.eau, self.eau_w = None, 0
        self.set_size_request(320, 300)
        self.connect("draw", self._dessiner)

    def vider(self):
        self.psd, self.eau = None, None
        self.queue_draw()

    def poser(self, psd, bas, haut, pal, rate=None, arfcn=None, note=""):
        """A new spectrum (dB per bin), shown between `bas` and `haut` dB."""
        self.psd, self.bas, self.haut, self.note = psd, bas, haut, note
        self.rate, self.arfcn = rate or self.rate, arfcn or self.arfcn
        n = len(psd)
        if self.eau is None or self.eau_w != n:
            self.eau = cairo.ImageSurface(cairo.FORMAT_RGB24, n, LIGNES)
            self.eau_w = n
        d, pas = self.eau.get_data(), self.eau.get_stride()
        d[pas:] = bytes(d[:pas * (LIGNES - 1)])          # the newest line on top
        e = (haut - bas) or 1.0
        ligne = bytearray(pas)
        for x, v in enumerate(psd):
            r, g, b = pal[max(0, min(255, int(255 * (v - bas) / e)))]
            ligne[4 * x:4 * x + 3] = bytes((b, g, r))
        d[:pas] = bytes(ligne)
        self.eau.mark_dirty()
        self.queue_draw()

    def _dessiner(self, _w, cr):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        cr.set_source_rgb(*style.tr((0.07, 0.08, 0.10)))
        cr.paint()
        hc = int(h * 0.42) if self.cascade else h - 4      # the curve (alone: the whole panel)
        cr.set_source_rgb(*style.tr((0.2, 0.22, 0.26)))
        cr.set_line_width(1)
        for i in range(1, 4):
            cr.move_to(0, hc * i / 4 + 0.5)
            cr.line_to(w, hc * i / 4 + 0.5)
        cr.move_to(w / 2 + 0.5, 0)
        cr.line_to(w / 2 + 0.5, hc)
        cr.stroke()
        if self.psd:
            n, e = len(self.psd), (self.haut - self.bas) or 1.0
            cr.set_source_rgb(*style.tr((0.35, 0.85, 1.0)))
            cr.set_line_width(1.2)
            for x in range(w):
                a, b = x * n // w, max(x * n // w + 1, (x + 1) * n // w)
                v = max(self.psd[a:b])
                y = hc - 2 - (hc - 18) * max(0.0, min(1.0, (v - self.bas) / e))
                cr.line_to(x, y)
            cr.stroke()
        if self.psd and self.cascade:
            cr.save()
            cr.translate(0, hc + 2)
            cr.scale(w / self.eau_w, (h - hc - 2) / LIGNES)
            cr.set_source_surface(self.eau, 0, 0)
            cr.get_source().set_filter(cairo.FILTER_BILINEAR)
            cr.paint()
            cr.restore()
        cr.set_source_rgb(*style.tr((0.92, 0.92, 0.95)))
        cr.set_font_size(12)
        cr.move_to(6, 14)
        cr.show_text(self.titre)
        cr.set_source_rgb(*style.tr((0.65, 0.68, 0.72)))
        cr.set_font_size(10.5)
        bas = []
        if self.arfcn:
            bas.append("ARFCN %s" % self.arfcn)
        if getattr(self, "mhz", None):
            bas.append("%.1f MHz" % self.mhz)
        if self.rate:
            bas.append("± %.0f kHz" % (self.rate / 2e3))
        if self.psd:
            bas.append("%.0f a %.0f dB" % (self.bas, self.haut))
        if self.note:
            bas.append(self.note)
        cr.move_to(6, 28)
        cr.show_text("  ·  ".join(bas))


class PageFft(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.set_border_width(8)
        self.actif, self.occupe, self.minuterie = False, False, None
        self.moteur = None
        self.pal = moteur.palette_turbo()

        barre = Gtk.Box(spacing=8)
        self.pack_start(barre, False, False, 0)
        self.b_cascade = Gtk.ToggleButton(label="Waterfall")
        self.b_cascade.set_tooltip_text("sous chaque spectre, son waterfall (palette turbo) : le temps descend, la ligne du haut est la plus recente")
        self.b_cascade.connect("toggled", self._cascade)
        barre.pack_start(self.b_cascade, False, False, 0)
        self.l_etat = Gtk.Label(xalign=1)
        self.l_etat.get_style_context().add_class("dim-label")
        barre.pack_end(self.l_etat, True, True, 0)

        self.vues = {"dl": Spectre("Descendant : ce que la BTS emet"), "ul": Spectre("Montant : ce que les telephones emettent")}
        grille = Gtk.Box(spacing=8, homogeneous=True)
        for k in ("dl", "ul"):
            grille.pack_start(self.vues[k], True, True, 0)
        self.pack_start(grille, True, True, 0)
        self.connect("unmap", lambda *_: self.deconnecter())

    def _cascade(self, b):
        for v in self.vues.values():
            v.cascade = b.get_active()
            v.queue_draw()

    # ── life of the page ────────────────────────────────────────────────────
    def connecter(self, *_):
        self.actif = True
        if self.moteur is None:
            try:
                self.moteur = moteur.spectres()
            except ImportError:
                self.l_etat.set_text("numpy manque : sudo apt install python3-numpy")
                return
        if self.minuterie is None:
            self.minuterie = GLib.timeout_add(PERIODE_MS, self._tic)

    def deconnecter(self):
        self.actif = False
        if self.moteur:
            self.moteur.fermer()            # leaves the radio: nothing is modulated for a hidden page
        if self.minuterie is not None:
            GLib.source_remove(self.minuterie)
            self.minuterie = None

    def _tic(self):
        if not self.actif:
            self.minuterie = None
            return False
        if self.occupe:
            return True
        self.occupe = True

        def fil():
            res = {}
            for k in self.vues:             # whatever happens the answer comes back: `occupe` stuck = a frozen page
                try:
                    res[k] = self.moteur.psd(k)
                except Exception as e:      # noqa: BLE001
                    res[k] = {"error": "spectre : %s" % e}
            GLib.idle_add(self._psd_recues, res)
        threading.Thread(target=fil, daemon=True).start()
        return True

    def _psd_recues(self, res):
        self.occupe = False
        vivants = 0
        for k, j in res.items():
            v, psd = self.vues[k], j.get("psd")
            if not psd:
                v.psd = None                # no signal: no curve - an old one left there looks alive
                v.note = (j.get("error") or "pas de signal")[:110]
                v.queue_draw()
                continue
            vivants += 1
            v.mhz = j.get("mhz")
            # a fixed scale, the same for both carriers: a silent uplink lies at the bottom instead of
            # being stretched to the top as if it were a signal (the top only rises for a stronger one)
            haut = max(HAUT_DB, 10.0 * -(-max(psd) // 10))
            v.poser(psd, haut - DYNAMIQUE, haut, self.pal, j.get("rate"), j.get("arfcn"), "")
        self.l_etat.set_text("%d porteuse(s) sur 2  ·  la radio de l interface (rtl_tcp 127.0.0.1:%d), celle que grgsm ecoute"
                             % (vivants, moteur.RADIO_PORT))
        return False
