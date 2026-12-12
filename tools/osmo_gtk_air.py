# osmo_gtk_air.py - the air of the bench: its bursts (Air), colours, the drawings of the page Air.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import collections
import math
import numpy as np
import random
import socket
import struct
import sys
import threading
import time

from osmo_gtk_banc import PORT  # noqa: E402
from osmo_gtk_gmsk import AB_B, OS, SB_B, TSC_B, classer  # noqa: E402
import osmo_gtk_style as style  # noqa: E402


# VTY shortcuts PER DAEMON: a command only exists on the daemon that defines
# it ("show bts" on the BSC and the BTS, "show cs7 ..." on what speaks SS7,
# "show subscribers all" on the HLR...). Every one below is in that daemon's
# own "list". "{ms}" is replaced by the name of the mobile's first MS.
RACCOURCIS_CORE = {
    "HLR": ["show subscribers all", "show subscribers last-seen", "show gsup-connections", "show runtime"],
    "MSC": ["show subscriber cache", "show connection", "show bsc", "show cs7 instance 0 asp",
            "show sms-queue", "show runtime"],
    "BSC": ["show bts", "show bts brief", "show trx", "show lchan summary", "show cs7 instance 0 asp",
            "show mscs", "show runtime"],
    "STP": ["show cs7 instance 0 asp", "show cs7 instance 0 as all", "show cs7 instance 0 route",
            "show cs7 instance 0 users", "show runtime"],
    "MGW": ["show mgcp", "show mgcp active", "show stats", "show runtime"],
    "SGSN": ["show mm-context all", "show pdp-context all", "show ns entities", "show bssgp", "show runtime"],
    "GGSN": ["show ggsn", "show stats", "show runtime"],
    "PCU": ["show bts statistics", "show bts pdch", "show ms all", "show tbf all", "show runtime"],
    "BTS": ["show bts", "show trx", "show lchan summary", "show transceiver", "show phy", "show runtime"],
    "SIP": ["show calls", "show calls summary", "show mncc-connection", "show runtime"],
}


RACCOURCIS_DEFAUT = ["show version", "show runtime", "show stats"]


CADENCE_RAPIDE_MS = 30          # "30 img/s" (the timer's period; the drawing takes the rest of the 33 ms)


CADENCE_LENTE_MS = 100          # "lent": 10 images/s, the former rate


OEIL_PAR_IMAGE = 2              # eye diagram: bursts added to the layer per image, at most


OEIL_FONDU = 0.08               # ...and how much each one fades the older traces


IQ_HZ = 10                      # the I/Q plot (one burst) is renewed at most 10 times a second


RAFALES_PAR_S = 120             # bursts demodulated per second, at most, whatever the rate


RACCOURCIS_MOBILE = ["show ms", "show subscriber {ms}", "show cell {ms}", "show neighbour-cells {ms}",
                     "show support {ms}", "show ba {ms}"]


class Air:
    def __init__(self):
        self.lock = threading.Lock()
        self.file = {"DL": collections.deque(maxlen=64), "UL": collections.deque(maxlen=64)}
        self.grille = {"DL": {}, "UL": {}}
        self.compte = {"DL": 0, "UL": 0}
        self.dernier = {"DL": None, "UL": None}

    def recu(self, data):
        if len(data) < 8 + 148:
            return
        tn = data[0] & 7
        fn = struct.unpack(">L", data[1:5])[0]
        sens = "UL" if data[6] == 0xA5 else "DL"
        bits = bytes(b & 1 for b in data[8:8 + 148])
        typ, tsc, _, _ = classer(bits)
        with self.lock:
            self.grille[sens][(tn, fn % 51)] = (typ, tsc, time.monotonic())
            self.compte[sens] += 1
            self.dernier[sens] = (fn, tn, data[5])
            self.file[sens].append((fn, tn, bits))

    def ecouter(self):
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sk.bind(("127.0.0.1", PORT))
        except OSError as e:
            print("[osmo-ms-pont] udp/%d : %s" % (PORT, e), file=sys.stderr)
            return
        while True:
            data, _ = sk.recvfrom(512)
            self.recu(data)

    def demo(self):
        """Random bursts as a BCCH carrier: FB/SB on TS0, NB TSC 7 elsewhere, RACH on UL."""
        fn = 0
        while True:
            for tn in range(8):
                m = fn % 51
                if tn == 0 and m % 10 == 0 and m != 50:
                    bits = bytes(148)
                elif tn == 0 and m % 10 == 1:
                    b = [random.getrandbits(1) for _ in range(148)]
                    b[42:106] = SB_B
                    bits = bytes(b)
                else:
                    b = [random.getrandbits(1) for _ in range(148)]
                    b[61:87] = TSC_B[7 if tn else 0]
                    bits = bytes(b)
                self.recu(bytes([tn]) + struct.pack(">L", fn) + bytes([60, 0, 0]) + bits)
                if tn == 2 and fn % 4 == 0:
                    b = [0] * 148
                    b[8:49] = AB_B
                    for i in range(49, 85):
                        b[i] = random.getrandbits(1)
                    self.recu(bytes([tn]) + struct.pack(">L", fn) + bytes([0, 0xA5, 0]) + bytes(b))
                elif tn == 2:
                    b = [random.getrandbits(1) for _ in range(148)]
                    b[61:87] = TSC_B[7]
                    self.recu(bytes([tn]) + struct.pack(">L", fn) + bytes([0, 0xA5, 0]) + bytes(b))
            fn = (fn + 1) % 2715648
            time.sleep(0.004615)


