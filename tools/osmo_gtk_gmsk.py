# osmo_gtk_gmsk.py - the air drawn by the window: training sequences, GMSK, the simulated receiver.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import math
import numpy as np


# ── GSM: training sequences (3GPP TS 45.002 5.2) ─────────────────────────────
TSC = [
    "00100101110000100010010111", "00101101110111100010110111",
    "01000011101110100100001110", "01000111101101000100011110",
    "00011010111001000001101011", "01001110101100000100111010",
    "10100111110110001010011111", "11101111000100101110111100",
]


SB_TRAIN = "1011100101100010000001000000111100101101010001010111011000011011"


AB_TRAIN = "01001011011111111001100110101010001111000"


TSC_B = [bytes(int(c) for c in t) for t in TSC]


SB_B = bytes(int(c) for c in SB_TRAIN)


AB_B = bytes(int(c) for c in AB_TRAIN)


def classer(bits):
    """(type, tsc, first bit of the training, its length): FB, SB, NB, AB, ?"""
    if not any(bits[3:145]):
        return "FB", None, 0, 0
    if bits[42:106] == SB_B:
        return "SB", None, 42, 64
    t = bits[61:87]
    for i, ref in enumerate(TSC_B):
        if t == ref:
            return "NB", i, 61, 26
    if bits[8:49] == AB_B:
        return "AB", None, 8, 41
    return "?", None, 0, 0


# ── the modulator of the BSP (qosmo calypso_gmsk.c) ──────────────────────────
OS = 8


_K = 2.0 * math.pi * 0.3 / math.sqrt(math.log(2.0))


_Q = lambda x: 0.5 * math.erfc(x / math.sqrt(2.0))  # noqa: E731


_TG = np.arange(3 * OS) / OS - 1.5 + 0.5 / OS


_G = np.array([_Q(_K * (t - 0.5)) - _Q(_K * (t + 0.5)) for t in _TG])


_G /= _G.sum()


def moduler(bits):
    """(1 sample/symbol at instant 0.5 as the BSP, oversampled trajectory)"""
    b = np.frombuffer(bits, dtype=np.uint8) & 1
    prev = np.concatenate(([1], b[:-1]))
    a = 1.0 - 2.0 * (b ^ prev)
    x = np.zeros(len(b) * OS)
    x[::OS] = a
    ph = (np.pi / 2) * np.cumsum(np.convolve(x, _G))
    w = np.exp(1j * ph)
    m = (np.arange(len(b)) + 2) * OS - 1
    return w[m], w[OS:OS + len(b) * OS]


def elargir(s, a=0.3):
    y = s.copy()
    y[1:] += a * s[:-1]
    y[:-1] += a * s[1:]
    return y / (1 + 2 * a)


# Derotation: the BSP samples symbol k at t = k + 0.5 (index (k+2)*OS-1 of the
# trajectory), where the GMSK phase is pi/2 (k+1) away from a +-1 point.
ROT = np.exp(-1j * np.pi / 2 * (np.arange(148) + 1))


ROT_OS = np.exp(-1j * np.pi / 2 * (np.arange(148 * OS) + 1) / OS)


def recevoir(bits, snr_db, rng):
    """Model + receiver of one burst -> dict, or None for an FB / unknown burst."""
    typ, tsc, t0, tl = classer(bits)
    s1, w = moduler(bits)
    s1 = elargir(s1)
    if snr_db is not None:
        sig = 10 ** (-snr_db / 20.0) / math.sqrt(2)
        s1 = s1 + sig * (rng.standard_normal(148) + 1j * rng.standard_normal(148))
        w = w + sig * (rng.standard_normal(w.size) + 1j * rng.standard_normal(w.size)) * 0.6
    d = s1 * ROT
    out = {"type": typ, "tsc": tsc, "t0": t0, "tl": tl, "iq": s1, "os": w * ROT_OS[:w.size]}
    if tl == 0:
        return out
    ref, _ = moduler(bits)                       # what the receiver knows: the training bits
    ref = elargir(ref) * ROT
    r = ref[t0:t0 + tl]
    y = d[t0:t0 + tl]
    h = np.vdot(r, y) / np.vdot(r, r)
    if abs(h) < 1e-9:
        return out
    z = d / h
    err = z[t0:t0 + tl] - r
    p_err = float(np.mean(np.abs(err) ** 2))
    out["const"] = z
    out["snr"] = 10 * math.log10(float(np.mean(np.abs(r) ** 2)) / p_err) if p_err > 1e-12 else 99.0
    out["evm"] = 100.0 * math.sqrt(p_err / float(np.mean(np.abs(r) ** 2)))
    lags = range(-6, 7)
    out["corr"] = [abs(np.vdot(r, d[t0 + l:t0 + l + tl])) / tl if 0 <= t0 + l and t0 + l + tl <= 148 else 0.0
                   for l in lags]
    return out
