#!/usr/bin/env bash
# osmo-gtk-instances.sh - the phones added to the PPA bench, for osmo-gtk (tab Mobile, L23).
#
# [2026-12-11] The fleet module (osmo-ms-ajouter.sh, osmo-firmware-seul.sh) runs each phone through
# /opt/GSM/c54x_exe/run.sh, which the PPA does not install. The PPA bench adds a phone with
# « interface instance N dspcon|qosmocon|mobile|CMD » (N = 2..6: its /dev/shm/calypsoN, its BSP
# port, its L1CTL socket /tmp/osmocom_l2_N, its VTY 4247+100*(N-1), its IMSI). This script keeps
# the verbs of those two scripts, so the window calls it the same way, and runs every program of
# an instance detached (msN-dsp, msN-arm, msN-l23; OSMO_INSTANCES_TMUX=1: tmux « osmo-instances »), its
# output in /tmp/osmo-all/msN-*.log.
#
#   lancer N APP [L1] [VOC] [MODELE/FICHIER]   DSP + ARM (+ APP: mobile, ccch_scan..., aucun)
#   changer N APP|aucune [VOC]                  only the layer 2/3 of instance N
#   arreter N | retirer N | retirer tous       stops instance N (or all of them)
#   ajouter [--sans-ecran] [--firmware M/F]    the first free instance, with a mobile
#   l1 N | l23 N                                state: qemu|arret ; the program of layer 2/3|aucune
#   start MODELE FICHIER  (OSMO_FW_INSTANCE=N)  a firmware alone, no layer 2/3
#   stop | status         (OSMO_FW_INSTANCE=N)
#   abonnes [N]                                 the HLR subscribers of instances 2..N (default 6)
#   liste                                       the firmwares of $GSM_ROOT/firmware (board/, magnetite/)
set -u
S=osmo-instances
LOGS="${OSMO_ALL_DIR:-/tmp/osmo-all}"
GSM_ROOT="${GSM_ROOT:-/opt/GSM}"
BOARDS="$GSM_ROOT/firmware/board"
MAGNETITE="${FIRMWARE_MAGNETITE:-$GSM_ROOT/firmware/magnetite}"    # FreeCalypso Magnetite flash images (*.img)
MIN=2 MAX=6

dire()  { printf '[instances] %s\n' "$*"; }
rater() { printf '[instances] %s\n' "$*" >&2; exit 1; }
num()   { case "${1:-}" in [2-6]) ;; *) rater "instance $1 : de $MIN a $MAX (1 est le banc : osmo-all)" ;; esac; }

# [2026-12-17] NO TMUX BY DEFAULT. A program of an instance wrote its traces through « | tee » into a
# tmux pane; tmux (18 % of a core, on the core of the instance's real-time DSP) did not drain the
# pipe fast enough, the DSP blocked in write() and fell behind the air clock (calypso_horloge) by
# ~10 frames a second, then caught up ~190 frames at once: the TCH of 190001 broke, and after the
# call the mobile never found the cell again (FBSB 255). Each program now runs detached
# (setsid), its output straight to its log, its pid in $LOGS/msN-W.pid. OSMO_INSTANCES_TMUX=1: the
# tmux session « osmo-instances » as before.
TMUX_ON="${OSMO_INSTANCES_TMUX:-0}"

