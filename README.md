# osmo-gtk

The bench's GTK windows, taken out of osmo-operator on 2026-12-06
(see `HISTORY-osmo-operator.txt`).

| file | what |
|---|---|
| `tools/osmo-ms-pont.py` | the bench window: the air (I/Q constellation), the network, the mobiles, the installation, the logs, Kconfig, tests, wiki |
| `tools/osmo_gtk_fenetre.py` | the window itself (its bar, its pages, its ticks); `osmo-ms-pont.py` is only the command |
| `tools/osmo_gtk_page_*.py` | one page each (a mixin of the window): coeur (Core, L23), mobile, firmware, reseau, kconfig, tests, notebooks, wiki, trunk, journaux, telephones, navigateur (a web browser, WebKitGTK: `gir1.2-webkit2-4.1`; it goes out by the GPRS of the phone chosen in its bar, `sudo interface instance 2 gprs`, never by the address of the computer; downloads panel), etat (Infos, Etat, Network Monitor), install |
| `tools/osmo_gtk_{banc,procs,journaux,catalogues,markdown,infos,gmsk,air,migration}.py` | what the pages share: the bench's paths and tools, the processes and the root helper, the logs, the lists, Markdown/notebooks, the Infos text, the GMSK air, the page Air, `--migration` |
| `tools/osmo_gtk_{style,nav,pilote,fft,trames}.py` | its modules (style, navigation, remote control, FFT, frames) |
| `tools/osmo-gtk-presentation.py` | the presentation mode |
| `tools/osmo-c123-gtk.py` | the emulated Motorola C123 (screen and keypad of qosmocon, `/dev/shm/calypso_lcd`) |
| `tools/IC-gtk.py` | the chips of the phone |
| `data/` | the phone skins (`<skin>.jpg` + `<skin>-zones.json`): c115, c123, c139, c155, dpl10, j100, k220 |

## Branches

- `main` follows the migration of the bench to the PPA (`ppa:pl4ystore/ppa`,
  osmo-ppa/operator-full/MIGRATION.md). With the core installed (`operator-dsp` or `operator-full`:
  `osmocom`, `interface`, `pbx`, `dspcon`, `qosmocon`, `mobile`), « Demarrer le banc » runs `osmocom`,
  `interface`, `pbx`, then the phone (`tools/osmo-gtk-telephone.sh`: dspcon, qosmocon, mobile in the
  background, logs in /tmp/calypso/logs), and the Installation tab is `operator-full`. Every other tool
  is taken from the module that now holds it (package `osmo-banc-<module>`, `/opt/GSM/<module>`), and
  from osmo-operator only while it is not migrated or its module is not installed.
  `osmo-gtk --migration` says, tool by tool, where it is taken from on this machine.
  Since 2026-12-12 a tool is first taken from its command in `/usr/bin` (`osmo-<name>`, the package
  `operator-tool-<name>` of [operator-tools](https://github.com/bbaranoff/operator-tools), which
  operator-full and osmo-gtk pull): the window runs the file that command runs.
- `osmo-operator`: the state from before the migration, driving osmo-operator (start.sh, launch.sh,
  tools/, kconfig/). osmo-operator clones this branch (Dockerfile, update.sh: `OSMO_GTK_REF`).

## Commands

    make install        # BINDIR=/usr/local/bin by default

- `osmo-gtk` (also `constellation`, `iq-visual`, `osmo-ms-pont`): the window;
- `c123` (also `osmo-c123`): the phone, `c123 --modele c139`, `c123 --instance 2`;
- `IC-gtk`: the chips.
- `tools/osmo-gtk-instances.sh`: the other phones of the bench (instances 2..6 of `interface`), as
  the tab Mobile starts them. A firmware alone: `OSMO_FW_INSTANCE=3 osmo-gtk-instances.sh start
  magnetite c139-flash.img` (`liste` names them, `stop` stops it). A Magnetite takes TI's DSP ROM
  (`dspcon --dl-rom-web`, `~/.cache/dspcon/rom`) whatever ROM the bench runs on; `DSPCON_ROM_TI`
  names another ROM, taken as given, and `OSMO_FW_ENV` adds variables to its environment.

The window and `c123` print their role in yellow at start.

## Dependencies

The system python3 with PyGObject: `apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0`,
and `python3-numpy`.

The window drives the bench: it expects its neighbour repositories next to it or in
`$GSM_ROOT` (`/opt/GSM`), each overridable by its variable:
`osmo-operator` (`OSMO_OPERATOR_ROOT`: start.sh, tools, checks, kconfig, wiki),
`operator` (`OPERATOR_ROOT`), `no_rf` (`NO_RF_ROOT`), `scripts` (`SCRIPTS_ROOT`),
`addition` (`ADDITION_ROOT`).

## osmo-web : la même chose dans un navigateur

`sudo osmo-web` (port 8080, écoute sur 127.0.0.1) sert les pages Vue d'ensemble, Machine, Journaux,
Spectres, Trames et Cœur de réseau dans un navigateur. Il partage son moteur avec la fenêtre
(`tools/osmo_moteur.py` : capture tshark, décodage, cellules, A5, enregistreur IQ, spectres pris sur
la radio de l'interface, celle que `grgsm` écoute). L'ancienne console `osmo-egprs-web` (Node, port
8080) n'est plus nécessaire, ni pour la fenêtre ni pour le navigateur.

Il n'a pas de mot de passe : `--bind` sur un réseau de confiance seulement. Derrière un proxy
inverse : `--hote NOM` (le nom servi) et `--lecture` (ni démarrage ni arrêt du banc, VTY « show »
seulement) ; `data/systemd/` contient les deux services d'une instance publiée par tunnel ssh.
