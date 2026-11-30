#!/usr/bin/env bash
# TubeQueue installer for Linux / Raspberry Pi: runs the helper as a systemd *user* service
# (no root needed) that starts at boot.
#
#   ./install.sh                 install + start (helper reachable from your LAN, for Chrome on another PC)
#   ./install.sh --local         only reachable from this machine (Chrome runs here too)
#   ./install.sh --tv 192.168.1.40   set the Fire TV's IP (otherwise it is found automatically)
#   ./install.sh --uninstall     stop and remove the service (keeps config.json)
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$DIR/helper/tubequeue.py"
CONFIG="$DIR/helper/config.json"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="$UNIT_DIR/tubequeue.service"
BIND="0.0.0.0"
TV=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --local) BIND="127.0.0.1" ;;
    --tv) TV="${2:?--tv needs an IP}"; shift ;;
    --uninstall)
      systemctl --user disable --now tubequeue.service 2>/dev/null || true
      rm -f "$UNIT"; systemctl --user daemon-reload
      echo "TubeQueue service removed (config kept in $CONFIG)."; exit 0 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*"; }

# --- requirements
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null \
  || { echo "Python 3.10+ is required (sudo apt install python3)." >&2; exit 1; }
if ! command -v adb >/dev/null && [[ ! -x "$HOME/.local/bin/adb" ]]; then
  warn "adb not found. Install it with:  sudo apt install adb"
  warn "No sudo? Run:  $DIR/scripts/adb-no-root.sh   (Debian/Ubuntu/Raspberry Pi OS)"
  exit 1
fi

# --- config
python3 - "$CONFIG" "$BIND" "$TV" <<'PY'
import json, sys
path, bind, tv = sys.argv[1:4]
try:
    cfg = json.load(open(path))
except (OSError, ValueError):
    cfg = {}
cfg["bind"] = bind
if tv:
    cfg["tv_ip"] = tv
json.dump(cfg, open(path, "w"), indent=2)
PY
chmod 600 "$CONFIG"
say "Config: $CONFIG (bind $BIND${TV:+, TV $TV})"

# --- service
mkdir -p "$UNIT_DIR"
cat > "$UNIT" <<EOF
[Unit]
Description=TubeQueue helper (YouTube -> Fire TV via ADB, Telegram bot, play queue)
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=$DIR/helper
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/env python3 $HELPER
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable tubequeue.service >/dev/null
systemctl --user restart tubequeue.service
# Linger = start at boot without anyone logged in.
loginctl enable-linger "$USER" 2>/dev/null \
  || warn "Could not enable linger; run 'sudo loginctl enable-linger $USER' so TubeQueue starts at boot."

sleep 2
if systemctl --user is-active --quiet tubequeue.service; then
  say "TubeQueue is running."
else
  warn "Service failed to start: journalctl --user -u tubequeue -e   (log: $DIR/helper/tubequeue.log)"; exit 1
fi

PORT=$(python3 -c "import json;print(json.load(open('$CONFIG')).get('port', 8799))")
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
cat <<EOF

Next steps
  1. Fire TV: Settings > My Fire TV > Developer Options > ADB Debugging = ON.
     The first time, the TV asks "Allow USB debugging?" - tick "Always allow" and press OK.
  2. Chrome: load the extension (chrome://extensions > Developer mode > Load unpacked > $DIR/extension)
     and set the helper address in its options to:  http://${IP:-<this-machine-ip>}:$PORT
  3. Telegram bot (optional): $DIR/telegram-setup.sh

Logs: $DIR/helper/tubequeue.log
EOF
