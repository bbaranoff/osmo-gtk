# osmo_gtk_catalogues.py - what the pages list: modules, wiki pages, Kconfig trees, tests.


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
from gi.repository import GLib  # noqa: E402

from osmo_gtk_banc import C54X_ROOT, GSM_ROOT, NO_RF, OPERATOR, PROFIL_PPA, REPO, arbre, module, outil  # noqa: E402


C54X = C54X_ROOT      # [2026-12-11] the c54x_exe tree (its docs, tests), with or without run.sh


# [2026-12-10] THE WIKI FOLLOWS THE MIGRATION: osmo-operator's wiki/ went to the modules (doc, scheduler,
# magnetite, wan, ism, sim, lora-link, security...). Every installed module adds its wiki/ (its .md
# pages and its notebooks) and the core its README; osmo-operator's wiki only while it is there.
MODULES_COEUR = ("operator", "interface", "pbx", "qosmo", "c54x_exe")


MODULES_BANC = ("4g", "build", "capture", "ciphering", "desktop", "doc", "dongle", "fft", "fleet", "gapk", "gprs",
                "ism", "lora-link", "magnetite", "node", "ofono", "perf", "rescue", "scheduler", "security", "sim",
                "sms", "ss7", "transceiver", "wan", "wireguard")


WIKIS = [(m, os.path.join(module(m), "wiki")) for m in MODULES_BANC if os.path.isdir(os.path.join(module(m), "wiki"))]


if os.path.isdir(os.path.join(REPO, "wiki")):
    WIKIS.append(("osmo-operator", os.path.join(REPO, "wiki")))


WIKI = WIKIS[0][1] if WIKIS else os.path.join(module("doc"), "wiki")


NOTEBOOKS = sorted(os.path.join(d, f) for _m, d in WIKIS for f in os.listdir(d) if f.endswith(".ipynb"))


def _pages_wiki():
    p = [("README (%s)" % m, os.path.join(module(m), "README.md")) for m in MODULES_COEUR]
    p.append(("README (osmo-operator)", os.path.join(REPO, "README.md")))
    vus = set()
    for m, d in WIKIS:
        noms = sorted(f for f in os.listdir(d) if f.endswith(".md"))
        noms.sort(key=lambda f: f != "Home.md")
        for f in noms:
            if f in vus:                 # the same page copied into several modules: once
                continue
            vus.add(f)
            p.append(("%s : %s" % (m, f[:-3].replace("-", " ")), os.path.join(d, f)))
    for f in ("README.md", "LAUNCH.md", "MAILBOX.md", "proof_toa_23.md"):
        p.append(("c54x_exe : " + f[:-3], os.path.join(C54X, f)))
    d = os.path.join(C54X, "docs")
    if os.path.isdir(d):
        p += [("c54x_exe : " + f[:-3], os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".md")]
    return [x for x in p if os.path.exists(x[1])]


PAGES_WIKI = _pages_wiki()


# [2026-12-11] THE KCONFIG TREES ARE IN THE build MODULE (Kconfig, kconfig/, kconfig/start/,
# tools/kconfig = kconfiglib); osmo-operator only while it is the one that has them. start-config.sh
# and osmo-db.py are operator-tools (operator-tool-start-config, operator-tool-osmo-db).
KC_REPO = arbre("kconfig/start/Kconfig", "build") or REPO


START_CONFIG_SH = outil("tools/start-config.sh", "operator-tools")


OSMO_DB = outil("tools/osmo-db.py", "operator-tools")


def _start_config():
    try:
        return subprocess.run(["bash", START_CONFIG_SH, "--path"], capture_output=True,
                              text=True, timeout=10).stdout.strip() or "/etc/osmocom/start.config"
    except (OSError, subprocess.TimeoutExpired):
        return "/etc/osmocom/start.config"


# title, Kconfig (relative to REPO), configuration written, generator run first
KCONFIGS = (("Demarrage du banc (start.sh --configure)", "kconfig/start/Kconfig", _start_config, "start"),
            ("Build et ISO (make menuconfig)", "Kconfig", os.path.join(KC_REPO, ".config") if os.access(KC_REPO, os.W_OK)
             else os.path.join(os.path.dirname(PROFIL_PPA), "build.config"), "build"))


