#!/usr/bin/python3
# osmo-ms-pont.py - CONSTELLATION: THE BENCH IN ONE WINDOW, FROM ITS AIR. It
# STARTS the bench (or the chain alone), SHOWS its air (constellation, I/Q),
# its core network, its mobile, and INSTALLS it.
#
#   osmo-gtk / constellation / iq-visual / osmo-ms-pont   the same window (links;
#                                data/desktop/osmo-gtk.desktop, pinned in the dock)
#   osmo-gtk --onglet Kconfig    opens on a page, named by its identifier (Air, Core,
#                                L23, Journaux, Kconfig, Tests, Mobile, Reseau,
#                                Telephones, Trunk SIP, Notebooks, Wiki, Infos,
#                                Installation, Etat, Trames, FFT, Puces, Network
#                                Monitor) or by the name the column shows
#                                ("Coeur de reseau", "Vue d ensemble"...)
#   osmo-ms-pont                 the window; "Demarrer le banc" starts the bench
#   osmo-ms-pont --demo          the window fed with random bursts (no chain)
#   OSMO_MS_PONT_PORT=6790       UDP port of the air (copy of the bridge)
#
# THE LAYOUT (2026-12-04; the look is tools/osmo_gtk_style.py, the column
# tools/osmo_gtk_nav.py). Three fixed bands around the page:
#   - on top, THE BAR OF THE BENCH: "Demarrer le banc", "Arreter", then one button
#     that says the settings of the next start ("osmocom · ROM · A5/1") and opens
#     them (phone of the bench, vocoder, ciphering) with the other starts (for
#     Magnetite, the chain alone and its stop); the state of each process of the
#     chain; the last line the window's commands wrote; the root state;
#   - on the left, THE PAGES, grouped by what one comes to do: Radio (Air,
#     Spectres, Trames), Reseau (Coeur de reseau, WAN et LoRa, Trunk SIP), Mobiles
#     emules (Telephones emules, Couche 2/3, Puces du telephone), Vrais telephones
#     (Invitations et comptes, Network Monitor), Banc (Vue d ensemble, Machine et
#     services, Journaux), Construire (Configuration, Installation, Tests),
#     Documentation (Wiki, Notebooks);
#   - at the bottom, the 8 timeslots of the cell.
# Every page has the same frame: a title line (name, what it is for), one margin,
# its row of controls first, and it scrolls on its own. The window is dark: the
# plots, logs, consoles and schematics share one instrument surface.
#
# THE FULL START. "Demarrer le banc" runs launch.sh --service, as the
# launcher's "run standalone": osmo-banc.service brings up the whole bench
# (core network, chain, mobile, bridge; pont_dsp.py copies its bursts to udp
# 6790 by itself). "Arreter" stops osmo-banc.service, then runs run.sh --stop
# (for a chain started alone). "Demarrer la chaine seule" keeps the
# former start, below.
#
# THE CHAIN ALONE. "Demarrer la chaine seule" executes the steps of c54x_exe/run.sh WITHOUT the
# mobile (no layer 2/3): 1. c54x_exe --arm (the C54x DSP, TI mask-ROM),
# b. the noise injector (only if BRUIT_MODE is set), 2. qosmo (the ARM +
# osmocom-bb layer 1), 3. osmocon (romload, L1CTL relay), 5. pont_dsp.py
# (PONT=1, the bridge: BTS bursts -> DSP; it does not need the mobile).
# The state of each process is read from the
# pid files of RUNDIR (/tmp/c54x-pont), as ./run.sh --status does. run.sh
# needs root (SCHED_FIFO, taskset, /dev/shm): started as a user, the window
# asks for the root password ONCE (pkexec, see HELPER) and runs every root
# action through that one helper.
#
# ITS AIR. The bridge it launched is given one more copy port
# (PONT_DSP_COPIES = "6762 <port>", pont/trx.py): every downlink burst it
# hands to the DSP, and every uplink burst it sends to the BTS (marked 0xA5),
# also arrives here: tn, fn (big endian), rssi, marker, then the 148 bits.
# The window rebuilds the I/Q the DSP receives with THE SAME modulator as the
# BSP (qosmo calypso_gmsk.c: GMSK BT 0.3, 1 sample per symbol at instant 0.5,
# widening a = 0.3, calypso_bsp.c nb_moduler), adds white noise at the SNR of
# the bench (CALYPSO_BSP_SNR_DB of the running c54x_exe, else the slider), then
# receives it like a demodulator: derotation by j^-k, channel estimate on the
# training sequence (least squares), and shows:
#   - the constellation (derotated, normalised by the channel: two clouds at
#     +-1, stretched by the GMSK intersymbol interference), DL or UL;
#   - the eye diagram (real part, 8 samples per symbol);
#   - the I/Q of the last burst of EACH direction, both from the middle line:
#     the MS (uplink) above, drawn upwards, the BTS (downlink) below, drawn
#     downwards; training sequence highlighted;
#   - the correlation with the training sequence (lag -> TOA);
#   - the TDMA grid: 8 timeslots x the 51 frames of the multiframe, coloured by
#     burst type (FB, SB, NB per TSC, access burst, other);
#   - SNR and EVM measured on the training sequence, bursts per second.
# A burst seen here is the bridge's burst; its I/Q is MODELLED, not read in the
# DSP memory (the C54x DARAM is not exported).
#
# THE TABS: Air, Core, L23, Journaux (the logs: dsp, qemu, osmocon, mobile,
# pont, vsp, gdb...; the ARM <-> DSP mailbox, CALYPSO_MAILBOX=1; each Osmocom
# daemon, its file or its journal; osmo-banc, osmo-lte), Kconfig (start.sh --configure and make menuconfig,
# the kernel menu in GTK, kconfiglib), Tests (DSP replay, ROM, TOA, TCH/H;
# $GSM_ROOT/tests: banc-max and each of its rungs, pytest; TTCN-3 suites through
# scripts/ttcn.sh; checks/*), Notebooks (wiki/*.ipynb, runnable cell by cell), Wiki (README,
# wiki/*.md, c54x_exe docs), Infos (machine, isolation, DSP budget, chain,
# services, ports, radio plan, versions), Installation.
# "Mobile" (also --onglet Firmware, the tab merged into it): one more emulated phone on
# the air of the running bench. ONE launcher: the phone model and the firmware, picked in
# two lists read from $GSM_ROOT/firmware/board and the FreeCalypso Magnetite images
# (tools/osmo-firmware-seul.sh liste), the instance, the layer-2/3 program (mobile,
# ccch_scan... over a layer1: tools/osmo-ms-ajouter.sh; "aucun": the firmware alone, as
# banc-rssi: tools/osmo-firmware-seul.sh) and the vocoder (ROM by default for a mobile on
# a layer1, gapk by default for Magnetite, greyed when nothing speaks); "Ajouter un
# telephone" (one more phone with its own SIM); the phone shown with its live screen and,
# next to it, the log picked in "Journal": osmocon (the firmware) or the layer 2/3;
# Magnetite installed from there (addition.sh --magnetite).
# "Installation" (last): the steps of install.sh (--list), their
# state (--check), and buttons: check, install the selected step (--only),
# reinstall it (--only --reinstall), simulate everything (--dry-run), install
# everything; as root through the window's helper, the output in the tab.
# "Air": the plots above. "Core": the network daemons (HLR, MSC,
# BSC, STP, MGW, SGSN, GGSN, PCU, BTS, SIP; same list and VTY ports as
# tools/conky-osmo-status.sh core), their state, a VTY console on the one
# selected and its log: OSMO_CORE_LOGS/<daemon>.log (default /var/log/osmocom)
# when readable, else its systemd journal (journalctl -u, group adm). "L23": the osmocom-bb mobile
# (layer 2/3, step 4 of run.sh, which "Demarrer la chaine" leaves out): start
# it on the running chain, stop it, its log ($RUNDIR/mobile.log) and its VTY
# (the bind port of $MOBILE_CFG, default 4247).
#
# [2026-12-12] SPLIT: this file is only the command; the window is osmo_gtk_fenetre.py, each page
# osmo_gtk_page_<page>.py, the rest osmo_gtk_<subject>.py (banc, procs, journaux, catalogues, markdown, infos,
# gmsk, air, migration), all next to it.
import os
import sys

