"""Telegram bot for TubeQueue: share a YouTube link to the bot -> it plays on the Fire TV.

Runs as a background thread inside the helper. Uses long polling (outbound HTTPS only),
stdlib only. Only Telegram user ids in config "telegram_allowed_ids" may control the TV.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

log = logging.getLogger("tubequeue.telegram")

API = "https://api.telegram.org/bot{token}/{method}"
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}
HELP = (
    "Share a YouTube video to me (or paste a link) and it plays on the Fire TV in SmartTube.\n"
    "Timestamps in the link (&t=90 or ?t=1m30s) are kept.\n\n"
    "If something is already playing, new links are queued and play when it ends.\n"
    "Several links in one message are queued in order.\n\n"
    "now <link> - interrupt and play it right away\n"
    "/queue - show what's playing and what's queued\n"
    "/skip - play the next queued video now\n"
    "/clear - empty the queue\n"
    "/back - play the previous video (repeat to go further back)\n"
    "/pause - play/pause the TV\n/status - check the TV connection\n"
    "(Commands work with or without the /.)"
)
# Plain words that count as commands without the leading "/".
WORD_COMMANDS = {"back", "prev", "previous", "skip", "next", "queue", "q", "clear", "pause", "now", "status", "help"}
ALIASES = {"/prev": "/back", "/previous": "/back", "/next": "/skip", "/q": "/queue"}


# ---------------------------------------------------------------- link parsing
def parse_time(value: str | None) -> int:
    """'90', '90s', '1m30s', '1h2m3s' -> seconds."""
    if not value:
        return 0
    if value.isdigit():
        return int(value)
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", value)
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def parse_youtube(url: str) -> tuple[str, int] | None:
    """Return (video_id, start_seconds) for a YouTube link, else None."""
    try:
        u = urllib.parse.urlsplit(url.rstrip(").,!"))
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host not in YT_HOSTS:
        return None
    q = urllib.parse.parse_qs(u.query)
    vid = None
    if host.endswith("youtu.be"):
        vid = u.path.strip("/").split("/")[0]
    elif u.path == "/watch":
        vid = (q.get("v") or [None])[0]
    else:
        m = re.match(r"^/(?:shorts|live|embed|v)/([A-Za-z0-9_-]{11})", u.path)
        vid = m.group(1) if m else None
    if not vid or not ID_RE.match(vid):
        return None
    t = (q.get("t") or q.get("start") or [None])[0]
    if not t and u.fragment.startswith("t="):
        t = u.fragment[2:]
    return vid, parse_time(t)


def format_age(seconds: float) -> str:
    s = int(seconds)
    if s < 3600:
        return f"{max(1, s // 60)} min"
    if s < 86400:
        return f"{s // 3600} h {s % 3600 // 60} min"
    return f"{s // 86400} d"


# ---------------------------------------------------------------- bot
class TelegramBot:
    def __init__(
        self,
        token: str,
        allowed_ids: list[int],
        queue,  # playqueue.PlayQueue
        play_pause: Callable[[], None],
        status: Callable[[], dict],
        max_age: float = 120,
    ):
        self.queue = queue
        self.max_age = max_age
        self.token = token
        self.allowed = {int(i) for i in allowed_ids}
        self.play_pause = play_pause
        self.status = status
        self.offset = 0
        self.last_chat: int | None = None  # where to announce queue advances
        queue.listeners.append(self.announce)

    def announce(self, text: str) -> None:
        if self.last_chat is not None:
            self.call("sendMessage", chat_id=self.last_chat, text=text)
            log.info("announced: %s", text[:80])

    def call(self, method: str, http_timeout: float = 15, **params):
        data = json.dumps(params).encode()
        req = urllib.request.Request(
            API.format(token=self.token, method=method), data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=http_timeout) as resp:
            body = json.loads(resp.read())
        if not body.get("ok"):
            raise RuntimeError(body.get("description", "telegram error"))
        return body["result"]

    def reply(self, msg: dict, text: str) -> None:
        try:
            self.call("sendMessage", chat_id=msg["chat"]["id"], text=text,
                      reply_parameters={"message_id": msg["message_id"], "allow_sending_without_reply": True})
            log.info("replied: %s", text[:80].replace("\n", " "))
        except Exception as e:  # noqa: BLE001
            log.warning("sendMessage failed: %s", e)

    def handle(self, msg: dict) -> None:
        user = msg.get("from") or {}
        uid = user.get("id")
        if uid not in self.allowed:
            log.warning("ignored message from unauthorized user id=%s (@%s)", uid, user.get("username"))
            self.reply(msg, f"Not authorized. Your Telegram user id is {uid} - add it to "
                            f"telegram_allowed_ids in TubeQueue's config.json.")
            return

        self.last_chat = msg["chat"]["id"]
        text = msg.get("text") or msg.get("caption") or ""
        log.info("message %s (age %.0fs): %s", msg.get("message_id"), time.time() - msg.get("date", time.time()),
                 text[:100].replace("\n", " "))
        words = text.strip().split()
        first = words[0].split("@")[0].lower().lstrip("/") if words else ""
        cmd = "/" + first if first in WORD_COMMANDS or text.strip().startswith("/") else ""
        cmd = ALIASES.get(cmd, cmd)
        if cmd in ("/start", "/help"):
            return self.reply(msg, HELP)
        if cmd == "/status":
            s = self.status()
            ok = s.get("connected")
            return self.reply(msg, f"TV {s.get('tv_ip')}: " + ("connected ✅" if ok else f"not reachable ❌ {s.get('error', '')}"))

        # Telegram queues messages while the PC sleeps; don't replay stale ones on wake.
        age = time.time() - msg.get("date", time.time())
        if age > self.max_age:
            log.info("skipped stale message (%.0fs old)", age)
            return self.reply(msg, f"💤 Missed this while the helper was offline ({format_age(age)} ago). "
                                   "Share it again to play it.")

        if cmd == "/pause":
            try:
                self.play_pause()
                return self.reply(msg, "⏯ Toggled play/pause")
            except Exception as e:  # noqa: BLE001
                return self.reply(msg, f"❌ {e}")

        try:
            if cmd == "/back":
                item = self.queue.back()
                return self.reply(msg, f"⏮ Playing previous video: {item.label()}")
            if cmd == "/skip":
                item = self.queue.skip()
                return self.reply(msg, f"⏭ Playing next: {item.label()}" if item else "Queue is empty.")
            if cmd == "/queue":
                return self.reply(msg, self.queue_text())
            if cmd == "/clear":
                n = self.queue.clear()
                return self.reply(msg, f"🗑 Cleared {n} queued video(s)." if n else "Queue was already empty.")
        except Exception as e:  # noqa: BLE001
            log.warning("%s failed: %s", cmd, e)
            return self.reply(msg, f"❌ {e}")

        # Links can be in text, caption, or entity urls (text_link). Every YouTube link is used, in order.
        urls = URL_RE.findall(text)
        for ent in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
            if ent.get("type") == "text_link" and ent.get("url"):
                urls.append(ent["url"])
        targets = list(dict.fromkeys(p for p in map(parse_youtube, urls) if p))
        if not targets:
            return self.reply(msg, "No YouTube link found. Share a YouTube video to me.")

        lines = []
        for i, (vid, t) in enumerate(targets):
            when = f" from {t // 60}:{t % 60:02d}" if t else ""
            try:
                if cmd == "/now" and i == 0:
                    item = self.queue.play_now(vid, t)
                    lines.append(f"▶ Playing now{when}: {item.label()}")
                    continue
                pos, item = self.queue.add(vid, t)
                lines.append(f"▶ Playing{when}: {item.label()}" if pos == 0
                             else f"📋 Queued #{pos}{when}: {item.label()}")
            except Exception as e:  # noqa: BLE001
                log.warning("telegram send failed: %s", e)
                lines.append(f"❌ {vid}: {e}")
        self.reply(msg, "\n".join(lines))

    def queue_text(self) -> str:
        current, items = self.queue.snapshot()
        out = [f"▶ Now: {current.label()}" if current else "▶ Now: nothing from me (or it finished)"]
        out += [f"{n}. {it.label()}" for n, it in enumerate(items, 1)] or ["Queue is empty."]
        return "\n".join(out)

    def run(self) -> None:
        try:
            me = self.call("getMe")
            log.info("telegram bot @%s running (allowed ids: %s)", me.get("username"), sorted(self.allowed) or "none")
            self.call("setMyCommands", commands=[
                {"command": "queue", "description": "Show now playing + queue"},
                {"command": "skip", "description": "Play next queued video now"},
                {"command": "clear", "description": "Empty the queue"},
                {"command": "now", "description": "now <link>: interrupt and play"},
                {"command": "back", "description": "Play the previous video"},
                {"command": "pause", "description": "Play/pause the TV"},
                {"command": "status", "description": "Check TV connection"},
                {"command": "help", "description": "How to use"},
            ])
        except Exception as e:  # noqa: BLE001
            log.error("telegram bot failed to start: %s", e)
            return
        backoff = 1
        while True:
            try:
                updates = self.call("getUpdates", http_timeout=70, offset=self.offset,
                                    allowed_updates=["message"], timeout=50)
                backoff = 1
                for upd in updates:
                    self.offset = upd["update_id"] + 1
                    msg = upd.get("message")
                    if msg:
                        # One at a time, in order: keeps queue order = send order.
                        try:
                            self.handle(msg)
                        except Exception as e:  # noqa: BLE001
                            log.exception("handle failed: %s", e)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    log.error("telegram token rejected (401) - bot stopped")
                    return
                log.warning("telegram poll HTTP %s", e.code)
                time.sleep(min(backoff, 60)); backoff *= 2
            except Exception as e:  # noqa: BLE001
                log.warning("telegram poll error: %s", e)
                time.sleep(min(backoff, 60)); backoff *= 2


def start(cfg: dict, queue, play_pause, status) -> bool:
    token = (cfg.get("telegram_token") or "").strip()
    if not token:
        return False
    bot = TelegramBot(token, cfg.get("telegram_allowed_ids") or [], queue, play_pause, status,
                      max_age=float(cfg.get("telegram_max_age_s", 120)))
    threading.Thread(target=bot.run, name="telegram", daemon=True).start()
    return True