def kc_arbre():
    """The tree the Kconfig files are read from ($srctree). The generators write
    kconfig/generated and kconfig/start/generated INSIDE the repository: on an
    installed bench the repository belongs to root and the window runs as the
    session account - "mkdir: Permission denied", then Kconfig.build "not found".
    The repository itself when it can be written; otherwise a tree of LINKS to it
    in the user's cache, where only the two generated/ directories are real."""
    if all(os.access(os.path.join(KC_REPO, d), os.W_OK) for d in ("kconfig", "kconfig/start")):
        return KC_REPO
    ombre = os.path.join(GLib.get_user_cache_dir(), "osmo-operator", "kconfig-src")

    def lier(src, dst):
        if os.path.islink(dst) and os.readlink(dst) == src:
            return
        if os.path.islink(dst) or os.path.isfile(dst):
            os.unlink(dst)
        if not os.path.exists(dst):
            os.symlink(src, dst)

    for d in ("kconfig/generated", "kconfig/start/generated"):
        os.makedirs(os.path.join(ombre, d), exist_ok=True)
    for rel, sauf in (("", ("kconfig",)), ("kconfig", ("start", "generated")), ("kconfig/start", ("generated",))):
        for e in os.listdir(os.path.join(KC_REPO, rel)):
            if e not in sauf:
                lier(os.path.join(KC_REPO, rel, e), os.path.join(ombre, rel, e))
    return ombre


def kc_generateurs(quoi, arbre):
    """The commands that write the generated Kconfig parts of `quoi` into `arbre`."""
    if quoi == "start":
        return [["bash", os.path.join(KC_REPO, "kconfig/start/gen-start.sh"), os.path.join(arbre, "kconfig/start/generated")]]
    if arbre == KC_REPO:
        return [["make", "-s", "kconfig-gen"]]
    g = os.path.join(arbre, "kconfig/generated")
    return [["bash", os.path.join(KC_REPO, "kconfig/gen-features.sh"), g],
            ["bash", os.path.join(KC_REPO, "kconfig/gen-params.sh"), "build", os.path.join(g, "Kconfig.params")]]


KC_VERROU = threading.Lock()


TESTS_DIR = os.environ.get("OSMO_TESTS", os.path.join(GSM_ROOT, "tests"))


def _barreaux():
    """The rungs of banc-max.sh (--list): name, description."""
    try:
        out = subprocess.run(["bash", os.path.join(TESTS_DIR, "banc-max.sh"), "--list"], capture_output=True,
                             text=True, timeout=20, cwd=TESTS_DIR).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [(m.group(1), m.group(2)) for m in (re.match(r"^\s{2}(\S+)\s+(.*)", l) for l in out.splitlines()) if m]


