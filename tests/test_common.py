import unittest
from unittest import mock

from updater import common


class CommonTests(unittest.TestCase):
    def test_clean_text_and_strip_html(self):
        self.assertEqual(common.clean_text("  Hello&nbsp;<b>world</b>\n "), "Hello <b>world</b>")
        self.assertEqual(common.strip_html("<p>Hello <b>world</b></p><script>evil()</script>"), "Hello world")
        self.assertEqual(common.clean_text("one two three four", 12), "one two…")

    def test_parse_likes(self):
        self.assertEqual(common.parse_likes("4.0k"), 4000)
        self.assertEqual(common.parse_likes("22.0K likes"), 22000)
        self.assertEqual(common.parse_likes("♥ 488"), 488)
        self.assertEqual(common.parse_likes("1,234 likes"), 1234)
        self.assertIsNone(common.parse_likes("no number"))

    def test_normalize_url(self):
        a = common.normalize_url("HTTPS://Example.com/game/?utm_source=x&b=2&a=1#frag")
        self.assertEqual(a, "https://example.com/game?a=1&b=2")
        self.assertEqual(common.normalize_url("https://example.com/game"), "https://example.com/game")
        self.assertEqual(common.normalize_url("HTTPS://Example.com/game/"), "https://example.com/game")

    def test_slugify_and_normalize_title(self):
        self.assertEqual(common.normalize_title("  The Great — Drive! "), "the great drive")
        self.assertEqual(common.slugify("Neon Drift 3D — Synthwave Highway Racer"), "neon-drift-3d-synthwave-highway-racer")
        self.assertEqual(common.slugify("!!!"), "game")
        self.assertLessEqual(len(common.slugify("word " * 40)), 58)

    def test_extract_model(self):
        self.assertEqual(common.extract_model("Made with Claude Opus 5.6"), "Claude Opus 5.6")
        self.assertEqual(common.extract_model("GPT-6.3 Astra"), "GPT-6.3 Astra")
        self.assertEqual(common.extract_model("Gemini 4 Neon"), "Gemini 4 Neon")
        self.assertEqual(common.extract_model("Fable 5.2"), "Claude Fable 5.2")
        self.assertEqual(common.extract_model("Claude Opus 5.5"), "Claude Opus 5.5")
        self.assertEqual(common.extract_model("Kimi K3.1"), "Kimi K3.1")
        self.assertEqual(common.extract_model("GLM-5.4"), "GLM-5.4")
        self.assertEqual(common.extract_model("Made with Claude Fable 5.3 and Three.js"), "Claude Fable 5.3")
        self.assertIsNone(common.extract_model("A handmade Unity game"))
        self.assertIsNone(common.extract_model("Claude Opus 5.6", require_cue=True))
        self.assertEqual(common.extract_model("Built with Claude Opus 5.6", require_cue=True), "Claude Opus 5.6")

    def test_classification(self):
        self.assertEqual(common.classify_topic("Neon Drift 3D", "A synthwave highway racer with nitro"), "driving")
        self.assertEqual(common.classify_topic("Reef Diver", "Explore a coral reef underwater"), "water")
        self.assertEqual(common.classify_topic("Quiet Planet", "A small walkable diorama"), "scenes")
        self.assertTrue(common.looks_stylised("Pixel art dungeon", "a roguelike"))
        self.assertFalse(common.looks_stylised("Shuto Edenfall", "Open-world racing game turned cyberpunk"))

    def test_is_public_http_url_rejects_local_and_private(self):
        bad = [
            "", "not a url", "ftp://example.com/x", "javascript:alert(1)",
            "http://localhost/x", "http://localhost:8080/x", "http://127.0.0.1/x",
            "http://10.0.0.5/x", "http://192.168.1.10/x", "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/x", "https://user:pass@example.com/x", "https://example.com:8443/x",
            "http://foo.local/x", "http://intranet/x", "https://example.com:abc/x",
        ]
        for url in bad:
            with self.subTest(url=url):
                self.assertFalse(common.is_public_http_url(url))

    def test_is_public_http_url_accepts_public_hosts(self):
        with mock.patch.object(common, "_resolve_host", return_value=("93.184.216.34",)):
            self.assertTrue(common.is_public_http_url("https://example.com/game/"))
        with mock.patch.object(common, "_resolve_host", return_value=("10.0.0.7",)):
            self.assertFalse(common.is_public_http_url("https://rebind.example/game/"))
        with mock.patch.object(common, "_resolve_host", return_value=("93.184.216.34", "192.168.1.2")):
            self.assertFalse(common.is_public_http_url("https://mixed.example/game/"))
        with mock.patch.object(common, "_resolve_host", return_value=()):
            self.assertFalse(common.is_public_http_url("https://missing.example/game/"))


if __name__ == "__main__":
    unittest.main()
