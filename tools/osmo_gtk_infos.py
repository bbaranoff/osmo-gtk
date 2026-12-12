# osmo_gtk_infos.py - the page Infos: the machine and its services, as text.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import subprocess

from osmo_gtk_banc import CORE, ETAPES, GSM_ROOT, GTK_REPO, INTERFACE_DIR, NO_RF, OPERATOR, OSMO_ALL_DIR, REPO, RUN_SH, SCRIPTS  # noqa: E402
from osmo_gtk_catalogues import C54X, START_CONFIG_SH, _start_config  # noqa: E402
from osmo_gtk_procs import pid_de, port_mobile, snr_du_banc  # noqa: E402


def _cmd(argv, timeout=10):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).rstrip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return "(%s : %s)" % (argv[0], e)


def _lire(f):
    try:
        with open(f) as h:
            return h.read().rstrip()
    except OSError:
        return None


def infos_texte():
    s = []

    def titre(t):
        s.append("\n══ %s %s" % (t, "═" * max(0, 70 - len(t))))
    titre("MACHINE")
    s.append(_cmd(["bash", "-c", "lscpu | grep -E '^(Model name|CPU\\(s\\)|Thread|Core|Socket|CPU max MHz|CPU min MHz)'"]))
    gov = _lire("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    s.append("governor cpu0 : %s   profil : %s" % (gov, _cmd(["powerprofilesctl", "get"], 3)))
    s.append("frequences actuelles (MHz) : " + " ".join(
        str(int(int(_lire("/sys/devices/system/cpu/cpu%d/cpufreq/scaling_cur_freq" % c) or 0) / 1000))
        for c in range(os.cpu_count() or 1)))
    s.append(_cmd(["bash", "-c", "uptime; free -h | head -2; df -h /opt /tmp /dev/shm 2>/dev/null"]))
    t = _cmd(["bash", "-c", "sensors 2>/dev/null | grep -E 'Tctl|edge' | head -3"], 5)
    if t:
        s.append(t)

    titre("ISOLATION DES CPUS (c54x_exe/isoler.sh)")
    env = _lire("/run/c54x-isol.env")
    s.append(env if env else "inactive (./isoler.sh on pour reserver les cpus du banc)")
    s.append("isoles au boot : %s" % (_lire("/sys/devices/system/cpu/isolated") or "aucun"))

    if os.path.exists(RUN_SH):            # the budget was computed by run.sh (bench from before)
        titre("BUDGET DU DSP (INSNS)")
        s.append(_cmd(["bash", "-c", "eval \"$(sed -n '/^insns_auto() {/,/^}/p' '%s')\"; . /run/c54x-isol.env 2>/dev/null; "
                       "RT_CPUS_DSP=\"${ISOL_CPUS_DSP:-}\" insns_auto" % RUN_SH.replace("'", "")]) +
                 " instructions C54x par trame  (frequence max du cpu du DSP / nproc x 4,615 ms ; plafond, le DSP s'arrete a IDLE)")
    s.append("nproc --all : %s" % _cmd(["nproc", "--all"]))

    titre("CHAINE (osmo-all %s, interface %s)" % (OSMO_ALL_DIR, INTERFACE_DIR))
    for n in ("dsp", "qemu", "osmocon", "mobile", "transceiver", "pont", "air", "rvinterf"):
        p = pid_de(n)
        if p or n in ETAPES:
            aff = _cmd(["taskset", "-cp", str(p)]).split(":")[-1].strip() if p else "-"
            s.append("%-12s %s  cpus %s" % (n, ("pid %d" % p) if p else "arrete", aff))
    snr = snr_du_banc()
    s.append("SNR du banc : %s" % ("%g dB" % snr if snr is not None else "-"))

    titre("SERVICES")
    unites = ["osmo-banc", "osmo-lte", "osmo-multi", "osmo-fft-snap", "osmo-egprs-web", "c54x-garde"] + \
             [p for _n, p, _v in CORE]
    etats = _cmd(["systemctl", "is-active"] + unites).splitlines()
    for u, e in zip(unites, etats + [""] * len(unites)):
        s.append("%-22s %s" % (u, e))

    titre("COEUR : PORTS VTY")
    ss = _cmd(["ss", "-ltn"])
    for nom, proc, port in CORE:
        if port:
            s.append("%-5s %-20s %5d  %s" % (nom, proc, port, "ecoute" if ":%d " % port in ss else "-"))
    s.append("mobile VTY %d  %s" % (port_mobile(), "ecoute" if ":%d " % port_mobile() in ss else "-"))

    titre("PLAN RADIO (/etc/osmocom/radio-plan.env)")
    s.append(_lire("/etc/osmocom/radio-plan.env") or "-")

    titre("CONFIGURATION DE DEMARRAGE")
    sc = _start_config()
    s.append("%s : %s" % (sc, "present" if os.path.exists(sc) else "absent"))
    if os.path.exists(sc):
        s.append("commande : " + _cmd(["bash", START_CONFIG_SH, "--print", sc]))

    titre("VERSIONS")
    for d in (REPO, GTK_REPO, OPERATOR, NO_RF, SCRIPTS, C54X, os.path.join(GSM_ROOT, "qosmo"),
              os.path.join(GSM_ROOT, "osmocom-bb")):
        if os.path.isdir(os.path.join(d, ".git")):
            # a tree owned by another account (root's, read as osmocom) is still READ: without this
            # git answers "detected dubious ownership" instead of the version
            s.append("%-34s %s" % (d, _cmd(["git", "-c", "safe.directory=" + d, "-C", d, "log", "-1",
                                            "--format=%h %ad %s", "--date=short"])))
    s.append("noyau : " + _cmd(["uname", "-r"]))

    titre("COMMANDES UTILES")
    s.append("constellation | iq-visual          cette fenetre\n"
             "c54x_exe/isoler.sh on|off|status   les cpus reserves\n"
             "start.sh --configure               le menu de demarrage (onglet Kconfig ici)\n"
             "make menuconfig | make iso         build (onglet Kconfig, « Build et ISO »)\n"
             "banc-trx | banc-mobile | banc-rssi les chaines Calypso ; c123 la fenetre du telephone")
    return "\n".join(s).lstrip() + "\n"