# group, name, argv, cwd, root, condition: "" (alone), "banc" (bench running), "lance" (starts the bench
# itself), "arret" (bench STOPPED: same ports), "long" (installs / compiles)
def _tests():
    T = [
        ("DSP et emulation", "Rejeu DSP : acquisition FB/SB deterministe", ["./c54x_exe", "--rejouer", "--trames", "4000"], C54X, False, ""),
        ("DSP et emulation", "ROM du DSP (verif_rom.sh)", ["bash", "verif_rom.sh"], C54X, False, ""),
        ("DSP et emulation", "TOA 23 : preuve reproduite (repro_toa.sh)", ["bash", "repro_toa.sh"], C54X, False, "long"),
        ("DSP et emulation", "TCH/H du pont contre osmo-bts (pont.tests_tchh)", ["python3", "-m", "pont.tests_tchh"], NO_RF, False, ""),
    ]
    bm = os.path.join(TESTS_DIR, "banc-max.sh")
    if os.path.exists(bm):
        T += [
            ("banc-max : l'echelle", "banc-max : DSP, redemarre, jusqu'au bout (defaut)", ["bash", "banc-max.sh"], TESTS_DIR, True, "lance"),
            ("banc-max : l'echelle", "banc-max --dsp : sur la pile en cours", ["bash", "banc-max.sh", "--dsp", "--continue"], TESTS_DIR, True, "banc"),
            ("banc-max : l'echelle", "banc-max --grgsm --restart : couche 1 gr-gsm", ["bash", "banc-max.sh", "--grgsm", "--restart", "--continue"], TESTS_DIR, True, "lance"),
            ("banc-max : l'echelle", "banc-max --campagne : grgsm puis dsp + rapport", ["bash", "banc-max.sh", "--campagne"], TESTS_DIR, True, "lance"),
            ("banc-max : l'echelle", "banc-max --full : 2 couches 1, 4G, multi, voix", ["bash", "banc-max.sh", "--full", "--continue"], TESTS_DIR, True, "lance"),
            ("banc-max : l'echelle", "banc-max --ms2 --data : + MS#2 et GPRS", ["bash", "banc-max.sh", "--dsp", "--continue", "--ms2", "--data"], TESTS_DIR, True, "banc"),
        ]
        for nom, desc in _barreaux():
            T.append(("banc-max : un barreau", "%s : %s" % (nom, desc[:70]), ["bash", "banc-max.sh", "--dsp", "--continue",
                      "--only=%s" % nom], TESTS_DIR, True, "banc"))
        if os.path.exists(os.path.join(TESTS_DIR, "sms-rafale.sh")):
            T.append(("banc-max : l'echelle", "sms-rafale.sh 5 : cinq SMS MO un par un", ["bash", "sms-rafale.sh", "5"], TESTS_DIR, True, "banc"))
    py = os.path.join(TESTS_DIR, "pytest")
    if os.path.isdir(py):
        # the SYSTEM python (apt python3-pytest), not the /root/.env venv that
        # run_tests.sh takes by default: the venv has no pytest
        T.append(("pytest (pile vivante)", "pytest : toute la suite (run_tests.sh)",
                  ["env", "CALYPSO_PY=/usr/bin/python3", "bash", "run_tests.sh"], py, True, "banc"))
        for f in sorted(os.listdir(py)):
            if f.startswith("test_") and f.endswith(".py"):
                T.append(("pytest (pile vivante)", "pytest %s" % f[:-3], ["/usr/bin/python3", "-m", "pytest", "-v", f], py, True, "banc"))
    if os.path.exists(os.path.join(OPERATOR, "scripts", "ttcn.sh")):
        tt = ["bash", "scripts/ttcn.sh"]
        T += [
            ("TTCN-3 (osmo-ttcn3-hacks + TITAN)", "TTCN : installer eclipse-titan", tt + ["titan"], OPERATOR, True, "long"),
            ("TTCN-3 (osmo-ttcn3-hacks + TITAN)", "TTCN : sources des suites", tt + ["sources"], OPERATOR, True, "long"),
            ("TTCN-3 (osmo-ttcn3-hacks + TITAN)", "TTCN : compiler les suites", tt + ["build"], OPERATOR, True, "long"),
        ]
        for suite in os.environ.get("TTCN_SUITES", "hlr stp mgw sip").split():
            T.append(("TTCN-3 (osmo-ttcn3-hacks + TITAN)", "TTCN : suite %s contre les binaires du banc" % suite,
                      tt + ["run", suite], OPERATOR, True, "arret"))
        T.append(("TTCN-3 (osmo-ttcn3-hacks + TITAN)", "TTCN : toutes les suites + zip", ["bash", "-c",
                  "bash scripts/ttcn.sh run && bash scripts/ttcn.sh pack"], OPERATOR, True, "arret"))
    dd = arbre("tools/dsp-dump-test.sh", "operator-tools")     # [2026-12-11] operator-tool-dsp-dump-test
    if dd:
        T.append(("DSP : la ROM lue dans l'emulation", "Dump complet du DSP (compal_dsp_dump) compare a la vraie ROM, ~4 min",
                  ["bash", "tools/dsp-dump-test.sh"], dd, True, ""))
    if shutil.which("operator-full"):    # the PPA: operator-full replaces install.sh
        T.append(("Depot : verifications", "Verification de l'installation (operator-full status)", ["operator-full", "status"],
                  GSM_ROOT, False, ""))
    T += [
        ("Depot : verifications", "Verification de l'installation (install.sh --only verify)", ["bash", "install.sh", "--only", "verify"], REPO, True, ""),
        ("Depot : verifications", "Sante de chaque composant Osmocom (global_check.sh)", ["bash", "checks/global_check.sh"], (arbre("checks/global_check.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Toutes les verifications (check_all.sh)", ["bash", "checks/check_all.sh"], (arbre("checks/check_all.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "SS7 : architecture inter-STP (ss7_check.sh)", ["bash", "checks/ss7_check.sh"], (arbre("checks/ss7_check.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "SS7 sur le WAN (wan_ss7_check.sh)", ["bash", "checks/wan_ss7_check.sh"], (arbre("checks/wan_ss7_check.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Resume des operateurs (operator_summary.sh)", ["bash", "checks/operator_summary.sh"], (arbre("checks/operator_summary.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Annuaire des abonnes (annuaire.sh)", ["bash", "checks/annuaire.sh"], (arbre("checks/annuaire.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Diagnostic inter-STP (diag-interstp.sh)", ["bash", "checks/diag-interstp.sh"], (arbre("checks/diag-interstp.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Diagnostic STP de l'operateur (diag-stp-operator.sh)", ["bash", "checks/diag-stp-operator.sh"], (arbre("checks/diag-stp-operator.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Dump de toutes les VTY (vty-debug-dump.sh)", ["bash", "checks/vty-debug-dump.sh"], (arbre("checks/vty-debug-dump.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Console SS7 : toutes les commandes (test-console.sh)", ["bash", "navigation/test-console.sh"], (arbre("navigation/test-console.sh", "ss7") or REPO), True, "banc"),
        ("Depot : verifications", "Etat CS7 (scripts/check.sh)", ["bash", "scripts/check.sh"], OPERATOR, True, "banc"),
    ]

    def present(t):
        cible = next((a for a in t[2] if a.endswith((".sh", ".py")) or a.startswith("./")), None)
        return cible is None or os.path.exists(os.path.join(t[3], cible))
    return tuple(t for t in T if present(t))


TESTS = _tests()


CONDITIONS = {"": "seul", "banc": "banc lance", "lance": "lance le banc", "arret": "banc ARRETE", "long": "installe / long"}
