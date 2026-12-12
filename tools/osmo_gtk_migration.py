# osmo_gtk_migration.py - osmo-gtk --migration: where each tool of the window is taken from.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import shutil
import sys

from osmo_gtk_banc import REPO, arbre, commande, migre, par_commande  # noqa: E402
from osmo_gtk_catalogues import WIKIS  # noqa: E402


def _role(texte):
    """The yellow role line at start, like the bench's other commands (stderr; colour on a tty)."""
    sys.stderr.write(("\033[1;33m%s\033[0m\n" if sys.stderr.isatty() else "%s\n") % texte)


# [2026-12-10] WHAT FOLLOWS THE PPA, AND WHAT DOES NOT: osmo-ms-pont.py --migration. For every tool of the
# window: the module that holds it now (package osmo-banc-<module>), and where it is taken from on
# THIS machine: the installed module (PPA), osmo-operator (not migrated, or module not installed), or
# nowhere (that feature of the window has nothing to run).
OUTILS = (
    ("Demarrer le banc (sans le coeur du PPA)", "launch.sh", ("scheduler",)),
    ("start.sh (profil, Magnetite, couches 1)", "start.sh", ("scheduler",)),
    ("Chiffrement A5 (barre du banc)", "tools/osmo-chiffrement.sh", ("ciphering",)),
    ("Profil du banc, vocodeur, WAN/LoRa", "tools/osmo-banc-args.sh", ("wan",)),
    ("Telephones ajoutes (onglet Mobile)", "tools/osmo-ms-ajouter.sh", ("fleet",)),
    ("Firmware seul (onglet Mobile)", "tools/osmo-firmware-seul.sh", ("fleet",)),
    ("Tunnel WAN (onglet Reseau)", "tools/osmo-wg.sh", ("wireguard",)),
    ("Demarrage Magnetite", "tools/osmo-demarrage-magnetite.sh", ("magnetite",)),
    ("Magnetite C139 (QEMU)", "scripts/magnetite-c139.sh", ("magnetite",)),
    ("Sonde des timeslots", "tools/osmo-ts-probe.py", ("capture",)),
    ("Etat conky", "tools/conky-osmo-status.sh", ("desktop",)),
    ("Verifications SS7 (onglet Tests)", "checks/ss7_check.sh", ("ss7",)),
    ("Verifications Osmocom (global_check.sh)", "checks/global_check.sh", ("ss7",)),
    ("Kconfig du demarrage", "kconfig/start/Kconfig", ("build",)),
    ("Kconfig du build et de l ISO", "Kconfig", ("build",)),
    ("kconfiglib (onglet Kconfig)", "tools/kconfig/kconfiglib.py", ("build",)),
    ("start-config.sh (Kconfig, Infos)", "tools/start-config.sh", ("operator-tools",)),
    ("osmo-db.py (Kconfig : globals)", "tools/osmo-db.py", ("operator-tools",)),
    ("Dump du DSP (onglet Tests)", "tools/dsp-dump-test.sh", ("operator-tools",)),
    ("Installation pas a pas (install.sh, remplace par operator-full)", "install.sh", ()),
    ("Supplements, Magnetite a installer (addition.sh)", "addition.sh", ("addition",)),
    ("Chaine seule, etape 4 du mobile (c54x_exe/run.sh, banc d avant)", "run.sh", ("c54x_exe",)),
)


# [2026-12-11] the PPA package of each module (operator-tools: one package per tool, operator-tool-<name>)
PAQUET_MODULE = {"operator-tools": "operator-tools", "c54x_exe": "c54x-exe"}


def rapport_migration():
    print("coeur du PPA (osmocom, interface, dspcon, qosmocon, mobile) : %s ; operator-full : %s ; osmo-operator : %s"
          % ("installe" if migre() else "ABSENT", shutil.which("operator-full") or "ABSENT",
             REPO if os.path.isdir(REPO) else "absent"))
    print("%-42s %-36s %-14s %s" % ("fonction", "outil", "module", "pris dans"))
    for nom, rel, mods in OUTILS:
        d = arbre(rel, *mods)
        c = par_commande(rel)
        if c:
            ou = "commande %s : %s" % (commande(rel), c)
        elif d is None:
            ou = "NULLE PART (%s)" % ("module %s non installe : apt install %s" % (mods[0], " ".join(
                PAQUET_MODULE.get(m, "osmo-banc-" + m) for m in mods)) if mods else "pas migre, osmo-operator absent")
        elif d == REPO:
            ou = "osmo-operator (%s)" % ("pas migre" if not mods else "module %s non installe" % mods[0])
        else:
            ou = "PPA : %s" % d
        print("%-42s %-36s %-14s %s" % (nom, rel, mods[0] if mods else "-", ou))
    print("wiki : %s" % (", ".join(m for m, _ in WIKIS) or "aucun"))