# the modules of the window, next to this file - found through the real path, since osmo-gtk is a
# symbolic link to it
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import argparse
import signal

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk  # noqa: E402

from osmo_gtk_fenetre import Fenetre  # noqa: E402
from osmo_gtk_migration import _role, rapport_migration  # noqa: E402


def main():
    if "--migration" in sys.argv[1:]:
        rapport_migration()
        return
    ap = argparse.ArgumentParser(description="constellation : le banc (demarrage, air I/Q, coeur, mobile L23, installation)")
    ap.add_argument("--demo", action="store_true", help="rafales aleatoires, sans la chaine")
    ap.add_argument("--migration", action="store_true", help="ce qui suit le PPA et ce qui ne le suit pas, puis sort")
    ap.add_argument("--onglet", help="page ouverte, par son identifiant (Air, Core, L23, Journaux, Kconfig, Tests, Trames, FFT, Puces, Mobile, Reseau, "
                    "Telephones, Trunk SIP, Notebooks, Wiki, Infos, Installation, Etat, Network Monitor) ou par le nom affiche")
    a = ap.parse_args()
    _role("osmo-gtk : la fenêtre du banc - l'air, le réseau, les mobiles, l'installation")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    GLib.set_prgname("osmo-ms-pont.py")
    f = Fenetre(a.demo)
    # [2026-12-04] the window can be driven from outside: tools/osmo-gtk-presentation.py shows
    # its pages one by one on the instance that runs (osmo_gtk_pilote.py, a socket per process)
    try:
        import osmo_gtk_pilote
        f.pilote = osmo_gtk_pilote.Pilote(f)
    except (ImportError, OSError) as e:
        print("osmo-gtk : pas de pilotage de l exterieur (%s)" % e, file=sys.stderr)
    if a.onglet:
        # the identifier of the page or the name it shows; "Firmware" is the page Mobile (merged)
        i = f.onglets.trouver(a.onglet.lower().replace("firmware", "mobile"))
        if i >= 0:
            f.onglets.set_current_page(i)
    Gtk.main()


if __name__ == "__main__":
    main()
