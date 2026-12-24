#!/bin/bash
# End to end gate: the page in headless Firefox, on a service with the sample data, from another device's address,
# and on the static demo site. The service gets live readings from tools/drive.py meanwhile.
# E2E_REQUIRED=1 makes a missing Node or Firefox a failure. E2E_SITE names a folder that keeps the built site, and
# E2E_VERSION and E2E_REPOSITORY give that site's version and the address of its repository.
exec >&2
if ! command -v node >/dev/null 2>&1 || ! command -v firefox >/dev/null 2>&1; then
    echo "e2e: node or firefox not found"
    [ -n "${E2E_REQUIRED:-}" ] && exit 1
    echo "e2e: skipped"
    exit 0
fi
work=$(mktemp -d -p "${TMPDIR:-/var/tmp}")
pids=""
cleanup () {
    for pid in $pids; do kill "$pid" 2>/dev/null; done
    rm -rf "$work"
}
trap cleanup EXIT
free () { python3 -c "import socket; s = socket.socket(); s.bind(('127.0.0.1', 0)); print(s.getsockname()[1])"; }
answers () { python3 -c "import sys, time, urllib.request
for _ in range(100):
    try:
        urllib.request.urlopen(sys.argv[1], timeout=2).read()
        sys.exit(0)
    except OSError:
        time.sleep(0.2)
sys.exit(1)" "$1"; }
FAIL=0
port=$(free); site_port=$(free); lan_port=$(free); drive_port=$(free)
mkdir -p "$work/config/pace-notes" "$work/state/pace-notes"
python3 tools/sample.py "$work/state/pace-notes/pace-notes.db" || exit 1
cat > "$work/config/pace-notes/config.json" <<CONFIG
{"port": $port, "steam_logs": "", "steam_localconfig": "",
 "games": [{"id": "acr", "name": "Assetto Corsa Rally", "processes": [], "telemetry": {"kind": "ac-shm", "port": $(free)}},
           {"id": "dr2", "name": "DiRT Rally 2.0", "processes": [], "steam_app": "690790", "telemetry": {"kind": "udp", "port": $drive_port}}],
 "telemetry": {"capture": false}, "lan": {"address": "127.0.0.2", "port": $lan_port}}
CONFIG
XDG_CONFIG_HOME="$work/config" XDG_STATE_HOME="$work/state" python3 pace_notes.py > "$work/service.log" 2>&1 &
pids="$pids $!"
python3 tools/drive.py "$drive_port" 600 > /dev/null 2>&1 &
pids="$pids $!"
echo "== 1/3  Another device on the network"
if answers "http://127.0.0.2:$lan_port/api/state"; then
    node tools/check_page.mjs "http://127.0.0.2:$lan_port/" lan || FAIL=1
else
    echo "e2e: the network address did not answer"; cat "$work/service.log"; FAIL=1
fi
echo "== 2/3  Service with the sample data"
if answers "http://127.0.0.1:$port/api/state"; then
    node tools/check_page.mjs "http://127.0.0.1:$port/" service || FAIL=1
else
    echo "e2e: the service did not answer"; cat "$work/service.log"; FAIL=1
fi
echo "== 3/3  Static demo site"
site=${E2E_SITE:-$work/site/demo}
mkdir -p "$(dirname "$site")"
python3 tools/demo.py "$site" "${E2E_VERSION:-v0.1.0-10-g0123456}" "${E2E_REPOSITORY:-https://example.org/repository}" || exit 1
(cd "$(dirname "$site")" && exec python3 -m http.server "$site_port" --bind 127.0.0.1) > "$work/site.log" 2>&1 &
pids="$pids $!"
if answers "http://127.0.0.1:$site_port/$(basename "$site")/index.html"; then
    node tools/check_page.mjs "http://127.0.0.1:$site_port/$(basename "$site")/" demo || FAIL=1
else
    echo "e2e: the site did not answer"; FAIL=1
fi
if [ "$FAIL" -ne 0 ]; then
    echo "e2e: FAILED"
    exit 1
fi
echo "e2e: page passes on the service, from another device and as a demo site"
[ -n "${3:-}" ] && touch "$3"
exit 0
