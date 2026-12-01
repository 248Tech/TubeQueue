"""TV Screen: mirror the Fire TV's screen to this computer in a window, using scrcpy over ADB.

    python helper/tvscreen.py                    # find the TV, open a live window (keyboard/mouse control the TV)
    python helper/tvscreen.py --tv 192.168.1.40  # TV address (default: config.json tv_ip, else found on the network)
    python helper/tvscreen.py --view-only        # watch only, don't send input to the TV
    python helper/tvscreen.py --record tv.mkv    # also record to a file (.mkv / .mp4)
    python helper/tvscreen.py --shortcut         # Windows: add a "Fire TV Screen" shortcut to the Desktop

Needs scrcpy (https://github.com/Genymobile/scrcpy):
    Windows: winget install Genymobile.scrcpy   Debian / Raspberry Pi: sudo apt install scrcpy   macOS: brew install scrcpy

Works alongside the TubeQueue helper (even one running on a Raspberry Pi): the Fire TV accepts
several ADB connections at once. Apps that use DRM (Netflix, Prime Video, Disney+...) and HDMI
inputs show black, because Fire OS does not let them be captured. SmartTube / YouTube are fine.
"""

from __future__ import annotations

import argparse
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tubequeue  # noqa: E402  (adb + discovery helpers)


def find_scrcpy() -> str:
    found = shutil.which("scrcpy")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    for pattern in (
        os.path.join(local, "Microsoft", "WinGet", "Links", "scrcpy.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Packages", "Genymobile.scrcpy*", "scrcpy-win64-*", "scrcpy.exe"),
    ):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    raise SystemExit(
        "scrcpy not found. Install it:\n"
        "  Windows: winget install Genymobile.scrcpy\n"
        "  Debian / Raspberry Pi: sudo apt install scrcpy\n"
        "  macOS: brew install scrcpy"
    )


def find_tv(ip: str) -> str:
    """Connect to `ip`, else config.json's tv_ip, else search the network. Returns the connected IP."""
    cfg = tubequeue.load_config()
    candidates = [c for c in (ip, cfg["tv_ip"]) if c]
    for c in candidates:
        ok, info = tubequeue.connect(c)
        if ok:
            return c
        if "accept the prompt" in info:
            raise SystemExit(info)
    if ip:
        raise SystemExit(f"Can't reach the TV at {ip}. Is it on, with ADB debugging enabled?")
    print("Looking for the Fire TV on your network...")
    found = tubequeue.discover_fire_tv(cfg["tv_name_hint"])
    if found:
        ok, info = tubequeue.connect(found)
        if ok:
            return found
        raise SystemExit(f"Found the TV at {found} but couldn't connect: {info}")
    raise SystemExit("No Fire TV found. Pass its address: --tv 192.168.1.40")


def scrcpy_args(ip: str, *, view_only: bool = False, audio: bool = False, max_size: int = 1920,
                bitrate: str = "8M", record: str = "") -> list[str]:
    args = [
        "-s", tubequeue.serial(ip),
        "--window-title", f"Fire TV ({ip})",
        "--max-size", str(max_size),
        "--video-bit-rate", bitrate,
    ]
    if not audio:
        args.append("--no-audio")  # Fire OS 7/8 usually refuses audio capture ("Could not read audio")
    if view_only:
        args.append("--no-control")
    if record:
        args += ["--record", record]
    return args


def make_shortcut(extra: list[str]) -> None:
    if os.name != "nt":
        raise SystemExit("--shortcut is for Windows. On Linux, make a launcher that runs: python3 " + __file__)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    target = pythonw if pythonw.exists() else Path(sys.executable)
    arguments = " ".join([f'"{Path(__file__)}"', *extra])
    ps = (  # GetFolderPath('Desktop') follows OneDrive folder redirection
        "$l=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Fire TV Screen.lnk';"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($l);"
        "$s.TargetPath=$env:TGT;$s.Arguments=$env:ARGS;$s.WorkingDirectory=$env:WD;"
        "$s.IconLocation=$env:ICO;$s.Description='Mirror the Fire TV screen (TubeQueue)';$s.Save();"
        "Write-Host \"Shortcut created: $l\""
    )
    env = {**os.environ, "TGT": str(target), "ARGS": arguments, "WD": str(HERE), "ICO": find_scrcpy() + ",0"}
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Mirror the Fire TV screen to this computer (scrcpy over ADB).")
    p.add_argument("--tv", default="", help="Fire TV IP (default: config.json tv_ip, else auto-discover)")
    p.add_argument("--view-only", action="store_true", help="don't send keyboard/mouse input to the TV")
    p.add_argument("--audio", action="store_true", help="try to forward audio too (often unsupported on Fire OS)")
    p.add_argument("--max-size", type=int, default=1920, help="limit the larger dimension (default 1920)")
    p.add_argument("--bitrate", default="8M", help="video bit rate (default 8M; lower it on weak Wi-Fi)")
    p.add_argument("--record", default="", metavar="FILE", help="also record to FILE (.mkv or .mp4)")
    p.add_argument("--shortcut", action="store_true", help="Windows: create a Desktop shortcut and exit")
    a = p.parse_args(argv)

    if a.shortcut:
        make_shortcut([x for x in (argv if argv is not None else sys.argv[1:]) if x != "--shortcut"])
        return 0

    scrcpy = find_scrcpy()
    ip = find_tv(a.tv)
    # Make scrcpy use the same adb as TubeQueue, so two adb servers of different versions don't
    # keep restarting each other.
    env = {**os.environ, "ADB": tubequeue.find_adb()}
    args = scrcpy_args(ip, view_only=a.view_only, audio=a.audio, max_size=a.max_size,
                       bitrate=a.bitrate, record=a.record)
    print(f"Mirroring Fire TV {ip}. Close the window to stop.")
    if not a.view_only:
        print("Keys: arrows/Enter = D-pad, right-click = Back, middle-click = Home.")
    # From the Desktop shortcut (pythonw, no console): don't pop up scrcpy's console window.
    flags = tubequeue.NO_WINDOW if sys.stdout is None else 0
    return subprocess.call([scrcpy, *args], env=env, creationflags=flags)


def _gui_error(msg: str) -> None:
    """Started from the shortcut there is no console, so show errors in a message box."""
    if sys.stdout is None and os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "Fire TV Screen", 0x10)


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit as e:
        if isinstance(e.code, str):
            _gui_error(e.code)
        raise
    if code:
        _gui_error(f"scrcpy exited with code {code}. Run helper/tvscreen.py in a terminal to see why.")
    sys.exit(code)
