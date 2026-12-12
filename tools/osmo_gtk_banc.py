# osmo_gtk_banc.py - where the bench is: its trees, its tools, its profile (osmo-all), its core.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re
import shlex
import shutil


GSM_ROOT = os.environ.get("GSM_ROOT", "/opt/GSM")


# [2026-12-11] THE PPA BENCH. c54x_exe/run.sh is gone (the c54x-exe package installs c54x_exe,
# dspcon and the ROM only): the bench is osmo-all (interface, osmocom, dspcon, qosmocon, mobile),
# its logs in /tmp/osmo-all, the bridge's pid and logs in /tmp/interface. RUN_SH is only used when
# a tree still has it (the osmo-operator branch is the bench from before).
RUN_SH = os.environ.get("RUN_SH", os.path.join(GSM_ROOT, "c54x_exe", "run.sh"))


RUNDIR = os.environ.get("RUNDIR", "/tmp/c54x-pont")


OSMO_ALL_DIR = os.environ.get("OSMO_ALL_DIR", "/tmp/osmo-all")       # osmo-all: dspcon/qosmocon/mobile.log


INTERFACE_DIR = os.environ.get("INTERFACE_DIR", "/tmp/interface")    # interface: pont/radio/voix .pid/.log


C54X_ROOT = os.environ.get("C54X_ROOT", os.path.join(GSM_ROOT, "c54x_exe"))


PORT = int(os.environ.get("OSMO_MS_PONT_PORT", "6790"))


ETAPES = ("dsp", "qemu", "osmocon", "mobile", "pont")


# [2026-12-06] This window is the osmo-gtk repository (GTK_REPO: its tools/ and data/ skins);
# the bench it drives is osmo-operator (REPO: start.sh, tools/, checks/, kconfig/, wiki/,
# install.sh) and its neighbours: operator (the network scripts), no_rf (the bridge),
# scripts (the bench scripts), addition (the supplements).
GTK_REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _depot(nom, var):
    """A repository of the bench: $VAR, else $GSM_ROOT/<nom> (where the PPA packages install it),
    else a clone next to this one ([2026-12-11] the installed tree first: next to a development
    clone of osmo-gtk lie old trees, the osmo-operator monorepo above all)."""
    v = os.environ.get(var)
    if v:
        return v
    installe = os.path.join(os.environ.get("GSM_ROOT", "/opt/GSM"), nom)
    voisin = os.path.join(os.path.dirname(GTK_REPO), nom)
    return installe if os.path.isdir(installe) or not os.path.isdir(voisin) else voisin


# osmo-operator, the monorepo from before the PPA: only $OSMO_OPERATOR_ROOT or /opt/GSM/osmo-operator,
# never a neighbour clone. Usually absent: every use goes through arbre()/outil() or tests it.
REPO = os.environ.get("OSMO_OPERATOR_ROOT") or os.path.join(GSM_ROOT, "osmo-operator")


def cwd_sur(d=None):
    """A working directory that exists: d, else $GSM_ROOT, else /."""
    for c in (d, GSM_ROOT, "/"):
        if c and os.path.isdir(c):
            return c
    return "/"


# [2026-12-10] THE MIGRATION TO THE PPA. osmo-operator is being split into packages
# (osmo-ppa/operator-full/MIGRATION.md): the core is migrated (operator, interface, pbx,
# osmocom-bb, qosmo, c54x: the commands osmocom, interface, pbx, dspcon, qosmocon, mobile), and 26
# logical modules are out of it (osmo-banc-<module>, installed into /opt/GSM/<module>, their files
# at the SAME paths as in osmo-operator). This window follows that migration: every tool is taken
# from the module that now holds it, and from osmo-operator only while it is not migrated (or not
# installed). The branch osmo-operator of osmo-gtk is the state from before the migration, the
# one osmo-operator itself clones. OSMO_MODULE_<NAME>_ROOT: another tree for a module.
def module(nom):
    """The tree of a migrated module: $OSMO_MODULE_<NAME>_ROOT, a clone next to this one, or $GSM_ROOT/<nom>."""
    return _depot(nom, "OSMO_MODULE_%s_ROOT" % nom.upper().replace("-", "_"))


def arbre(rel, *modules):
    """The tree that holds rel: the first of the modules that has it, else osmo-operator, else None."""
    for m in modules:
        if os.path.exists(os.path.join(module(m), rel)):
            return module(m)
    if os.path.exists(os.path.join(REPO, rel)):
        return REPO
    return None


