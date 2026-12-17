#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""osmo-bienvenue - SMS d'accueil et petit service pour le reseau c54x.org.

Deux roles, en un seul demon (stdlib uniquement) :

  1. ACCUEIL. On suit le journal de l'osmo-msc. Quand un abonne s'attache
     (nouvelle entree VLR : « vlr.c:... New subscr, IMSI: »), on lui envoie
     UNE fois - au plus une fois par 6 h et par IMSI - un petit SMS « mini
     README » du reseau, decoupe en quelques SMS <=160 caracteres (numerotes
     1/n), en clair, sans accents (le chemin MT passe par proto-smsc-sendmt,
     GSM 7 bits : on reste sur l'ASCII pour ne rien abimer).

  2. SERVICE. On suit le journal des SMS MO (proto-smsc-daemon,
     /var/log/osmocom/mo-sms-op1.log). Tout SMS MO est journalise la, quelle
     que soit sa destination, car l'osmo-msc tourne en « sms-over-gsup » : on
     lit donc le TPDU (SM-RP-UI), et si la destination est le NUMERO DE SERVICE
     (1000 par defaut) on repond a l'expediteur :
         « 1 » / « aide » / « menu »  -> le menu
         « 2 »                        -> les regles
         « 3 »                        -> son numero / son IMSI
         (autre)                      -> le menu
     Aucune modification de la config osmo-msc n'est necessaire : le SMS vers
     1000 est deja journalise par proto-smsc-daemon (il est juste non route).

Envoi MT (texte ET binaire) : on fabrique le TPDU SMS-DELIVER et on le passe,
en hexa, a proto-smsc-sendmt (meme chemin que send-mt-sms.sh). Le MSISDN de
destination est resolu en IMSI via la base du HLR (lecture seule).

CLI :
    osmo-bienvenue                       # demon (accueil + service)
    osmo-bienvenue --welcome  <msisdn>   # envoie le SMS d'accueil (test)
    osmo-bienvenue --texte    <msisdn> <texte>
    osmo-bienvenue --binaire  <msisdn> <hex> [--port N] [--src-port N]

Ne journalise jamais de secret (jamais de Ki ; l'IMSI de l'abonne lui est
propre et peut figurer dans SON SMS, mais on ne logge pas les cles).
"""

import argparse
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

# ── Reglages ────────────────────────────────────────────────────────────────
MSC_LOG      = os.environ.get("OSMO_BIENVENUE_MSC_LOG", "/var/log/osmocom/osmo-msc.log")
MO_LOG       = os.environ.get("OSMO_BIENVENUE_MO_LOG",  "/var/log/osmocom/mo-sms-op1.log")
HLR_DB       = os.environ.get("OSMO_BIENVENUE_HLR_DB",  "/var/lib/osmocom/hlr.db")
LOG_FILE     = os.environ.get("OSMO_BIENVENUE_LOG",     "/var/log/osmocom/osmo-bienvenue.log")
STATE_DIR    = os.environ.get("OSMO_BIENVENUE_STATE",   "/var/lib/osmo-bienvenue")
SENDMT_SOCK  = os.environ.get("OSMO_BIENVENUE_SOCK",    "/tmp/sendmt_socket")
SENDMT_BIN   = "proto-smsc-sendmt"
NOTIFY_PY    = "/etc/osmocom/sms_notify.py"

SC_ADDRESS     = os.environ.get("OSMO_BIENVENUE_SC",      "19990011444")   # adresse du SMSC
SERVICE_NUMBER = os.environ.get("OSMO_BIENVENUE_SERVICE", "1000")          # numero du service
ADMIN_NUMBER   = os.environ.get("OSMO_BIENVENUE_ADMIN",   "100101")        # support admin
ECHO_NUMBER    = "600"

WELCOME_DEDUP_S = 6 * 3600     # au plus un accueil / 6 h / IMSI
WELCOME_DELAY_S = 10           # on laisse la LU + le chiffrement se terminer
POLL_S          = 1.0

# ── Journalisation ────────────────────────────────────────────────────────────
_log_lock = threading.Lock()


def log(msg):
    line = "%s %s\n" % (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg)
    with _log_lock:
        try:
            with open(LOG_FILE, "a") as f:
                f.write(line)
        except OSError:
            pass
    sys.stderr.write(line)
    sys.stderr.flush()


# ── Alphabet GSM 7 bits (GSM 03.38, table de base) ───────────────────────────
_GSM7 = (
    "@£$¥èéùìòÇ\nØø\rÅå"
    "Δ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ"
    " !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_GSM7_MAP = {c: i for i, c in enumerate(_GSM7)}


def gsm7_codes(text):
    """Chaque caractere -> son code 7 bits (inconnu -> '?')."""
    return [_GSM7_MAP.get(c, 0x3F) for c in text]


def pack7(codes):
    """Empaquetage 7 bits -> octets (sans UDH)."""
    out = bytearray()
    acc = 0
    nbits = 0
    for c in codes:
        acc |= (c & 0x7F) << nbits
        nbits += 7
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8
    if nbits > 0:
        out.append(acc & 0xFF)
    return bytes(out)


# ── Fabrication du TPDU SMS-DELIVER ───────────────────────────────────────────
def _semi_octets(digits):
    d = digits
    if len(d) % 2:
        d += "F"
    out = bytearray()
    for i in range(0, len(d), 2):
        out.append(int(d[i + 1], 16) << 4 | int(d[i], 16))
    return bytes(out)


def _oa(number):
    """Adresse d'origine (expediteur) : [len en chiffres][TOA 0x81][semi-octets]."""
    number = re.sub(r"\D", "", str(number))
    return bytes([len(number), 0x81]) + _semi_octets(number)


def _scts():
    """Horodatage du service (7 octets semi-octets), en UTC, fuseau 0."""
    t = datetime.now(timezone.utc)
    f = "%02d" % (t.year % 100) + "%02d" % t.month + "%02d" % t.day + \
        "%02d" % t.hour + "%02d" % t.minute + "%02d" % t.second + "00"
    out = bytearray()
    for i in range(0, 14, 2):
        out.append(int(f[i + 1]) << 4 | int(f[i]))
    return bytes(out)


def tpdu_texte(sender, text):
    """TPDU SMS-DELIVER, GSM 7 bits, sans UDH."""
    codes = gsm7_codes(text)
    ud = pack7(codes)
    body = bytes([0x04]) + _oa(sender) + bytes([0x00, 0x00]) + _scts() + \
        bytes([len(codes) & 0xFF]) + ud
    return body.hex().upper()


def tpdu_binaire(sender, payload, dport=None, sport=None):
    """TPDU SMS-DELIVER, donnees 8 bits (DCS 0x04), UDH port optionnel."""
    udh = b""
    if dport is not None:
        sp = sport if sport is not None else dport
        udh = bytes([0x06, 0x05, 0x04,
                     (dport >> 8) & 0xFF, dport & 0xFF,
                     (sp >> 8) & 0xFF, sp & 0xFF])
    ud = udh + payload
    first = 0x44 if udh else 0x04        # 0x40 = UDHI
    body = bytes([first]) + _oa(sender) + bytes([0x00, 0x04]) + _scts() + \
        bytes([len(ud) & 0xFF]) + ud
    return body.hex().upper()


# ── Resolution MSISDN <-> IMSI (HLR, lecture seule) ──────────────────────────
def imsi_de_msisdn(msisdn):
    msisdn = re.sub(r"\D", "", str(msisdn))
    try:
        c = sqlite3.connect("file:%s?mode=ro" % HLR_DB, uri=True, timeout=3)
        try:
            r = c.execute("SELECT imsi FROM subscriber WHERE msisdn=?", (msisdn,)).fetchone()
            return r[0] if r else None
        finally:
            c.close()
    except sqlite3.Error as e:
        log("HLR: erreur de lecture (%s)" % e)
        return None


def msisdn_de_imsi(imsi):
    imsi = re.sub(r"\D", "", str(imsi))
    try:
        c = sqlite3.connect("file:%s?mode=ro" % HLR_DB, uri=True, timeout=3)
        try:
            r = c.execute("SELECT msisdn FROM subscriber WHERE imsi=?", (imsi,)).fetchone()
            return r[0] if r and r[0] else None
        finally:
            c.close()
    except sqlite3.Error as e:
        log("HLR: erreur de lecture (%s)" % e)
        return None


# ── Envoi MT ──────────────────────────────────────────────────────────────────
def _envoyer_tpdu(imsi, tpdu_hex):
    if not os.path.exists(SENDMT_SOCK):
        log("envoi impossible : socket %s absente (proto-smsc-daemon arrete ?)" % SENDMT_SOCK)
        return False
    try:
        p = subprocess.run([SENDMT_BIN, SC_ADDRESS, imsi, SENDMT_SOCK],
                           input=(tpdu_hex + "\n").encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        log("envoi : echec proto-smsc-sendmt (%s)" % e)
        return False
    if p.returncode != 0:
        log("envoi : proto-smsc-sendmt code %d : %s" %
            (p.returncode, (p.stderr or b"").decode("utf-8", "replace").strip()))
        return False
    return True


def _notifier_modems(imsi, sender, texte):
    """Best effort : prevenir les modems logiciels du banc (comme send-mt-sms.sh)."""
    if not os.path.exists(NOTIFY_PY):
        return
    try:
        subprocess.run([sys.executable, NOTIFY_PY, imsi, str(sender), texte],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        pass


def envoyer_texte(msisdn=None, texte="", imsi=None, sender=SERVICE_NUMBER):
    """Envoie un SMS texte MT. msisdn OU imsi."""
    if imsi is None:
        imsi = imsi_de_msisdn(msisdn)
    if not imsi:
        log("texte : IMSI introuvable pour MSISDN %s" % msisdn)
        return False
    ok = _envoyer_tpdu(imsi, tpdu_texte(sender, texte))
    if ok:
        _notifier_modems(imsi, sender, texte)
        log("texte -> IMSI %s (de %s) : %r [%d c]" % (imsi, sender, texte[:40], len(texte)))
    return ok


def envoyer_binaire(msisdn, payload, dport=None, sport=None, imsi=None, sender=SERVICE_NUMBER):
    """Envoie un SMS binaire (8 bits) MT. payload = bytes. Renvoie (ok, message)."""
    if imsi is None:
        imsi = imsi_de_msisdn(msisdn)
    if not imsi:
        return False, "IMSI introuvable pour MSISDN %s" % msisdn
    udh_len = 7 if dport is not None else 0
    if len(payload) + udh_len > 140:
        return False, "charge utile trop grande (%d + %d UDH > 140 octets)" % (len(payload), udh_len)
    ok = _envoyer_tpdu(imsi, tpdu_binaire(sender, payload, dport, sport))
    if ok:
        log("binaire -> IMSI %s (de %s) : %d octets%s" %
            (imsi, sender, len(payload), " port %s" % dport if dport is not None else ""))
        return True, "SMS binaire envoye a IMSI %s (%d octets)" % (imsi, len(payload))
    return False, "echec de l'envoi (voir %s)" % LOG_FILE


# ── Textes ────────────────────────────────────────────────────────────────────
def textes_accueil(msisdn, imsi):
    num = msisdn or "(inconnu)"
    return [
        "1/4 c54x.org - reseau GSM experimental de recherche (A5/1). "
        "Bienvenue ! Ton numero: %s. Usage de TEST uniquement." % num,

        "2/4 Regles: aucune donnee sensible, pas d'abus, pas d'appels reels. "
        "Trafic chiffre A5/1 (demontrable). Le reseau peut etre reinitialise a tout moment.",

        "3/4 Commandes: *#100# = ton numero, *#101# = ton IMSI, "
        "appel %s = test echo. SMS '1' ou 'AIDE' au %s = menu du service." % (ECHO_NUMBER, SERVICE_NUMBER),

        "4/4 Support admin: envoie un SMS au %s. "
        "Amuse-toi bien sur c54x.org !" % ADMIN_NUMBER,
    ]


def texte_menu():
    return ("Service c54x.org - reponds: 1=menu, 2=regles, 3=ton numero/IMSI. "
            "Aussi: *#100#=numero *#101#=IMSI, appel %s=echo. Support admin: SMS %s."
            % (ECHO_NUMBER, ADMIN_NUMBER))


def texte_regles():
    return ("Regles c54x.org: reseau de TEST (A5/1). Aucune donnee sensible, "
            "pas d'abus. Reinitialisation possible a tout moment. Merci de respecter le banc !")


def texte_infos(msisdn, imsi):
    return ("Ton numero: %s. Ton IMSI: %s. (sur le mobile: *#100# pour le numero, *#101# pour l'IMSI)"
            % (msisdn or "?", imsi or "?"))


# ── Etat (dedup de l'accueil) ─────────────────────────────────────────────────
_state_lock = threading.Lock()


def _state_path():
    return os.path.join(STATE_DIR, "accueil.json")


def _load_state():
    try:
        with open(_state_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(st):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = _state_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, _state_path())
    except OSError as e:
        log("etat: ecriture impossible (%s)" % e)


def accueil_deja_fait(imsi):
    """True si un accueil a ete envoye a cet IMSI dans la fenetre de dedup."""
    with _state_lock:
        st = _load_state()
        ts = st.get(imsi, 0)
        return (time.time() - ts) < WELCOME_DEDUP_S


def accueil_marque(imsi):
    with _state_lock:
        st = _load_state()
        st[imsi] = time.time()
        # purge des entrees tres anciennes
        lim = time.time() - 7 * 86400
        st = {k: v for k, v in st.items() if v >= lim}
        _save_state(st)


def attendre_fin_sms(imsi, depuis, delai=90.0):
    """Attend que le MSC libere la transaction SMS vers cet IMSI (« Freeing transaction »).
    Un SMS a la fois par abonne : plusieurs en vol sur la meme connexion = SAPI 3 rejete,
    et sur le banc (plus lent que le temps reel) un SMS prend 5 a 20 s."""
    fin = time.time() + delai
    cle = "trans(SMS IMSI-%s" % imsi
    pos = depuis
    while time.time() < fin:
        try:
            with open(MSC_LOG, "rb") as f:
                f.seek(0, 2)
                if f.tell() < pos:
                    pos = 0
                f.seek(pos)
                bloc = f.read()
                pos = f.tell()
        except OSError:
            bloc = b""
        for l in bloc.decode("utf-8", "replace").splitlines():
            if cle in l and "Freeing transaction" in l:
                return True
        time.sleep(1.0)
    return False


def _taille_msc_log():
    try:
        return os.path.getsize(MSC_LOG)
    except OSError:
        return 0


def envoyer_suite(imsi, textes, sender=SERVICE_NUMBER):
    """Envoie les SMS un par un, chacun apres la fin du precedent."""
    ok_tout = True
    for t in textes:
        avant = _taille_msc_log()
        if not envoyer_texte(imsi=imsi, texte=t, sender=sender):
            ok_tout = False
            continue
        if not attendre_fin_sms(imsi, avant):
            log("suite : pas de fin de transaction vers IMSI %s en 90 s, on continue" % imsi)
        time.sleep(2.0)
    return ok_tout


# ── Accueil : envoi effectif ──────────────────────────────────────────────────
def envoyer_accueil(imsi, msisdn=None):
    if accueil_deja_fait(imsi):
        return False
    if msisdn is None:
        msisdn = msisdn_de_imsi(imsi)
    # On marque AVANT l'envoi pour ne pas boucler si l'abonne se re-attache vite.
    accueil_marque(imsi)
    ok_tout = envoyer_suite(imsi, textes_accueil(msisdn, imsi))
    log("accueil %s IMSI %s (MSISDN %s)" % ("OK" if ok_tout else "partiel", imsi, msisdn))
    return ok_tout


# ── Suivi d'un fichier journal (tail -F simplifie) ────────────────────────────
def suivre(path, depuis_fin=True):
    """Generateur de lignes, robuste a la rotation/troncature."""
    while not os.path.exists(path):
        time.sleep(POLL_S)
    f = open(path, "r", errors="replace")
    if depuis_fin:
        f.seek(0, os.SEEK_END)
    inode = os.fstat(f.fileno()).st_ino
    buf = ""
    while True:
        chunk = f.read()
        if chunk:
            buf += chunk
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                yield line
            continue
        time.sleep(POLL_S)
        try:
            st = os.stat(path)
        except OSError:
            continue
        # rotation (nouvel inode) ou troncature (taille < position)
        if st.st_ino != inode or st.st_size < f.tell():
            try:
                f.close()
            except OSError:
                pass
            while not os.path.exists(path):
                time.sleep(POLL_S)
            f = open(path, "r", errors="replace")
            inode = os.fstat(f.fileno()).st_ino
            buf = ""


# ── Boucle ACCUEIL ──────────────────────────────────────────────────────────
_RE_NEW = re.compile(r"New subscr, IMSI:\s*(\d+)")


def boucle_accueil():
    log("accueil: suivi de %s" % MSC_LOG)
    pendants = {}     # imsi -> due_time
    gen = suivre(MSC_LOG, depuis_fin=True)

    def lecteur():
        for line in gen:
            m = _RE_NEW.search(line)
            if m:
                imsi = m.group(1)
                if not accueil_deja_fait(imsi):
                    pendants.setdefault(imsi, time.time() + WELCOME_DELAY_S)

    threading.Thread(target=lecteur, daemon=True).start()
    while True:
        now = time.time()
        for imsi in [i for i, due in list(pendants.items()) if due <= now]:
            pendants.pop(imsi, None)
            try:
                envoyer_accueil(imsi)
            except Exception as e:                       # noqa: BLE001
                log("accueil: erreur pour IMSI %s (%s)" % (imsi, e))
        time.sleep(1.0)


# ── Boucle SERVICE (SMS MO vers le numero de service) ─────────────────────────
def _parse_tp_da_et_texte(ui_hex):
    """Depuis le SM-RP-UI (TPDU SMS-SUBMIT), renvoie (destination, texte) ou (None, None)."""
    try:
        b = bytes.fromhex(ui_hex)
    except ValueError:
        return None, None
    try:
        i = 0
        first = b[i]; i += 1
        udhi = bool(first & 0x40)
        # TP-MR
        i += 1
        # TP-DA
        da_len = b[i]; i += 1           # nombre de chiffres
        i += 1                          # TOA
        noct = (da_len + 1) // 2
        da_raw = b[i:i + noct]; i += noct
        digits = ""
        for o in da_raw:
            digits += "%d%d" % (o & 0x0F, (o >> 4) & 0x0F)
        da = digits[:da_len].replace("f", "").replace("F", "")
        # TP-PID, TP-DCS
        i += 1
        dcs = b[i]; i += 1
        # TP-VP selon VPF (bits 3-4 du premier octet) : 0=absent, 2=relatif(1o), 1/3=absolu(7o)
        vpf = (first >> 3) & 0x03
        if vpf == 2:
            i += 1
        elif vpf in (1, 3):
            i += 7
        udl = b[i]; i += 1
        ud = b[i:]
        texte = _decoder_ud(ud, dcs, udl, udhi)
        return da, texte
    except (IndexError, ValueError):
        return None, None


def _decoder_ud(ud, dcs, udl, udhi):
    # on saute un eventuel UDH
    skip_septets = 0
    if udhi and ud:
        udhl = ud[0]
        total = udhl + 1
        ud = ud[total:]
        skip_septets = (total * 8 + 6) // 7
    if (dcs & 0x0C) == 0:         # GSM 7 bits
        return _unpack7(ud, udl - skip_septets)
    if (dcs & 0x0C) == 0x08:      # UCS2
        try:
            return ud.decode("utf-16-be", "replace")
        except Exception:         # noqa: BLE001
            return ""
    return ud.hex()               # 8 bits : on rend l'hexa


def _unpack7(data, nsept):
    out = []
    acc = 0
    nbits = 0
    for o in data:
        acc |= o << nbits
        nbits += 8
        while nbits >= 7 and len(out) < nsept:
            out.append(acc & 0x7F)
            acc >>= 7
            nbits -= 7
    s = ""
    for c in out:
        s += _GSM7[c] if c < len(_GSM7) else "?"
    return s


def repondre_service(expediteur, imsi, texte):
    t = (texte or "").strip().lower()
    if t in ("2", "regles", "rules"):
        rep = texte_regles()
    elif t in ("3", "info", "infos", "numero", "moi"):
        msisdn = expediteur or msisdn_de_imsi(imsi)
        rep = texte_infos(msisdn, imsi)
    else:   # 1 / aide / menu / help / tout le reste
        rep = texte_menu()
    log("service: MO de %s (IMSI %s) %r -> reponse" % (expediteur, imsi, (texte or "")[:30]))
    envoyer_texte(imsi=imsi, texte=rep, sender=SERVICE_NUMBER)


def boucle_service():
    log("service: suivi de %s (numero de service %s)" % (MO_LOG, SERVICE_NUMBER))
    cur = {}
    for line in suivre(MO_LOG, depuis_fin=True):
        line = line.strip()
        if line.startswith("IMSI:"):
            cur = {"imsi": line.split(":", 1)[1].strip()}
        elif line.startswith("SM-RP-OA:"):
            m = re.search(r"(\d+)\s*$", line)
            cur["oa"] = m.group(1) if m else None
        elif line.startswith("SM-RP-UI:"):
            cur["await_ui"] = True
        elif cur.get("await_ui") and re.fullmatch(r"[0-9A-Fa-f]+", line):
            cur["await_ui"] = False
            da, texte = _parse_tp_da_et_texte(line)
            if da and re.sub(r"\D", "", da) == SERVICE_NUMBER:
                try:
                    repondre_service(cur.get("oa"), cur.get("imsi"), texte)
                except Exception as e:                   # noqa: BLE001
                    log("service: erreur (%s)" % e)
            cur = {}


# ── CLI ───────────────────────────────────────────────────────────────────────
def _hex_to_payload(h):
    h = re.sub(r"[^0-9A-Fa-f]", "", h)
    if len(h) % 2:
        raise ValueError("hexa de longueur impaire")
    return bytes.fromhex(h)


def main():
    ap = argparse.ArgumentParser(description="SMS d'accueil et service pour c54x.org")
    ap.add_argument("--welcome", metavar="MSISDN", help="envoie le SMS d'accueil a ce numero (test)")
    ap.add_argument("--texte", nargs=2, metavar=("MSISDN", "TEXTE"), help="envoie un SMS texte")
    ap.add_argument("--binaire", nargs=2, metavar=("MSISDN", "HEX"), help="envoie un SMS binaire (8 bits)")
    ap.add_argument("--port", type=int, default=None, help="UDH port addressing (destination)")
    ap.add_argument("--src-port", type=int, default=None, help="UDH port addressing (source)")
    ap.add_argument("--sender", default=SERVICE_NUMBER, help="numero expediteur affiche")
    args = ap.parse_args()

    if args.welcome:
        imsi = imsi_de_msisdn(args.welcome)
        if not imsi:
            print("IMSI introuvable pour %s" % args.welcome); sys.exit(2)
        # test : on force l'envoi meme si deja fait recemment
        envoyer_suite(imsi, textes_accueil(args.welcome, imsi), sender=args.sender)
        accueil_marque(imsi)
        print("accueil envoye a %s (IMSI %s)" % (args.welcome, imsi))
        return

    if args.texte:
        msisdn, texte = args.texte
        ok = envoyer_texte(msisdn=msisdn, texte=texte, sender=args.sender)
        print("ok" if ok else "echec"); sys.exit(0 if ok else 1)

    if args.binaire:
        msisdn, h = args.binaire
        try:
            payload = _hex_to_payload(h)
        except ValueError as e:
            print("hex invalide: %s" % e); sys.exit(2)
        if not re.fullmatch(r"\d{1,20}", re.sub(r"\D", "", msisdn)):
            print("MSISDN invalide"); sys.exit(2)
        ok, msg = envoyer_binaire(re.sub(r"\D", "", msisdn), payload,
                                  dport=args.port, sport=args.src_port, sender=args.sender)
        print(msg); sys.exit(0 if ok else 1)

    # demon
    log("osmo-bienvenue demarre (service=%s admin=%s echo=%s)" %
        (SERVICE_NUMBER, ADMIN_NUMBER, ECHO_NUMBER))
    os.makedirs(STATE_DIR, exist_ok=True)
    ta = threading.Thread(target=boucle_accueil, daemon=True)
    ts = threading.Thread(target=boucle_service, daemon=True)
    ta.start()
    ts.start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        log("osmo-bienvenue arrete")


if __name__ == "__main__":
    main()
