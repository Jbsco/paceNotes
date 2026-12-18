#!/usr/bin/env bash
# Installs this checkout as the user service pace-notes and links its command into ~/.local/bin.
#   ./install-service.sh          install, then start now and at each login
#   ./install-service.sh remove   stop the service, then remove the unit and the link
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
name=pace-notes
bin="$HOME/.local/bin/$name"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$name.service"

if [ "${1:-}" = remove ]; then
  systemctl --user disable --now "$name.service" 2>/dev/null || true
  rm -f "$unit"
  [ -L "$bin" ] && rm -f "$bin"
  systemctl --user daemon-reload
  echo "Removed the service and its links. Your config and data are untouched."
  exit 0
fi

python3 "$here/pace_notes.py" --check
if command -v zig >/dev/null 2>&1; then
  bash "$here/bridge/build.sh" || echo "The bridge did not build. Telemetry of shared memory games stays off."
else
  echo "zig not found: the bridge is not built. Telemetry of shared memory games stays off."
fi
mkdir -p "$(dirname "$unit")" "$(dirname "$bin")"
python3 - "$here" "$unit" <<'PY'
import sys
here, unit = sys.argv[1:]
packaged = "/usr/bin/python3 /usr/lib/pace-notes/pace_notes.py"
with open(here + "/packaging/pace-notes.service", encoding="utf-8") as fh:
    text = fh.read()
if packaged not in text:
    sys.exit("install: packaging/pace-notes.service does not start " + packaged)
with open(unit, "w", encoding="utf-8") as fh:
    fh.write(text.replace(packaged, "/usr/bin/env python3 " + here + "/pace_notes.py"))
PY
ln -sfn "$here/$name" "$bin"
systemctl --user daemon-reload
systemctl --user enable "$name.service"
systemctl --user restart "$name.service"
systemctl --user --no-pager --lines=0 status "$name.service" || true
