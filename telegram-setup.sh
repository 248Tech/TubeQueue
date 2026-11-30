#!/usr/bin/env bash
# Saves your Telegram bot token (from @BotFather) into helper/config.json and restarts TubeQueue.
# The token is typed here (hidden) so it never lands in shell history or chat logs.
#
#   ./telegram-setup.sh            set the token
#   ./telegram-setup.sh --allow ID allow a Telegram user id to control the TV
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="$DIR/helper/config.json"

restart() {
  if systemctl --user is-enabled --quiet tubequeue.service 2>/dev/null; then
    systemctl --user restart tubequeue.service && echo "TubeQueue restarted."
  else
    echo "Restart the helper to apply (python3 $DIR/helper/tubequeue.py)."
  fi
}

if [[ "${1:-}" == "--allow" ]]; then
  ID="${2:?usage: --allow <telegram user id>}"
  python3 - "$CONFIG" "$ID" <<'PY'
import json, sys
path, uid = sys.argv[1], int(sys.argv[2])
try: cfg = json.load(open(path))
except (OSError, ValueError): cfg = {}
ids = cfg.setdefault("telegram_allowed_ids", [])
if uid not in ids: ids.append(uid)
json.dump(cfg, open(path, "w"), indent=2)
print("Allowed ids:", ids)
PY
  restart; exit 0
fi

read -rsp "Paste the bot token from @BotFather: " TOKEN; echo
TOKEN="$(echo "$TOKEN" | tr -d '[:space:]')"
[[ "$TOKEN" =~ ^[0-9]+:[A-Za-z0-9_-]{30,}$ ]] || { echo "That does not look like a bot token (123456:ABC...)." >&2; exit 1; }

NAME=$(TOKEN="$TOKEN" python3 - <<'PY'
import json, os, urllib.request
with urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TOKEN']}/getMe", timeout=15) as r:
    print(json.load(r)["result"]["username"])
PY
) || { echo "Telegram rejected the token." >&2; exit 1; }
echo "Token OK - bot is @$NAME"

TOKEN="$TOKEN" python3 - "$CONFIG" <<'PY'
import json, os, sys
path = sys.argv[1]
try: cfg = json.load(open(path))
except (OSError, ValueError): cfg = {}
cfg["telegram_token"] = os.environ["TOKEN"]
cfg.setdefault("telegram_allowed_ids", [])
json.dump(cfg, open(path, "w"), indent=2)
PY
chmod 600 "$CONFIG"
restart
cat <<EOF

Now message @$NAME in Telegram. It answers "Not authorized. Your Telegram user id is N".
Allow yourself with:  $0 --allow N
EOF