# ── drawing ──────────────────────────────────────────────────────────────────
FOND = style.rgb(style.FOND_INSTRUMENT)   # the one dark surface of the window (osmo_gtk_style.py)


GRILLE = style.rgb(style.TRAIT)


# the colours of the plots, through style.tr (the light mode darkens these inks for a white surface)
TEXTE = style.tr((0.51, 0.58, 0.59))


AMBRE = style.tr((1.0, 0.69, 0.0))


COUL = {k: style.tr(v) for k, v in {"FB": (1.0, 0.84, 0.37), "SB": (0.31, 0.88, 0.83), "AB": (1.0, 0.33, 0.33),
                                    "?": (0.36, 0.32, 0.19)}.items()}


COUL_TSC = [style.tr(c) for c in ((0.31, 0.98, 0.48), (0.41, 1.0, 0.58), (0.34, 0.65, 1.0), (0.49, 0.75, 1.0),
                                  (1.0, 0.47, 0.78), (1.0, 0.57, 0.87), (0.5, 0.95, 0.9), (0.75, 1.0, 0.35))]


def couleur(typ, tsc):
    return COUL_TSC[tsc] if typ == "NB" and tsc is not None else COUL.get(typ, COUL["?"])


def cadre(cr, w, h, titre):
    cr.set_source_rgb(*FOND)
    cr.paint()
    cr.set_source_rgb(*GRILLE)
    cr.set_line_width(1)
    cr.rectangle(0.5, 0.5, w - 1, h - 1)
    cr.stroke()
    cr.set_source_rgb(*AMBRE)
    cr.select_font_face("Ubuntu Mono")
    cr.set_font_size(13)
    cr.move_to(8, 16)
    cr.show_text(titre)