if [ "$TMUX_ON" = 1 ]; then
fenetres() { tmux list-windows -t "$S" -F '#{window_name} #{pane_dead} #{pane_current_command}' 2>/dev/null; }
tuer()     { tmux kill-window -t "$S:$1" 2>/dev/null; true; }
else
# "name dead program", as tmux list-windows gave it
fenetres() {
    local f w pid prog
    for f in "$LOGS"/ms*-*.pid; do
        [ -f "$f" ] || continue
        w="$(basename "$f" .pid)"; read -r pid prog < "$f" 2>/dev/null || continue
        if kill -0 "$pid" 2>/dev/null; then echo "$w 0 ${prog:-?}"; else echo "$w 1 ${prog:-?}"; fi
    done
}
tuer() {
    local f="$LOGS/$1.pid" pid prog
    [ -f "$f" ] || return 0
    read -r pid prog < "$f" 2>/dev/null
    if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
        kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
        for _ in $(seq 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
        kill -KILL -- "-$pid" 2>/dev/null || true
    fi
    rm -f "$f"; true
}
fi
vivante()  { fenetres | awk -v w="$1" '$1==w && $2==0 {f=1} END {exit !f}'; }

# one program of instance N: interface instance N ARGS, its output to a log
fenetre() {
    local w="$1"; shift
    mkdir -p "$LOGS"
    tuer "$w"
    if [ "$TMUX_ON" = 1 ]; then
        local cmd; cmd="${INST_ENV:+env $INST_ENV }interface instance $(printf '%q ' "$@") 2>&1 | tee $(printf '%q' "$LOGS/$w.log")"
        if tmux has-session -t "$S" 2>/dev/null; then tmux new-window -d -t "$S" -n "$w" "$cmd"
        else tmux new-session -d -s "$S" -n "$w" "$cmd"; fi
        tmux set-option -t "$S" remain-on-exit on >/dev/null 2>&1
        return
    fi
    # its own session (setsid): tuer stops the whole group; stdin from /dev/null, no terminal
    local -a e=(); [ -n "${INST_ENV:-}" ] && read -r -a e <<< "$INST_ENV"
    setsid env "${e[@]}" interface instance "$@" < /dev/null > "$LOGS/$w.log" 2>&1 &
    echo "$! ${2:-?}" > "$LOGS/$w.pid"
}

# the arguments of qosmocon for a firmware MODELE/FICHIER (none: the bench's layer1)
args_arm() {
    local mf="${1:-}" m f
    [ -n "$mf" ] || return 0
    m="${mf%%/*}" f="${mf#*/}"
    if [ "$m" = magnetite ]; then
        # the firmware writes its flash: a copy, OUTSIDE /dev/shm (the instance's own /dev/shm is
        # another mount: a path there is not the host's)
        local src="$MAGNETITE/$f" img="$LOGS/ms$N-flash.img"
        [ -f "$src" ] || rater "image flash absente : $src"
        mkdir -p "$LOGS" && cp "$src" "$img"
        printf '%s\n' -n -- -cpu ti925t -drive "if=pflash,file=$img,format=raw"
        return 0
    fi
    local p="$BOARDS/$m/$f"
    [ -f "$p" ] || rater "firmware absent : $p"
    case "$p" in *.elf) [ -f "${p%.elf}.bin" ] && p="${p%.elf}.bin" ;; esac
    printf '%s\n' -m romload -i 100 "$p"
}

