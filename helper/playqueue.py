"""Play queue for TubeQueue.

Links that arrive while a video is playing are queued instead of interrupting it.
A watcher thread polls the TV's media session (SmartTube's play state + position) and
starts the next queued video when the current one ends.

"Ended" means one of:
  * SmartTube's session is stopped / none / error,
  * position reached the video's length (length scraped from the YouTube watch page),
  * position was near the end and then jumped back (SmartTube autoplayed something else).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from typing import Callable

log = logging.getLogger("tubequeue.queue")

GRACE_S = 15  # after a launch the TV still reports the previous video's state for a few seconds
POLL_S = 4
NEAR_END_MS = 12_000  # > POLL_S, so the last observation before the end lands in this window
STOPPED_STATES = {0, 1, 7}  # PlaybackState NONE, STOPPED, ERROR
ACTIVE_STATES = {3, 4, 5, 6, 8}  # PLAYING, FAST_FORWARDING, REWINDING, BUFFERING, CONNECTING
PAUSED = 2
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US"}

_info_cache: dict[str, tuple[str, int]] = {}


def video_info(vid: str) -> tuple[str, int]:
    """(title, length in seconds; 0 = unknown or live). Best effort, never raises."""
    if vid in _info_cache:
        return _info_cache[vid]
    title, length = vid, 0
    try:
        url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(f"https://youtu.be/{vid}")
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=8) as r:
            title = json.loads(r.read()).get("title") or vid
    except Exception as e:  # noqa: BLE001
        log.info("no title for %s: %s", vid, e)
    try:
        req = urllib.request.Request(f"https://www.youtube.com/watch?v={vid}", headers=UA)
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read().decode("utf-8", "replace")
        m = re.search(r'"lengthSeconds":"(\d+)"', page)
        live = re.search(r'"isLiveContent":true', page)
        length = 0 if live or not m else int(m.group(1))
    except Exception as e:  # noqa: BLE001
        log.info("no length for %s: %s", vid, e)
    _info_cache[vid] = (title, length)
    return title, length


def fmt_len(seconds: int) -> str:
    if not seconds:
        return ""
    h, rem = divmod(seconds, 3600)
    return f" [{h}:{rem // 60:02d}:{rem % 60:02d}]" if h else f" [{rem // 60}:{rem % 60:02d}]"


class Item:
    def __init__(self, vid: str, start: int = 0):
        self.vid, self.start = vid, start
        self.title, self.length = video_info(vid)

    def label(self) -> str:
        return f"{self.title}{fmt_len(self.length)}"


class PlayQueue:
    def __init__(
        self,
        send_video: Callable[..., str],
        tv_state: Callable[[bool], tuple[int, int, bool]],
        play_previous: Callable[[], str],
    ):
        self._send = send_video
        self._tv_state = tv_state  # (focus_needed) -> (state, position_ms, smarttube_in_foreground)
        self._play_previous = play_previous
        self.items: deque[Item] = deque()
        self.current: Item | None = None
        self._launched = 0.0
        self._prev_pos: int | None = None
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self.listeners: list[Callable[[str], None]] = []  # told when the queue advances on its own
        threading.Thread(target=self._watch, name="queue", daemon=True).start()

    # ------------------------------------------------------------ public
    def add(self, vid: str, start: int = 0) -> tuple[int, Item]:
        """Play now if the TV is free, else queue. Returns (queue position, item); 0 = playing now."""
        item = Item(vid, start)  # network lookups outside the lock
        with self._lock:
            if not self.items and not self._busy():
                self._play(item)
                return 0, item
            self.items.append(item)
            self._wake.set()
            return len(self.items), item

    def play_now(self, vid: str, start: int = 0) -> Item:
        """Interrupt whatever is playing (queue is kept)."""
        item = Item(vid, start)
        with self._lock:
            self._play(item)
        return item

    def launched_elsewhere(self, vid: str, start: int = 0) -> None:
        """Something else (the Chrome extension) started a video: track it as current."""
        item = Item(vid, start)
        with self._lock:
            self._set_current(item)

    def resume(self, vid: str) -> None:
        """At startup: if the TV is playing, assume it's the last video we sent, so new links queue."""
        try:
            state, pos, _ = self._tv_state(False)
        except Exception as e:  # noqa: BLE001
            log.info("resume: tv state unavailable (%s)", e)
            return
        if state in ACTIVE_STATES or state == PAUSED:
            item = Item(vid)
            with self._lock:
                if self.current is None:
                    self._set_current(item)
                    self._launched -= GRACE_S
                    log.info("resume: TV busy (state %s, %ss in) -> current = %s", state, pos // 1000, vid)

    def skip(self) -> Item | None:
        with self._lock:
            if not self.items:
                return None
            item = self.items.popleft()
            self._play(item)
            return item

    def back(self) -> Item:
        with self._lock:
            vid = self._play_previous()
            item = Item(vid)
            self._set_current(item)
            return item

    def clear(self) -> int:
        with self._lock:
            n = len(self.items)
            self.items.clear()
            return n

    def snapshot(self) -> tuple[Item | None, list[Item]]:
        with self._lock:
            return self.current, list(self.items)

    # ------------------------------------------------------------ internals
    def _set_current(self, item: Item) -> None:
        self.current, self._launched, self._prev_pos = item, time.time(), None
        self._wake.set()

    def _play(self, item: Item) -> None:
        self._send(item.vid, item.start)
        self._set_current(item)

    def _ended(self, state: int, pos: int) -> bool:
        if state in STOPPED_STATES:
            return True
        end_ms = (self.current.length if self.current else 0) * 1000
        prev, self._prev_pos = self._prev_pos, pos
        if end_ms:
            if pos >= end_ms - 2500 or (state not in ACTIVE_STATES and pos >= end_ms - 8000):
                return True
            if prev is not None and prev >= end_ms - NEAR_END_MS and pos < prev - 5000:
                return True  # autoplay started a different video
        return False

    def _busy(self) -> bool:
        """Is the TV still on the video we started? (Caller holds the lock.)"""
        if self.current is None:
            return False
        if time.time() - self._launched < GRACE_S:
            return True
        try:
            state, pos, _ = self._tv_state(False)
        except Exception as e:  # noqa: BLE001
            log.warning("tv state failed: %s", e)
            return False
        if self._ended(state, pos):
            self.current = None
            return False
        if state == PAUSED:  # paused but the user left SmartTube -> TV is free
            try:
                return self._tv_state(True)[2]
            except Exception:  # noqa: BLE001
                return False
        return True

    def _notify(self, text: str) -> None:
        for fn in self.listeners:
            try:
                fn(text)
            except Exception as e:  # noqa: BLE001
                log.warning("queue listener failed: %s", e)

    def _watch(self) -> None:
        while True:
            self._wake.wait(POLL_S)
            self._wake.clear()
            with self._lock:
                if self.current is None and not self.items:
                    continue
                if self.current is not None and time.time() - self._launched < GRACE_S:
                    continue
                if self.current is not None:
                    try:
                        state, pos, _ = self._tv_state(False)
                    except Exception as e:  # noqa: BLE001
                        log.warning("tv state failed: %s", e)
                        continue
                    if not self._ended(state, pos):
                        continue
                    log.info("finished %s", self.current.vid)
                    self.current = None
                if not self.items:
                    continue
                item = self.items.popleft()
                try:
                    self._play(item)
                    log.info("queue -> %s (%d left)", item.vid, len(self.items))
                    left = f" ({len(self.items)} more queued)" if self.items else ""
                    msg = f"▶ Up next from queue: {item.label()}{left}"
                except Exception as e:  # noqa: BLE001
                    log.warning("queue play failed: %s", e)
                    msg = f"❌ Couldn't play queued video {item.label()}: {e}"
            self._notify(msg)