class PageAir:
    """The page Air: constellation, eye, I/Q, correlation, TDMA grid (a part of Fenetre, osmo-ms-pont.py)."""

    # ── plots ──────────────────────────────────────────────────────────────
    def dessin_const(self, cr, w, h):
        cadre(cr, w, h, "constellation (derotee, / canal estime) - %s" % self.sens)
        c = min(w, h - 24) / 2 - 12
        cx, cy = w / 2, 24 + (h - 24) / 2
        e = c / 1.6
        cr.set_source_rgb(*GRILLE)
        cr.move_to(cx - c, cy); cr.line_to(cx + c, cy)
        cr.move_to(cx, cy - c); cr.line_to(cx, cy + c)
        cr.stroke()
        for x in (-1, 1):
            cr.arc(cx + x * e, cy, 3, 0, 2 * math.pi)
            cr.stroke()
        n = len(self.points)
        W, H = int(w), int(h)
        if not n or W < 8 or H < 8:
            return
        # 3500 points: written into ONE image with numpy (a rectangle + a fill
        # per point from Python is 20 ms). 2x2 pixels each, the newest brightest,
        # written last (so it wins where points overlap).
        import cairo
        pts = np.fromiter(self.points, complex, n)
        x = np.rint(cx + pts.real * e).astype(np.intp)
        y = np.rint(cy - pts.imag * e).astype(np.intp)
        ok = (x >= 1) & (x < W) & (y >= 1) & (y < H)
        a = (0.15 + 0.85 * np.arange(n) / max(1, n))[:, None]
        coul = np.where((pts.real >= 0)[:, None], style.tr((0.48, 0.98, 0.31)), style.tr((1.0, 0.65, 0.34)))    # B, G, R
        px = np.empty((n, 4), np.uint8)
        px[:, :3] = coul * a * 255                                    # premultiplied
        px[:, 3:] = a * 255
        img = np.zeros((H, W, 4), np.uint8)
        x, y, px = x[ok], y[ok], px[ok]
        for dx in (-1, 0):
            for dy in (-1, 0):
                img[y + dy, x + dx] = px
        surf = cairo.ImageSurface.create_for_data(img, cairo.FORMAT_ARGB32, W, H, W * 4)
        cr.set_source_surface(surf, 0, 0)
        cr.paint()
        surf.finish()

    def dessin_oeil(self, cr, w, h):
        cadre(cr, w, h, "diagramme de l'oeil (I, 2 symboles)")
        x0, y0, ww, hh = 10, 26, w - 20, h - 36
        cr.set_source_rgb(*GRILLE)
        cr.move_to(x0, y0 + hh / 2); cr.line_to(x0 + ww, y0 + hh / 2)
        cr.move_to(x0 + ww / 2, y0); cr.line_to(x0 + ww / 2, y0 + hh)
        cr.stroke()
        # A PHOSPHOR LAYER. Redrawing the 30 bursts kept (146 traces of 17
        # points each) at every image costs 0.6 s: the traces are drawn ONCE,
        # into a layer that stays, and each new burst fades the older ones a
        # little - as on an oscilloscope. An image then costs one paint, plus
        # the bursts that arrived since the last one.
        import cairo
        W, H = int(w), int(h)
        if W < 8 or H < 8:
            return
        vus = getattr(self, "yeux_n", len(self.yeux))
        c = getattr(self, "_oeil", None)
        if c is None or c["taille"] != (W, H):
            c = self._oeil = {"taille": (W, H), "surf": cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H), "vus": vus}
            nouveaux = list(self.yeux)                    # new size: everything again, once
        else:
            k = min(vus - c["vus"], len(self.yeux), OEIL_PAR_IMAGE)
            nouveaux = list(self.yeux)[-k:] if k > 0 else []
            c["vus"] = vus
        if nouveaux:
            L = 2 * OS
            lc = cairo.Context(c["surf"])
            lc.set_line_width(1)
            xs = [x0 + ww * j / L for j in range(L + 1)]
            for v in nouveaux:
                lc.set_operator(cairo.OPERATOR_DEST_OUT)
                lc.set_source_rgba(*style.tr((0, 0, 0, OEIL_FONDU)))
                lc.paint()
                lc.set_operator(cairo.OPERATOR_OVER)
                lc.set_source_rgba(*style.tr((1.0, 0.69, 0.0, 0.18)))
                ys = (y0 + hh / 2 - np.asarray(v) * hh * 0.45).tolist()
                debuts = list(range(OS // 2, len(ys) - L, 2 * OS))       # one symbol out of two
                # 6 strokes per burst: the traces of one stroke do not add up
                # where they cross, those of different strokes do
                for g in range(6):
                    for k in debuts[g::6]:
                        lc.move_to(xs[0], ys[k])
                        for j in range(1, L + 1):
                            lc.line_to(xs[j], ys[k + j])
                    lc.stroke()
        cr.set_source_surface(c["surf"], 0, 0)
        cr.paint()

    def dessin_iq(self, cr, w, h):
        """The two directions at once, both from the MIDDLE line: the MS (uplink)
        above, drawn upwards, the BTS (downlink) below, drawn downwards (mirror).
        A sample in [-1, 1] becomes a height in [0, 1] of its half: -1 on the middle
        line, +1 at the edge. Training sequence shaded in each half.
        ONE burst per direction is shown: it is drawn into a layer, renewed at most
        IQ_HZ times a second (nobody reads 30 different bursts a second, and 4700
        line segments per image is what the plot costs)."""
        import cairo
        W, H = int(w), int(h)
        if W < 8 or H < 8:
            return
        t = time.monotonic()
        c = getattr(self, "_iq", None)
        if c is None or c["taille"] != (W, H) or t - c["t"] >= 1.0 / IQ_HZ:
            if c is None or c["taille"] != (W, H):
                c = self._iq = {"taille": (W, H), "surf": cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)}
            c["t"] = t
            self._dessin_iq(cairo.Context(c["surf"]), w, h)
        cr.set_source_surface(c["surf"], 0, 0)
        cr.paint()

    def _dessin_iq(self, cr, w, h):
        cadre(cr, w, h, "I/Q des rafales (8 ech./symbole) : MS en haut, BTS en bas, depuis le milieu")
        x0, y0, ww, hh = 10, 26, w - 20, h - 36
        mid = y0 + hh / 2
        demi = hh / 2 - 4
        cr.set_source_rgba(*style.tr((1, 1, 1, 0.35)))
        cr.set_line_width(1)
        cr.move_to(x0, mid)
        cr.line_to(x0 + ww, mid)
        cr.stroke()
        cr.set_font_size(11)
        for sens, haut, nom in (("UL", True, "MS (montant)"), ("DL", False, "BTS (descendant)")):
            d = getattr(self, "iq_sens", {}).get(sens)
            sgn = -1 if haut else 1
            ty = y0 + 14 if haut else y0 + hh - 4
            cr.set_source_rgb(*style.tr((0.85, 0.85, 0.85)))
            cr.move_to(x0 + 4, ty)
            cr.show_text(nom + ("" if not d else "   fn %d tn %d %s" % (d["fn"], d["tn"], d["type"])))
            if not d:
                continue
            if d["tl"]:
                cr.set_source_rgba(*style.tr((1.0, 0.69, 0.0, 0.12)))
                cr.rectangle(x0 + ww * d["t0"] / 148, mid if not haut else mid - demi, ww * d["tl"] / 148, demi)
                cr.fill()
            v = d["os"]
            m = max(1e-9, float(np.max(np.abs(np.concatenate((v.real, v.imag))))))
            n = len(v)
            pas = max(1, n // max(1, int(ww)))           # no more points than pixels
            xs = (x0 + ww * np.arange(0, n, pas) / n).tolist()
            for comp, col in ((v.real, style.tr((0.31, 0.98, 0.48))), (v.imag, style.tr((0.34, 0.65, 1.0)))):
                cr.set_source_rgb(*col)
                cr.set_line_width(1.2)
                ys = (mid + sgn * demi * 0.95 * (comp[::pas] / m + 1) / 2).tolist()
                cr.move_to(xs[0], ys[0])
                for X, Y in zip(xs[1:], ys[1:]):
                    cr.line_to(X, Y)
                cr.stroke()

    def dessin_corr(self, cr, w, h):
        cadre(cr, w, h, "correlation sequence d'apprentissage (TOA)")
        d = self.dernier
        if not d or "corr" not in d:
            return
        c = d["corr"]
        x0, y0, ww, hh = 14, 26, w - 28, h - 46
        m = max(c) or 1
        bw = ww / len(c)
        for i, v in enumerate(c):
            cr.set_source_rgb(*(AMBRE if v == m else (0.36, 0.32, 0.19)))
            cr.rectangle(x0 + i * bw + 2, y0 + hh * (1 - v / m), bw - 4, hh * v / m)
            cr.fill()
            cr.set_source_rgb(*TEXTE)
            cr.set_font_size(10)
            cr.move_to(x0 + i * bw + bw / 2 - 5, y0 + hh + 14)
            cr.show_text("%+d" % (i - 6))
        cr.set_source_rgb(*AMBRE)
        cr.set_font_size(12)
        cr.move_to(w - 110, 34)
        cr.show_text("TOA %+d symb." % (c.index(m) - 6))

    def dessin_grille(self, cr, w, h):
        cadre(cr, w, h, "TDMA %s : 8 timeslots x 51 trames   FB jaune  SB cyan  NB couleur du TSC  AB rouge" % self.sens)
        x0, y0 = 40, 26
        cw, ch = (w - x0 - 10) / 51, (h - y0 - 8) / 8
        now = time.monotonic()
        with self.air.lock:
            gr = dict(self.air.grille[self.sens])
        cr.set_font_size(10)
        par_couleur = {}                 # one fill per colour, not one per cell
        for tn in range(8):
            cr.set_source_rgb(*TEXTE)
            cr.move_to(8, y0 + tn * ch + ch * 0.7)
            cr.show_text("TS%d" % tn)
            for m in range(51):
                e = gr.get((tn, m))
                coul = couleur(e[0], e[1]) if e and now - e[2] < 2.0 else style.tr((0.05, 0.22, 0.26))
                par_couleur.setdefault(coul, []).append((x0 + m * cw + 1, y0 + tn * ch + 1))
        for coul, cases in par_couleur.items():
            cr.set_source_rgb(*coul)
            for X, Y in cases:
                cr.rectangle(X, Y, cw - 2, ch - 2)
            cr.fill()
