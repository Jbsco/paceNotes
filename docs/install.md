# Install and configuration

paceNotes runs as a systemd user service on Linux and needs Python 3.11 or later. It was checked on Arch-family Linux with Steam's native package and Proton.

## Install on Arch Linux

Its AUR package is `pace-notes-bin`. Install it with an AUR helper, such as `paru -S pace-notes-bin`, or by hand:

    git clone https://aur.archlinux.org/pace-notes-bin.git
    cd pace-notes-bin
    makepkg -si

Then start it for your user, now and at each login:

    systemctl --user enable --now pace-notes.service

| Path | Content |
|---|---|
| `/usr/lib/pace-notes` | service, page, bridge program, example config |
| `/usr/bin/pace-notes` | command |
| `/usr/lib/systemd/user/pace-notes.service` | user unit |
| `/usr/share/doc/pace-notes/install.md` | this document |

## Install from a checkout

    git clone https://github.com/Jbsco/paceNotes.git
    cd paceNotes
    ./install-service.sh

That writes the user unit for this checkout, starts it now and at each login, and links `pace-notes` into `~/.local/bin`. With zig installed it also builds the bridge program for Assetto Corsa titles. Without zig, every other part works.

## First start

1. Open <http://127.0.0.1:8772/>.
2. Run `pace-notes status`. It prints the page's address, seat time and the latest run.
3. Start a game. Within 15 s the page's "In seat" line names it.

If the page does not open, read the service's state and its log:

    systemctl --user status pace-notes.service
    journalctl --user -u pace-notes.service -n 50

Page and API answer on the loopback address only. Telemetry listeners use UDP ports 20777 and 20778 on that address.

## Config file

Defaults need no config file. To change one, write a private config and edit it:

    pace-notes init

That copies the example config to `~/.config/pace-notes/config.json`. Check an edit, then restart the service:

    python3 /usr/lib/pace-notes/pace_notes.py --check
    systemctl --user restart pace-notes.service

From a checkout, run `python3 pace_notes.py --check` in it.

| Key | Default | Meaning |
|---|---|---|
| `port` | `8772` | TCP port of page and API |
| `games` | Assetto Corsa Rally, DiRT Rally 2.0 | games to watch, as listed below |
| `steam_localconfig` | `~/.local/share/Steam/userdata/*/config/localconfig.vdf` | Steam's file of play time counts |
| `steam_logs` | `~/.local/share/Steam/logs/gameprocess_log*.txt` | Steam's process log, read for past sittings |
| `telemetry.capture` | `true` | keep every datagram in gzip files under the state folder |
| `telemetry.keep_mb` | `2000` | size limit of kept captures, in megabytes, until the page's Storage dialog sets another |
| `telemetry.bridge` | empty | path of another bridge program, where the installed one is not wanted |
| `lan.address` | empty | this machine's address on its network, where other devices may open the page |
| `lan.port` | `port` | TCP port on that address |
| `lan.names` | none | host names other devices may use for that address, such as `rig-pc.local` |
| `lan.writes` | `false` | whether other devices may change anything |

A config file's `games` list replaces the default list, so keep each game you want in it. Each game has these keys:

| Key | Meaning |
|---|---|
| `id` | short name in lower-case letters, digits and dashes, used by the command |
| `name` | name shown on the page |
| `processes` | program names that mean this game runs, such as `acr.exe` |
| `steam_app` | Steam's number for this game, for its play time count and process log |
| `telemetry` | `kind` and `port` of its listener: `udp` for a game that sends UDP, `ac-shm` for Assetto Corsa shared memory |
| `save` | `kind` `acr-gvas` and `path` of an Assetto Corsa Rally save, read for stage records |

Only `id` and `name` are required. A game with neither `telemetry` nor `save` still gets seat time from `processes`, and runs logged by hand.

The service finds these files in every Steam library that `libraryfolders.vdf` names, under native, Flatpak and Snap Steam, when the paths above find nothing. Settings shows each one under Game files: a check mark with what it read, or a cross with the reason. A path set there is checked first and then used in place of the config's. An empty `steam_logs` or `steam_localconfig` turns that file off.

## Other devices

A phone, tablet or laptop on the same network can show the page, such as a screen mounted in a rig.

