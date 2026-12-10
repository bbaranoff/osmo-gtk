#!/bin/bash
# osmo-gtk-telephone.sh - the phone of the migrated bench, in the background, for the osmo-gtk window.
#
#   osmo-gtk-telephone.sh start     dspcon, then qosmocon, then mobile, each with its log and pid
#   osmo-gtk-telephone.sh stop      the three, in the reverse order
#   osmo-gtk-telephone.sh status
#
# The commands are those of the PPA packages (c54x-exe: dspcon, qosmo: qosmocon, osmocom-bb-host:
# mobile), run as a terminal runs them, with their defaults: dspcon on the ROM of $GSM_ROOT (else
# ~/.cache/dspcon/rom), qosmocon with the firmware of the bench, mobile with its configuration.
# Logs in $LOGS (default /tmp/calypso/logs: dsp.log, osmocon.log, mobile.log), pids in $RUNDIR.
# DSPCON_ARGS, QOSMOCON_ARGS, MOBILE_ARGS: more arguments (e.g. DSPCON_ARGS="-r <ROM dir>").
set -u
LOGS="${LOGS:-/tmp/calypso/logs}"
RUNDIR="${RUNDIR:-/tmp/osmo-gtk-telephone}"
mkdir -p "$LOGS" "$RUNDIR"

vivant() { local p; p="$(cat "$RUNDIR/$1.pid" 2>/dev/null)" && [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }

lancer() {   # name, log, command...
    local nom="$1" log="$2"; shift 2
    if vivant "$nom"; then echo "$nom : tourne deja (pid $(cat "$RUNDIR/$nom.pid"))"; return 0; fi
    command -v "$1" >/dev/null 2>&1 || { echo "$nom : commande $1 introuvable (paquet du PPA non installe ?)" >&2; return 1; }
    setsid "$@" </dev/null >>"$LOGS/$log" 2>&1 &
    echo $! >"$RUNDIR/$nom.pid"
    sleep 1
    if vivant "$nom"; then echo "$nom : demarre (pid $!, journal $LOGS/$log)"
    else echo "$nom : arrete aussitot, voir $LOGS/$log" >&2; tail -5 "$LOGS/$log" >&2; return 1; fi
}

arreter() {
    local nom="$1" p
    p="$(cat "$RUNDIR/$nom.pid" 2>/dev/null)"
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
        kill -TERM -- "-$p" 2>/dev/null || kill -TERM "$p" 2>/dev/null
        for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$p" 2>/dev/null || break; sleep 0.3; done
        kill -0 "$p" 2>/dev/null && { kill -KILL -- "-$p" 2>/dev/null || kill -KILL "$p" 2>/dev/null; }
        echo "$nom : arrete"
    else
        echo "$nom : ne tournait pas"
    fi
    rm -f "$RUNDIR/$nom.pid"
}

case "${1:-status}" in
    start)
        # shellcheck disable=SC2086
        lancer dspcon dsp.log dspcon ${DSPCON_ARGS:-} || exit 1
        # shellcheck disable=SC2086
        lancer qosmocon osmocon.log qosmocon ${QOSMOCON_ARGS:-} || exit 1
        # shellcheck disable=SC2086
        lancer mobile mobile.log mobile ${MOBILE_ARGS:-} || exit 1 ;;
    stop)
        arreter mobile; arreter qosmocon; arreter dspcon ;;
    status)
        for n in dspcon qosmocon mobile; do
            if vivant "$n"; then echo "$n : tourne (pid $(cat "$RUNDIR/$n.pid"))"; else echo "$n : arrete"; fi
        done ;;
    *)
        sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
