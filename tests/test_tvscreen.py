"""tvscreen: scrcpy arguments and TV lookup order, with adb stubbed out."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helper"))
import tubequeue  # noqa: E402
import tvscreen  # noqa: E402


class ScrcpyArgs(unittest.TestCase):
    def test_defaults(self):
        args = tvscreen.scrcpy_args("192.168.1.2")
        self.assertEqual(args[:2], ["-s", "192.168.1.2:5555"])
        self.assertIn("--no-audio", args)
        self.assertNotIn("--no-control", args)
        self.assertNotIn("--record", args)

    def test_options(self):
        args = tvscreen.scrcpy_args("192.168.1.2", view_only=True, audio=True, max_size=1280,
                                    bitrate="4M", record="tv.mkv")
        self.assertIn("--no-control", args)
        self.assertNotIn("--no-audio", args)
        self.assertEqual(args[args.index("--max-size") + 1], "1280")
        self.assertEqual(args[args.index("--video-bit-rate") + 1], "4M")
        self.assertEqual(args[-2:], ["--record", "tv.mkv"])


class FindTv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = tubequeue.CONFIG_PATH, tubequeue.connect, tubequeue.discover_fire_tv
        tubequeue.CONFIG_PATH = Path(self.tmp.name) / "config.json"
        self.reachable = set()
        self.discovered = None
        tubequeue.connect = lambda ip: (ip in self.reachable, "")
        tubequeue.discover_fire_tv = lambda hint: self.discovered

    def tearDown(self):
        tubequeue.CONFIG_PATH, tubequeue.connect, tubequeue.discover_fire_tv = self.saved
        self.tmp.cleanup()

    def test_explicit_ip(self):
        self.reachable = {"192.168.1.2"}
        self.assertEqual(tvscreen.find_tv("192.168.1.2"), "192.168.1.2")

    def test_config_ip(self):
        tubequeue.save_config({"tv_ip": "192.168.1.3"})
        self.reachable = {"192.168.1.3"}
        self.assertEqual(tvscreen.find_tv(""), "192.168.1.3")

    def test_discovery_does_not_write_config(self):
        self.discovered = "192.168.1.4"
        self.reachable = {"192.168.1.4"}
        self.assertEqual(tvscreen.find_tv(""), "192.168.1.4")
        self.assertFalse(tubequeue.CONFIG_PATH.exists())

    def test_explicit_ip_unreachable_does_not_search(self):
        self.discovered = "192.168.1.4"
        self.reachable = {"192.168.1.4"}
        with self.assertRaises(SystemExit):
            tvscreen.find_tv("192.168.1.9")


if __name__ == "__main__":
    unittest.main()
