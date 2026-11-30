"""Play-queue behaviour against a simulated TV (no ADB, no network)."""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helper"))
import playqueue  # noqa: E402

LENGTHS = {"A" * 11: 20, "B" * 11: 30, "C" * 11: 30, "D" * 11: 30}
A, B, C, D = (x * 11 for x in "ABCD")


class FakeTV:
    def __init__(self):
        self.state, self.pos, self.fg, self.played = 0, 0, True, []

    def send(self, vid, start=0):
        self.played.append(vid)
        self.state, self.pos = 3, start * 1000

    def tv_state(self, need_focus=False):
        return self.state, self.pos, need_focus and self.fg


def settle():
    time.sleep(0.35)


class QueueTest(unittest.TestCase):
    def setUp(self):
        playqueue.GRACE_S, playqueue.POLL_S = 0.2, 0.05
        playqueue.video_info = lambda v: (v[:3], LENGTHS.get(v, 0))
        self.tv = FakeTV()
        self.q = playqueue.PlayQueue(self.tv.send, self.tv.tv_state, lambda: A)
        self.events = []
        self.q.listeners.append(self.events.append)

    def test_plays_immediately_when_idle_then_queues(self):
        self.assertEqual(self.q.add(A)[0], 0)
        self.assertEqual(self.q.add(B)[0], 1)  # within the launch grace period -> queued
        settle()
        self.tv.pos = 10_000
        self.assertEqual(self.q.add(C)[0], 2)  # mid-video -> queued
        self.assertEqual(self.tv.played, [A])

    def test_advances_at_end_of_video(self):
        self.q.add(A)
        self.q.add(B)
        settle()
        self.tv.pos = 19_000  # A is 20 s long
        settle()
        self.assertEqual(self.tv.played, [A, B])
        self.assertTrue(self.events and "Up next" in self.events[-1])

    def test_advances_when_autoplay_switches_video(self):
        self.q.add(A)
        self.q.add(B)
        settle()
        self.tv.pos = 15_000  # near the end
        settle()
        self.tv.pos = 1_000  # SmartTube autoplayed something else
        settle()
        self.assertEqual(self.tv.played, [A, B])

    def test_advances_when_stopped(self):
        self.q.add(A)
        self.q.add(B)
        settle()
        self.tv.state = 1
        settle()
        self.assertEqual(self.tv.played, [A, B])

    def test_skip_clear_and_play_now(self):
        self.assertIsNone(self.q.skip())
        self.q.add(A)
        self.q.add(B)
        self.q.add(C)
        self.assertEqual(self.q.skip().vid, B)
        self.assertEqual(self.q.play_now(D).vid, D)
        self.assertEqual([i.vid for i in self.q.items], [C])
        self.assertEqual(self.q.clear(), 1)
        self.assertEqual(self.tv.played, [A, B, D])

    def test_paused_outside_player_is_free(self):
        self.q.add(A)
        settle()
        self.tv.state, self.tv.pos = 2, 5_000
        with self.q._lock:
            self.assertTrue(self.q._busy())  # paused in the player -> keep it
            self.tv.fg = False
            self.assertFalse(self.q._busy())  # paused and the user left the player -> free


if __name__ == "__main__":
    unittest.main()
