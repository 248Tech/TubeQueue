# Changelog

## Unreleased

- **See the TV on your PC:** `helper/tvscreen.py` mirrors the Fire TV's screen to a window using [scrcpy](https://github.com/Genymobile/scrcpy). It finds the TV like the helper does, and the keyboard and mouse control the TV. Options: `--view-only`, `--record FILE`, `--bitrate`, `--max-size`, `--audio`, and `--shortcut` for a Windows Desktop icon. Works alongside a helper on a Raspberry Pi.

## 1.0.0 — 2026-11-30

First public release.

- **Chrome extension:** Send to TV button in the YouTube player, `Alt+Shift+T`, toolbar icon. Keeps the timestamp and pauses local playback. Options page for the helper address (local PC or a Raspberry Pi on your LAN).
- **Telegram bot:** share a YouTube link from your phone to play it on the TV. Commands: `now`, `queue`, `skip`, `clear`, `back`, `pause`, `status` (with or without `/`). Allow-list of Telegram user ids.
- **Play queue:** links sent while something plays are queued and start when the current video ends. End detection uses the TV's media session (position extrapolated from SmartTube's last update) plus the video length, and also catches SmartTube autoplay.
- **History:** `back` replays the previous video (repeatable, last 50 kept).
- **Helper:** Python 3.10+, standard library only. Runs on Linux / Raspberry Pi (`install.sh`, systemd user service, no root) or Windows (`install.ps1`, Startup shortcut). Finds the Fire TV via SSDP when its IP changes.
- `scripts/adb-no-root.sh` installs adb on Debian-based systems without sudo.