# [2026-12-12] THE TOOLS ARE COMMANDS. operator-tools (operator-tool-<name>, pulled by operator-full) puts
# every tool of the bench in /usr/bin: osmo-<name> (or <name> when it already says osmo), a two-line
# launcher « exec [bash|python3] /opt/GSM/<module>/<path> "$@" » written by operator-tools/gen-debian.py.
# outil() asks the PATH first and takes the file the launcher runs (the window runs it with bash or
# python3, as before); the module trees only when the command is not installed.
def commande(rel):
    """The name of a tool in /usr/bin (operator-tools' rule)."""
    n = re.sub(r"\.(py|sh|exp)$", "", os.path.basename(rel)).lower().replace("_", "-")
    return n if "osmo" in n else "osmo-" + n


def par_commande(rel):
    """The file the command of rel runs, or None when it is not in the PATH."""
    c = shutil.which(commande(rel))
    if not c:
        return None
    try:
        with open(c, errors="replace") as f:
            texte = f.read(2000)
    except OSError:
        return None
    if "operator-tools/gen-debian.py" in texte:
        m = re.search(r'^exec (?:\S+ )?(/\S+) "\$@"$', texte, re.M)
        return m.group(1) if m and os.path.exists(m.group(1)) else None
    return c


def outil(rel, *modules):
    """Path of a tool: its command (operator-tools), else see arbre; missing everywhere: where its module will put it."""
    c = par_commande(rel)
    if c:
        return c
    d = arbre(rel, *modules)
    return os.path.join(d or (module(modules[0]) if modules else REPO), rel)


def migre():
    """The core of the bench is installed from the PPA: its commands are there."""
    return all(shutil.which(c) for c in ("osmocom", "interface", "dspcon", "qosmocon", "mobile"))


OPERATOR = _depot("operator", "OPERATOR_ROOT")


NO_RF = _depot("interface", "INTERFACE_ROOT")   # [2026-12-06] the bridge (pont/) is in interface


SCRIPTS = os.path.join(_depot("qosmo", "QOSMO_ROOT"), "scripts")   # [2026-12-06] magnetite-c139.sh went to qosmo


ADDITION = _depot("addition", "ADDITION_ROOT")


INSTALL_SH = os.path.join(REPO, "install.sh")       # not migrated: operator-full replaces it (Installation tab)


TELEPHONE_SH = os.path.join(GTK_REPO, "tools", "osmo-gtk-telephone.sh")   # the phone of the migrated bench


LAUNCH_SH = outil("launch.sh", "scheduler")


START_SH = outil("start.sh", "scheduler")


# the Mobile tab: a firmware alone in an instance (4 by default, as banc-rssi), and Magnetite
FW_SEUL = outil("tools/osmo-firmware-seul.sh", "fleet")


# [2026-12-11] the fleet scripts run their phones through run.sh: on the PPA bench, the same verbs
# by tools/osmo-gtk-instances.sh (interface instance N, in the tmux session osmo-instances)
INSTANCES_SH = os.path.join(GTK_REPO, "tools", "osmo-gtk-instances.sh")


if not os.path.exists(RUN_SH):
    FW_SEUL = INSTANCES_SH


A5_SH = outil("tools/osmo-chiffrement.sh", "ciphering")


FW_INSTANCE = 4


MS_AJOUTER = outil("tools/osmo-ms-ajouter.sh", "fleet")   # tab "Mobile": one more phone on the air


if not os.path.exists(RUN_SH):
    MS_AJOUTER = INSTANCES_SH


WG_SH = outil("tools/osmo-wg.sh", "wireguard")                # tab "Reseau": the WAN tunnel


BANC_ARGS = outil("tools/osmo-banc-args.sh", "wan")     # ... and the WAN / LoRa start options of the bench


# [2026-12-11] The mobile alone on the PPA bench ($0: the log directory of osmo-all).
MOBILE_PPA = r'''c="${MOBILE_CFG:-$HOME/.osmocom/bb/mobile.cfg}"; mkdir -p "$0"
if pgrep -x mobile >/dev/null; then echo "un mobile tourne deja (pid $(pgrep -x mobile | head -1))"; exit 0; fi
if tmux has-session -t osmo-all 2>/dev/null; then
    tmux new-window -d -t osmo-all -n mobile "mobile -c '$c' 2>&1 | tee '$0/mobile.log'"
else
    setsid mobile -c "$c" >"$0/mobile.log" 2>&1 </dev/null &
fi
echo "mobile -c $c lance : telnet 127.0.0.1 4247, journal $0/mobile.log"'''


# [2026-12-11] THE START OPTIONS OF THE PPA BENCH. osmo-all takes them on its command line
# (--rom-ti|--rom-free|--no-rom, ccch_scan, pbx, grgsm); /etc/default/osmo-banc is read by nothing
# there (osmo-banc.service is a unit of the bench from before). This window keeps the line in
# ~/.config/osmo-gtk/osmo-all and passes it to « Demarrer le banc ». The settings popover writes it
# word by word (banc_args: the same verbs as osmo-banc-args.sh, so the widgets do not change).
PROFIL_PPA = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osmo-gtk", "osmo-all")