1. Find this machine's address on its network: `ip -brief address` lists it, such as `192.0.2.10`.
2. Write it as `lan.address` in the config, and restart the service.
3. Let that port through this machine's firewall, from the local network only.
4. Open `http://ADDRESS:8772/` on the other device, with ADDRESS as in step 1.

Other devices only look by default. Each one keeps its own look, units and section order. `lan.writes` set to `true` lets them add and change rows too. Updates are applied on this machine only. The page's Settings dialog shows the address that other devices open.

The service listens on that one address and never on every interface, so a VPN or another network does not reach it. Its traffic is plain HTTP, so open it on a network you trust.

## Assetto Corsa Rally

Nothing is set in the game. While it runs under Proton, the service starts its bridge program with the game's own Wine. The page's Telemetry line then reads "running", and a live strip appears on a stage.

1. Drive a stage to its finish. Its run appears on the page with its time and a trace.
2. If Telemetry reads "bridge program is not built", install zig and run `./install-service.sh` again. An AUR install has that program already.
3. If Telemetry reads "bridge could not reach the game", read `~/.local/state/pace-notes/bridge.log`. It records each start and its result.

Car and stage of a run come from the game's save, found in the Steam library that has the game. Its layout was read from game version 0.7, and a save that no longer matches gives no rows. If Settings shows a cross beside the save under Game files, give its path there: `steamapps/compatdata/3917090/pfx/drive_c/users/steamuser/AppData/Local/acr/Saved/SaveGames/PlayerDataSaveSlot.sav` in that library. Without a save, a run still gets its car by name and a stage named for its place.

## DiRT Rally 2.0

DiRT Rally 2.0 sends UDP itself, once its config says so.

1. Close the game.
2. Open `hardware_settings_config.xml`. Under Proton it is in `~/.local/share/Steam/steamapps/compatdata/690790/pfx/drive_c/users/steamuser/Documents/My Games/DiRT Rally 2.0/hardwaresettings/`.
3. Set its `udp` line to `<udp enabled="true" extradata="3" ip="127.0.0.1" port="20777" delay="1" />`.
4. Start the game and drive. The page's Telemetry line counts its datagrams.
5. Finish a stage. Its run appears with its time, its trace, and its car and stage by name.
6. Car or stage that the panel's list does not know: it gets a placeholder name. Name it once: `pace-notes cars` and `pace-notes stages` list their numbers, then `pace-notes car rename ID NAME` or `pace-notes stage rename ID NAME`. Later runs find that name.

## Another game

Add an entry to `games` with its `id`, `name` and `processes`. Its seat time is watched, and its runs are logged from the page or with `pace-notes run add`.

## Data

| Path | Content |
|---|---|
| `~/.config/pace-notes/config.json` | config, where one was written |
| `~/.local/state/pace-notes/pace-notes.db` | every row, in one SQLite file |
| `~/.local/state/pace-notes/timing.json` | intervals set in the page's Settings dialog |
| `~/.local/state/pace-notes/captures/` | kept telemetry datagrams |
| `~/.local/state/pace-notes/bridge.log` | each start of a bridge program |

To back up, stop the service and copy the state folder. Look, units and section order are kept by each browser.

## Update

Every 6 h the service looks for a newer version, and the page then shows an "Update to" button beside its game switch. No button shows while a game runs.

- AUR package: the service asks the AUR for the package's version. A click on the button shows the command that updates it, since a package install needs root. Once the new files are in place and no game runs, the service restarts by itself.
- Checkout: the service fetches `main` from the checkout's origin. A click on the button moves the checkout forward to that commit, checks that the new code compiles, builds the bridge program again where it changed, and restarts the service. A checkout on another branch, or with changes of its own, gets the command to run by hand instead.

After a restart, an open page loads again by itself. The page's footer shows a release's version.

"Look for a newer version" in the page's Settings sets how often the service asks, and 0 means never. With 0, the service makes no request beyond this machine.

## Remove

- AUR package: `systemctl --user disable --now pace-notes.service`, then `pacman -R pace-notes-bin`.
- Checkout: `./install-service.sh remove`.

Config and data stay. Delete `~/.config/pace-notes` and `~/.local/state/pace-notes` to remove them too.
