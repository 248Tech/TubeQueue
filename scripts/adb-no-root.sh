#!/usr/bin/env bash
# Installs adb for the current user WITHOUT root on Debian / Ubuntu / Raspberry Pi OS:
# downloads the distro's adb .deb packages (apt-get download needs no sudo), unpacks them
# into ~/.local/adb and adds a wrapper at ~/.local/bin/adb.
set -euo pipefail

DEST="$HOME/.local/adb"
BIN="$HOME/.local/bin"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

command -v apt-get >/dev/null || { echo "This script needs a Debian-based system (apt)." >&2; exit 1; }

# adb's own packages plus any runtime libraries that are not installed system-wide.
pkgs=$(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts --no-breaks \
         --no-replaces --no-enhances adb 2>/dev/null | grep -v '^ ' | sort -u)
need=()
for p in $pkgs; do
  case "$p" in *udev-rules*) continue ;; esac
  dpkg -s "$p" >/dev/null 2>&1 || need+=("$p")
done
[[ ${#need[@]} -gt 0 ]] || { echo "adb packages are already installed system-wide."; exit 0; }

echo "Downloading: ${need[*]}"
(cd "$TMP" && apt-get download "${need[@]}" >/dev/null)
mkdir -p "$DEST" "$BIN"
for d in "$TMP"/*.deb; do dpkg-deb -x "$d" "$DEST"; done

ADB_BIN=$(find "$DEST" -type f -name adb -path '*platform-tools*' | head -1)
LIBS=$(find "$DEST" -name '*.so*' -printf '%h\n' | sort -u | paste -sd:)
[[ -n "$ADB_BIN" ]] || { echo "adb binary not found in the downloaded packages." >&2; exit 1; }

cat > "$BIN/adb" <<EOF
#!/bin/sh
LD_LIBRARY_PATH=$LIBS exec $ADB_BIN "\$@"
EOF
chmod +x "$BIN/adb"
"$BIN/adb" version | head -2
echo "Installed: $BIN/adb"
