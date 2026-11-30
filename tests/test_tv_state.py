"""tv_state() parsing of `dumpsys media_session`, with adb stubbed out."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helper"))
import tubequeue  # noqa: E402

DUMP = """24921.92 60651.66
  Sessions Stack - have 2 sessions:
    org.smarttube.stable org.smarttube.stable/org.smarttube.stable (userId=0)
      package=org.smarttube.stable
      active=true
      state=PlaybackState {state=%d, position=171987, buffered position=187133, speed=1.0, updated=24659490, actions=2360191, custom actions=[], active item id=0, error=null}
      metadata: size=7, description=null, null, null
      queueTitle=null, size=0
    spotify com.spotify.tv.android/spotify (userId=0)
      package=com.spotify.tv.android
      state=PlaybackState {state=3, position=5, buffered position=0, speed=1.0, updated=1, actions=0, custom actions=[], active item id=-1, error=null}
      queueTitle=null, size=0
"""


class TvState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tubequeue.CONFIG_PATH = Path(self.tmp.name) / "config.json"
        tubequeue.ensure_connected = lambda: "192.168.1.2"
        tubequeue._player_package = "org.smarttube.stable"
        self.state = 3
        tubequeue.adb = lambda *a, **k: (DUMP % self.state) if "media_session" in a[-1] else "mCurrentFocus=x org.smarttube.stable/y"

    def tearDown(self):
        self.tmp.cleanup()

    def test_playing_position_is_extrapolated(self):
        state, pos, fg = tubequeue.tv_state()
        self.assertEqual(state, 3)
        # 171987 ms at updated=24659490; uptime 24921920 ms -> +262430 ms
        self.assertEqual(pos, 171987 + 262430)
        self.assertFalse(fg)

    def test_paused_position_is_not_extrapolated(self):
        self.state = 2
        self.assertEqual(tubequeue.tv_state(True), (2, 171987, True))

    def test_no_session(self):
        tubequeue.adb = lambda *a, **k: "1.0 1.0\n  Sessions Stack - have 0 sessions:"
        self.assertEqual(tubequeue.tv_state(), (0, 0, False))


if __name__ == "__main__":
    unittest.main()