demarrer() {   # N APP MODELE/FICHIER
    N="$1"; local app="$2" mf="${3:-}" a=()
    command -v interface >/dev/null || rater "interface absent (paquet osmo-banc-interface)"
    interface status >/dev/null 2>&1 || dire "interface ne tourne pas : sudo interface (ou « Demarrer le banc »)"
    local out; out="$(args_arm "$mf")" || exit 1
    [ -n "$out" ] && mapfile -t a <<< "$out"
    INST_ENV=""
    case "$mf" in magnetite/*)
        # [2026-12-11] THE TI FIRMWARE (FreeCalypso Magnetite), as it registered on 2026-12-03
        # (osmo-operator osmo-firmware-seul.sh, flash mode): its SIM is the instance's (IMSI +N-1,
        # Ki byte 15 = N, subscriber created in the HLR by « interface instance N abonne »); the BSP
        # follows the TI tasks (MS_MAGNETITE) and catches up with the BTS it falls behind at boot
        # (CALYPSO_BSP_RATTRAPE); no ROM vocoder, no voice port (signalling only, in real time).
        # [2026-12-13] CALYPSO_TPU_DSP_EN_RELU, as osmo-firmware-seul.sh sets it: the TI layer 1 reads
        # DSP_EN back in a loop after setting it; without it the firmware hangs there now and then
        # (keypad dead, DSP at 0 instruction per frame, « Searching » for ever). Registered with it on
        # the PPA bench (instance 2, LOCATION UPDATING ACCEPT, TMSI) one minute after the start.
        local sim; sim="$(interface instance "$N" abonne)" || dire "instance $N : abonne HLR non cree : le reseau refusera la SIM"
        INST_ENV="MS_MAGNETITE=1 CALYPSO_BSP_RATTRAPE=1 CALYPSO_TI_VOCODEUR_OFF=1 CALYPSO_VSP=0 CALYPSO_TPU_DSP_EN_RELU=1 CALYPSO_LCD=c139${sim:+ CALYPSO_SIM_CFG=$sim}${OSMO_FW_ENV:+ $OSMO_FW_ENV}" ;;
    esac
    # [2026-12-17] THE ROM OF THE BENCH, NOT THE TI DUMP OF THE CACHE. The bench phone (instance 1)
    # runs on the free ROM (osmocom --rom-free: dspcon -r .../rom-libre/images) and calls under
    # A5/1; an instance on ~/.cache/dspcon/rom (the TI mask ROM) lost the cell after its ciphered
    # SDCCH (FIRE KO, FBSB 255 for ever) and 190001 could neither call nor be called. Order:
    # DSPCON_ROM, the -r of the bench's dspcon, the free ROM, the cache.
    local rom="${DSPCON_ROM:-}" r=()
    # [2026-12-20] EXCEPT THE TI FIRMWARE: Magnetite loads its own DSP boot code and patches, written
    # for TI's mask ROM. On the free ROM the DSP derails at its first frame ("[deraille] DSP executing
    # 0x0000", then 0 instruction per frame): no radio, « Searching » for ever. It takes TI's dump
    # (dspcon --dl-rom-web: ~/.cache/dspcon/rom), whatever the bench runs on; DSPCON_ROM_TI names another.
    case "$mf" in magnetite/*)
        rom=""
        # DSPCON_ROM_TI is taken as given when it holds a ROM at all (to try another ROM under TI's firmware)
        [ -n "${DSPCON_ROM_TI:-}" ] && [ -s "$DSPCON_ROM_TI/calypso_dsp.PROM0.bin" ] && rom="$DSPCON_ROM_TI"
        local d; [ -n "$rom" ] || for d in "$HOME/.cache/dspcon/rom" /root/.cache/dspcon/rom \
                          ${SUDO_USER:+"$(getent passwd "$SUDO_USER" | cut -d: -f6)/.cache/dspcon/rom"}; do
            [ -n "$d" ] && [ -s "$d/calypso_dsp.PROM1.bin" ] && { rom="$d"; break; }
        done
        [ -n "$rom" ] || rater "Magnetite : la ROM DSP de TI manque (sudo dspcon --dl-rom-web) ; la ROM libre ne porte pas le firmware TI" ;;
    esac
    if [ -z "$rom" ]; then
        local p; for p in $(pgrep -x dspcon 2>/dev/null); do
            local c; c="$(tr '\0' ' ' < "/proc/$p/cmdline" 2>/dev/null)"
            case "$c" in *" -s "*) continue ;; esac            # an instance, not the bench
            rom="$(sed -n 's/.* -r \([^ ]*\).*/\1/p' <<< "$c")"; [ -n "$rom" ] && break
        done
    fi
    [ -z "$rom" ] && [ -d "$GSM_ROOT/c54x_exe/rom-libre/images" ] && rom="$GSM_ROOT/c54x_exe/rom-libre/images"
    [ -z "$rom" ] && rom="$HOME/.cache/dspcon/rom"
    [ -d "$rom" ] && r=(-r "$rom")
    fenetre "ms$N-dsp" "$N" dspcon "${r[@]}"
    for _ in $(seq 30); do ss -lxH 2>/dev/null | grep -qw -- "/tmp/calypso_dsp$N.sock" && break; sleep 0.5; done
    fenetre "ms$N-arm" "$N" qosmocon "${a[@]}"
    [ -n "$mf" ] && echo "$mf" | tr / ' ' > "$LOGS/ms$N-firmware" 2>/dev/null
    INST_ENV=""
    case "$app" in aucun|aucune|"") ;; *) sleep 3; fenetre "ms$N-l23" "$N" "$app" ;; esac
    dire "instance $N : ${mf:-layer1 du banc}${app:+, $app} (journaux $LOGS/ms$N-*.log)"
}

