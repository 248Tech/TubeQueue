"""TubeQueue helper: plays YouTube videos on a Fire TV (or any Android TV) over ADB.

Inputs:
  * HTTP API (for the Chrome extension): POST /send {"videoId": "...", "t": seconds}, GET /status
  * Telegram bot (optional, see telegram_bot.py): share a link from your phone
Output:
  * `adb shell am start` deep link into SmartTube (or the official YouTube app)

Videos sent while something is already playing are queued (see playqueue.py).

Run:  python3 tubequeue.py        (Linux / Raspberry Pi; install.sh sets up a systemd user service)
      pythonw tubequeue.py        (Windows, no console; install.ps1 adds it to Startup)
Config: config.json next to this file (see config.example.json). Stdlib only, Python 3.10+.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

__version__ = "1.0.0"

ADB_PORT = 5555
HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
LOG_PATH = HERE / "tubequeue.log"
HISTORY_PATH = HERE / "history.json"  # recently played video ids, newest last (for "back")
HISTORY_MAX = 50

DEFAULT_CONFIG = {
    "tv_ip": "",  # empty = find the Fire TV on the network (SSDP) and remember it
    "tv_name_hint": "Fire TV",  # SSDP device description must contain this (or "Amazon")
    # Android package that opens the video. SmartTube (https://github.com/yuliskov/SmartTube) is
    # used if installed; otherwise the official YouTube apps below.
    "app": "org.smarttube.stable",
    "bind": "127.0.0.1",  # 0.0.0.0 when the helper runs on another machine (Pi) than Chrome
    "port": 8799,
}
FALLBACK_APPS = ["com.amazon.firetv.youtube", "com.google.android.youtube.tv", "com.google.android.youtube"]
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AUTH_HEADER = "X-TubeQueue"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8")]
    + ([logging.StreamHandler()] if sys.stdout else []),
)
log = logging.getLogger("tubequeue")
_adb_lock = threading.Lock()
_history_lock = threading.Lock()
_player_package: str | None = None
QUEUE = None  # playqueue.PlayQueue, created in main()


# ---------------------------------------------------------------- config
def load_config() -> dict:
    try:
        return {**DEFAULT_CONFIG, **json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))}  # -sig: PowerShell 5.1 writes a BOM
    except (OSError, ValueError):
        return dict(DEFAULT_CONFIG)


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- history
def _load_history() -> list[str]:
    try:
        ids = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return [i for i in ids if isinstance(i, str) and VIDEO_ID_RE.match(i)][-HISTORY_MAX:]
    except (OSError, ValueError):
        return []


_history: list[str] = _load_history()


def _save_history() -> None:
    try:
        HISTORY_PATH.write_text(json.dumps(_history), encoding="utf-8")
    except OSError as e:
        log.warning("could not save history: %s", e)


def _record(video_id: str) -> None:
    with _history_lock:
        if not _history or _history[-1] != video_id:
            _history.append(video_id)
            del _history[:-HISTORY_MAX]
            _save_history()


# ---------------------------------------------------------------- adb
def find_adb() -> str:
    found = shutil.which("adb")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Links", "adb.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Packages", "Google.PlatformTools*", "platform-tools", "adb.exe"),
        os.path.join(local, "Android", "Sdk", "platform-tools", "adb.exe"),
        os.path.expanduser("~/.local/bin/adb"),  # scripts/adb-no-root.sh installs a wrapper here
    ]
    for pattern in patterns:
        hits = glob.glob(pattern)
        if hits:
            return hits[0]
    raise RuntimeError(
        "adb not found. Windows: winget install Google.PlatformTools | "
        "Debian/Raspberry Pi: sudo apt install adb (or scripts/adb-no-root.sh)"
    )


def adb(*args: str, timeout: float = 15) -> str:
    proc = subprocess.run(
        [find_adb(), *args], capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW
    )
    return (proc.stdout + proc.stderr).strip()


def serial(ip: str) -> str:
    return f"{ip}:{ADB_PORT}"


def is_connected(ip: str) -> bool:
    out = adb("devices")
    return any(line.startswith(serial(ip)) and line.endswith("device") for line in out.splitlines())


def connect(ip: str) -> tuple[bool, str]:
    if not ip:
        return False, "no TV ip configured"
    if is_connected(ip):
        return True, "connected"
    out = adb("connect", serial(ip), timeout=10)
    if is_connected(ip):
        return True, out
    if "unauthorized" in adb("devices"):
        return False, "The TV is asking to allow USB debugging - accept the prompt on the TV (tick 'Always allow')."
    return False, out or "could not connect"


# ---------------------------------------------------------------- discovery (first run / TV IP changed)
def discover_fire_tv(name_hint: str) -> str | None:
    """SSDP/DIAL search; return the IP of a device whose description mentions name_hint / Amazon."""
    msg = (
        "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
        "MX: 2\r\nST: urn:dial-multiscreen-org:service:dial:1\r\n\r\n"
    ).encode()
    # Search on every local IPv4 interface: with VPNs / virtual adapters (Tailscale, Hyper-V, WSL)
    # the default multicast interface is often not the one the TV is on.
    try:
        ips = {ai[4][0] for ai in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        ips = set()
    socks = []
    for ip in [None, *sorted(ips - {"127.0.0.1"})]:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            if ip:
                s.bind((ip, 0))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            for _ in range(2):
                s.sendto(msg, ("239.255.255.250", 1900))
            socks.append(s)
        except OSError:
            s.close()
    locations: dict[str, str] = {}
    deadline = time.monotonic() + 3
    try:
        while socks and (left := deadline - time.monotonic()) > 0:
            ready, _, _ = select.select(socks, [], [], left)
            for s in ready:
                try:
                    data, (addr, _port) = s.recvfrom(4096)
                except OSError:
                    continue
                m = re.search(rb"(?im)^location:\s*(\S+)", data)
                if m:
                    locations.setdefault(addr, m.group(1).decode())
    finally:
        for s in socks:
            s.close()
    for addr, loc in locations.items():
        try:
            desc = urllib.request.urlopen(loc, timeout=3).read().decode("utf-8", "replace")
        except OSError:
            continue
        if name_hint.lower() in desc.lower() or "amazon" in desc.lower():
            return addr
    return None


def ensure_connected() -> str:
    cfg = load_config()
    ip = cfg["tv_ip"]
    ok, info = connect(ip)
    if ok:
        return ip
    if "accept the prompt" in info:
        raise RuntimeError(info)
    log.info("connect to %r failed (%s); searching the network for the TV", ip, info)
    new_ip = discover_fire_tv(cfg["tv_name_hint"])
    if new_ip and new_ip != ip:
        ok, info = connect(new_ip)
        if ok:
            cfg["tv_ip"] = new_ip
            save_config(cfg)
            log.info("TV found at %s (saved to config.json)", new_ip)
            return new_ip
    raise RuntimeError(
        f"Can't reach the TV ({ip or 'no tv_ip set, and none found on the network'}). Is it on, and is "
        f"ADB debugging enabled (Settings > My Fire TV > Developer Options)? Details: {info}"
    )


def player_package(ip: str) -> str | None:
    global _player_package
    if _player_package is None:
        out = adb("-s", serial(ip), "shell", "pm", "list", "packages")
        pkgs = {line.split(":", 1)[1].strip() for line in out.splitlines() if line.startswith("package:")}
        preferred = [load_config()["app"], *FALLBACK_APPS]  # configured app first, then official apps
        _player_package = next((p for p in preferred if p in pkgs), "")
        log.info("player app on TV -> using %r", _player_package)
    return _player_package or None


# ---------------------------------------------------------------- actions
def send_video(video_id: str, start: int = 0, record: bool = True) -> str:
    if not VIDEO_ID_RE.match(video_id):
        raise ValueError("bad video id")
    start = max(0, int(start))
    url = f"https://www.youtube.com/watch?v={video_id}" + (f"&t={start}s" if start else "")
    with _adb_lock:
        ip = ensure_connected()
        # NEW_TASK | CLEAR_TASK (0x10008000): if the player is already open, a plain VIEW only
        # brings it to the front and ignores the link; clearing the task forces the deep link.
        cmd = ["-s", serial(ip), "shell", "am", "start", "-f", "0x10008000",
               "-a", "android.intent.action.VIEW", "-d", f"'{url}'"]
        pkg = player_package(ip)
        if pkg:
            cmd[cmd.index("-d"):cmd.index("-d")] = ["-p", pkg]  # insert before -d
        out = adb(*cmd)
    log.info("sent %s (t=%s) -> %s", video_id, start, out.replace("\n", " | "))
    if "Error" in out or "Exception" in out:
        raise RuntimeError(out)
    if record:
        _record(video_id)
    return ip


def play_previous() -> str:
    """Step back one entry in the play history and play it. Returns the video id."""
    with _history_lock:
        if len(_history) < 2:
            raise RuntimeError("No previous video in history.")
        vid = _history[-2]
    send_video(vid, 0, record=False)  # no timestamp: SmartTube resumes from its own watch history
    with _history_lock:
        if len(_history) >= 2 and _history[-2] == vid:
            _history.pop()
            _save_history()
    return vid


def tv_state(need_focus: bool = False) -> tuple[int, int, bool]:
    """(PlaybackState code, position ms, player app in foreground) from the TV's media session.

    No session -> (0, 0, False). Foreground is only checked when need_focus (extra dumpsys).
    SmartTube only refreshes its session on play/pause/seek, so the reported position is a
    snapshot taken at `updated` (elapsedRealtime ms); extrapolate it with the TV's boot clock.
    """
    with _adb_lock:
        ip = ensure_connected()
        pkg = player_package(ip) or load_config()["app"]
        out = adb("-s", serial(ip), "shell", "cat /proc/uptime; dumpsys media_session")
        fg = False
        if need_focus:
            fg = pkg in adb("-s", serial(ip), "shell", "dumpsys window | grep mCurrentFocus")
    m = re.search(r"\bpackage=" + re.escape(pkg) + r"\s*\n(.*?)queueTitle", out, re.S)
    st = m and re.search(
        r"PlaybackState \{state=(\d+), position=(-?\d+),.*?speed=([\d.]+), updated=(\d+)", m.group(1))
    if not st:
        return 0, 0, fg
    state, pos = int(st.group(1)), max(0, int(st.group(2)))
    up = re.match(r"\s*([\d.]+)", out)
    if state == 3 and up:  # PLAYING: advance the snapshot to "now"
        elapsed = float(up.group(1)) * 1000 - int(st.group(4))
        if 0 < elapsed < 24 * 3600 * 1000:
            pos += int(elapsed * float(st.group(3)))
    return state, pos, fg


def play_pause() -> None:
    with _adb_lock:
        ip = ensure_connected()
        adb("-s", serial(ip), "shell", "input", "keyevent", "KEYCODE_MEDIA_PLAY_PAUSE")


def status() -> dict:
    cfg = load_config()
    try:
        adb_path = find_adb()
    except RuntimeError as e:
        return {"ok": False, "error": str(e), "tv_ip": cfg["tv_ip"], "version": __version__}
    with _adb_lock:
        try:
            ip = ensure_connected()
            connected = True
        except Exception as e:  # noqa: BLE001
            return {"ok": True, "adb": adb_path, "tv_ip": cfg["tv_ip"], "connected": False,
                    "error": str(e), "version": __version__}
    return {"ok": True, "adb": adb_path, "tv_ip": ip, "connected": connected, "version": __version__}


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = f"TubeQueue/{__version__}"

    def log_message(self, fmt, *args):  # route to our logger
        log.debug("%s %s", self.address_string(), fmt % args)

    def _reply(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self) -> bool:
        # Only the extension may call us: it sends a custom header, which a web page cannot send
        # cross-origin without a CORS preflight (which we never approve).
        origin = self.headers.get("Origin", "")
        if origin and not origin.startswith("chrome-extension://"):
            return False
        return self.headers.get(AUTH_HEADER) == "1"

    def do_OPTIONS(self):  # never approve preflights from web pages
        self._reply(403, {"ok": False, "error": "forbidden"})

    def do_GET(self):
        if not self._allowed():
            return self._reply(403, {"ok": False, "error": "forbidden"})
        if self.path == "/status":
            return self._reply(200, status())
        self._reply(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self._allowed():
            return self._reply(403, {"ok": False, "error": "forbidden"})
        if self.path != "/send":
            return self._reply(404, {"ok": False, "error": "not found"})
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 10_000)
            body = json.loads(self.rfile.read(length) or b"{}")
            vid, t = str(body.get("videoId", "")), int(body.get("t", 0) or 0)
            ip = send_video(vid, t)  # a click in Chrome is deliberate: play now, don't queue
            if QUEUE:
                threading.Thread(target=QUEUE.launched_elsewhere, args=(vid, t), daemon=True).start()
            self._reply(200, {"ok": True, "tv_ip": ip})
        except ValueError as e:
            self._reply(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            log.warning("send failed: %s", e)
            self._reply(502, {"ok": False, "error": str(e)})


def main() -> None:
    global QUEUE
    cfg = load_config()
    host, port = cfg["bind"], int(cfg["port"])
    try:
        server = ThreadingHTTPServer((host, port), Handler)
    except OSError:
        log.info("port %s busy - helper already running?", port)
        return
    log.info("TubeQueue %s listening on http://%s:%s (TV %s)", __version__, host, port, cfg["tv_ip"] or "auto")
    sys.path.insert(0, str(HERE))  # local modules, next to this file (also under python -I)
    import playqueue
    import telegram_bot

    QUEUE = playqueue.PlayQueue(send_video, tv_state, play_previous)
    if _history:
        threading.Thread(target=QUEUE.resume, args=(_history[-1],), daemon=True).start()
    if not telegram_bot.start(cfg, QUEUE, play_pause, status):
        log.info("telegram bot disabled (no telegram_token in config.json; run telegram-setup)")
    server.serve_forever()


if __name__ == "__main__":
    main()
