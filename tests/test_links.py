import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "helper"))
from telegram_bot import parse_time, parse_youtube  # noqa: E402


class ParseTime(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_time(None), 0)
        self.assertEqual(parse_time("90"), 90)
        self.assertEqual(parse_time("90s"), 90)
        self.assertEqual(parse_time("1m30s"), 90)
        self.assertEqual(parse_time("1h2m3s"), 3723)
        self.assertEqual(parse_time("garbage"), 0)


class ParseYoutube(unittest.TestCase):
    def test_link_shapes(self):
        cases = {
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ": ("dQw4w9WgXcQ", 0),
            "https://youtu.be/dQw4w9WgXcQ?t=42": ("dQw4w9WgXcQ", 42),
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=1m5s": ("dQw4w9WgXcQ", 65),
            "https://www.youtube.com/shorts/dQw4w9WgXcQ": ("dQw4w9WgXcQ", 0),
            "https://www.youtube.com/live/dQw4w9WgXcQ?si=abc": ("dQw4w9WgXcQ", 0),
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ": ("dQw4w9WgXcQ", 0),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ#t=10": ("dQw4w9WgXcQ", 10),
            "https://youtu.be/dQw4w9WgXcQ).": ("dQw4w9WgXcQ", 0),
        }
        for url, want in cases.items():
            with self.subTest(url=url):
                self.assertEqual(parse_youtube(url), want)

    def test_rejects(self):
        for url in ["https://example.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=short",
                    "https://www.youtube.com/@channel", "not a url"]:
            with self.subTest(url=url):
                self.assertIsNone(parse_youtube(url))


if __name__ == "__main__":
    unittest.main()