arreter() {
    local n="$1"
    for w in l23 arm dsp; do tuer "ms$n-$w"; done
    dire "instance $n arretee"
}

v="${1:-}"; shift || true
case "$v" in
    lancer)  num "${1:-}"; arreter "$1" >/dev/null; demarrer "$1" "${2:-mobile}" "${5:-}" ;;
    changer) # changer N APP|aucune [ARGS...]; INSTANCE_HOME=DIR: the HOME of the program (osmo-web: the visitor's)
             num "${1:-}"; N="$1"; shift; tuer "ms$N-l23"
             case "${1:-aucune}" in aucun|aucune) dire "instance $N : plus de couche 2/3" ;;
                 *) INST_ENV="${INSTANCE_HOME:+HOME=$INSTANCE_HOME}"; fenetre "ms$N-l23" "$N" "$@"; INST_ENV=""
                    dire "instance $N : $*" ;; esac ;;
    arreter) num "${1:-}"; arreter "$1" ;;
    retirer) if [ "${1:-}" = tous ]; then
                 if [ "$TMUX_ON" = 1 ]; then tmux kill-session -t "$S" 2>/dev/null
                 else for n in $(seq $MIN $MAX); do for w in l23 arm dsp; do tuer "ms$n-$w"; done; done; fi
                 dire "toutes les instances arretees"
             else num "${1:-}"; arreter "$1"; fi ;;
    ajouter) mf=""; while [ $# -gt 0 ]; do case "$1" in --firmware) mf="${2:-}"; shift ;; esac; shift; done
             for n in $(seq $MIN $MAX); do
                 vivante "ms$n-arm" || ss -lxH 2>/dev/null | grep -qw -- "/tmp/osmocom_l2_$n" || { demarrer "$n" mobile "$mf"; exit 0; }
             done
             rater "les instances $MIN a $MAX sont prises" ;;
    # the state from the sockets (as interface instance N does): readable without root, whoever started it
    l1)      num "${1:-}"; ss -lxH 2>/dev/null | grep -qw -- "/tmp/osmocom_l2_$1" && echo qemu || echo arret ;;
    l23)     num "${1:-}"; if ss -ltnH 2>/dev/null | grep -q "127.0.0.1:$((4247 + 100 * ($1 - 1))) "; then echo mobile
             else fenetres | awk -v w="ms$1-l23" '$1==w && $2==0 {print $3; f=1} END {if (!f) print "aucune"}'; fi ;;
    start)   N="${OSMO_FW_INSTANCE:-4}"; num "$N"; [ -n "${1:-}" ] && [ -n "${2:-}" ] || rater "usage : start MODELE FICHIER"
             arreter "$N" >/dev/null; demarrer "$N" aucun "$1/$2" ;;
    stop)    N="${OSMO_FW_INSTANCE:-4}"; num "$N"; arreter "$N" ;;
    status)  N="${OSMO_FW_INSTANCE:-4}"; num "$N"; interface instance "$N"; fenetres | grep "^ms$N-" || true ;;
    abonnes) # the HLR subscribers of instances 2..N (default 6), as osmo-operator's plan: interface instance N abonne
             for n in $(seq $MIN "${1:-$MAX}"); do interface instance "$n" abonne >/dev/null || rater "instance $n : abonne non cree"; done
             dire "abonnes des instances $MIN a ${1:-$MAX} dans le HLR" ;;
    liste)   # model, program, variant, path, launchable, note (the columns of osmo-firmware-seul.sh liste)
             for p in "$BOARDS"/*/*.highram.elf; do [ -f "$p" ] || continue
                 m="$(basename "$(dirname "$p")")"; a="$(basename "$p" .highram.elf)"
                 printf '%s\t%s\thighram\t%s\toui\t\n' "$m" "$a" "$p"; done
             for p in "$MAGNETITE"/*.img; do [ -f "$p" ] || continue
                 printf 'magnetite\tmagnetite\tflash\t%s\toui\tFreeCalypso TI (C139)\n' "$p"; done ;;
    *) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