PPA_ROM = {"rom": "--rom-ti", "libre": "--rom-free", "aucune": "--no-rom"}


def profil_ppa():
    """The words of the next osmo-all start (default: pbx when it is installed)."""
    try:
        with open(PROFIL_PPA) as f:
            return shlex.split(f.read())
    except (OSError, ValueError):
        return ["pbx"] if shutil.which("pbx") else []


def _profil_ppa_ecrire(mots):
    os.makedirs(os.path.dirname(PROFIL_PPA), exist_ok=True)
    with open(PROFIL_PPA, "w") as f:
        f.write(" ".join(shlex.quote(m) for m in mots) + "\n")


def banc_args(args):
    """osmo-banc-args.sh for the PPA bench: lire, profil, vocodeur rom|libre|aucune,
    telephone osmocom|ccch_scan, ecrire MOTS, reset. Returns its text."""
    mots = profil_ppa()
    v = args[0] if args else "lire"
    rom_de = {b: a for a, b in PPA_ROM.items()}
    rom_de["--rom-libre"] = "libre"
    if v == "lire":
        voc = next((rom_de[m] for m in mots if m in rom_de), "rom")
        return "ms=%s voc=%s asm=non" % ("ccch_scan" if "ccch_scan" in mots else "osmocom", voc)
    if v == "profil":
        return " ".join(shlex.quote(m) for m in mots)
    if v == "vocodeur" and len(args) > 1 and args[1] in PPA_ROM:
        mots = [m for m in mots if m not in rom_de]
        if args[1] != "rom":
            mots.insert(0, PPA_ROM[args[1]])
    elif v == "telephone" and len(args) > 1:
        mots = [m for m in mots if m not in ("ccch_scan", "mobile")]
        if args[1] == "ccch_scan":
            mots.append("ccch_scan")
    elif v == "ecrire":
        mots = list(args[1:])
    elif v == "reset":
        mots = ["pbx"] if shutil.which("pbx") else []
    else:
        return "banc_args : %s ignore sur le banc du PPA\n" % " ".join(args)
    _profil_ppa_ecrire(mots)
    return "osmo-all %s\n" % " ".join(shlex.quote(m) for m in mots)


C123_GTK = os.path.join(GTK_REPO, "tools", "osmo-c123-gtk.py")


# display names of the osmocom-bb boards (the LIST of boards is read from the disk; a board
# missing here is shown under its directory name)
FW_MODELES = {"magnetite": "FreeCalypso Magnetite (vrai firmware TI du Motorola C139)",
              "compal_e88": "Motorola C115/C117/C118/C121/C123", "compal_e86": "Motorola C139/C140",
              "compal_e99": "Motorola C155", "gta0x": "Openmoko GTA01/GTA02", "pirelli_dpl10": "Pirelli DP-L10",
              "se_j100": "Sony Ericsson J100i", "fcdev3b": "FreeCalypso FCDEV3B", "gtm900b": "Huawei GTM900-B",
              "mt62xx": "MediaTek MT62xx"}


MG_SH = outil("scripts/magnetite-c139.sh", "magnetite")


if not os.path.exists(MG_SH) and os.path.exists(os.path.join(SCRIPTS, "magnetite-c139.sh")):
    MG_SH = os.path.join(SCRIPTS, "magnetite-c139.sh")


MG_DEMARRAGE = outil("tools/osmo-demarrage-magnetite.sh", "magnetite")


MG_IMG = os.path.join(GSM_ROOT, "firmware", "magnetite", "c139-flash.img")


MG_PID = "/dev/shm/magnetite/qemu.pid"


# its OWN screen and keypad: the defaults of magnetite-c139.sh (/dev/shm/calypso_lcd,
# /tmp/calypso_keys.sock) are those of instance 1 of the bench, which may be running
MG_ENV = {"CALYPSO_LCD_SHM": "/dev/shm/calypso_lcd_magnetite", "CALYPSO_KEYS_SOCK": "/tmp/calypso_keys_magnetite.sock"}


CORE_LOGS = os.environ.get("OSMO_CORE_LOGS", "/var/log/osmocom")


# name, process (comm, 15 characters at most for pgrep -x), VTY port (0: none)
CORE = (("HLR", "osmo-hlr", 4258), ("MSC", "osmo-msc", 4254), ("BSC", "osmo-bsc", 4242),
        ("STP", "osmo-stp", 4239), ("MGW", "osmo-mgw", 4243), ("SGSN", "osmo-sgsn", 4245),
        ("GGSN", "osmo-ggsn", 4260), ("PCU", "osmo-pcu", 4240), ("BTS", "osmo-bts-trx", 4241),
        ("SIP", "osmo-sip-connector", 4256), ("SMSC", "proto-smsc-daemon", 0), ("PBX", "asterisk", 0))
