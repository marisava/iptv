import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "build_playlist.py"
spec = importlib.util.spec_from_file_location("build_playlist", MODULE_PATH)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

class PlaylistBuilderTests(unittest.TestCase):
    def test_parse_m3u_entry(self):
        data = b'#EXTM3U\n#EXTINF:-1 tvg-id="test.ua" group-title="News",Test Channel\nhttps://example.com/live.m3u8\n'
        items = builder.parse_m3u(data, "test")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["tvg-id"], "test.ua")
        self.assertEqual(items[0]["name"], "Test Channel")
        self.assertEqual(items[0]["url"], "https://example.com/live.m3u8")

    def test_normalization(self):
        self.assertEqual(builder.norm("Канал HD"), builder.norm("Канал"))

    def test_deduplicate_by_tvg_id(self):
        rows = [
            {"tvg-id": "same", "name": "One", "url": "https://a"},
            {"tvg-id": "same", "name": "Two", "url": "https://b"},
        ]
        self.assertEqual(len(builder.deduplicate(rows)), 1)

    def test_m3u_header_contains_epg_url(self):
        rendered = builder.m3u_text([{"name": "Test", "url": "https://example.com"}], True)
        self.assertTrue(rendered.startswith("#EXTM3U x-tvg-url="))

if __name__ == "__main__":
    unittest.main()
