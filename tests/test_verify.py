import unittest
from unittest import mock

from PIL import Image, ImageDraw

from updater import verify
from updater.sources import Candidate


def make_obs(**overrides):
    base = dict(
        requested_url="https://game.example/play/",
        final_url="https://game.example/play/",
        status=200,
        title="Neon Drift 3D — Synthwave Highway Racer",
        h1="Neon Drift 3D",
        meta_description="A synthwave racer",
        text="SCORE 0\nWASD to drive\nArrow keys to steer",
        canvases=[{"w": 1280, "h": 720, "x": 0, "y": 0, "visible": True}],
        viewport=(1280, 800),
    )
    base.update(overrides)
    return verify.PageObservation(**base)


class ModelAndUrlGateTests(unittest.TestCase):
    def test_resolve_models(self):
        models, err = verify.resolve_models(["Claude Opus 5.6"])
        self.assertEqual((models, err), (["Claude Opus 5.6"], None))
        models, err = verify.resolve_models(["Fable 5.2", "GPT-6.2 Astra"])
        self.assertEqual(models, ["Claude Fable 5.2", "GPT-6.2 Astra"])
        models, err = verify.resolve_models([], "Claude Opus 5.6")
        self.assertEqual(models, ["Claude Opus 5.6"])
        models, err = verify.resolve_models(["Unity Engine"])
        self.assertEqual(models, [])
        self.assertEqual(err, "unrecognised-model:Unity Engine")
        models, err = verify.resolve_models([])
        self.assertEqual((models, err), ([], "no-model-credit"))

    def test_host_gate(self):
        self.assertEqual(verify.host_gate("https://claude.ai/artifact/abc"), ("claude", "sign-in:claude"))
        self.assertEqual(verify.host_gate("https://aistudio.google.com/apps/123"), ("google", "sign-in:google"))
        self.assertEqual(verify.host_gate("https://chatgpt.com/s/abc")[0], "openai")
        auth, reason = verify.host_gate("https://github.com/someone/game")
        self.assertEqual(auth, "")
        self.assertTrue(reason.startswith("not-a-game-link"))
        self.assertIsNone(verify.host_gate("https://beatapi.github.io/awesome-ai-games/games/x/"))
        self.assertIsNone(verify.host_gate("https://shuto.tokengremlin.chatgpt.site/"))
        self.assertTrue(verify.is_chatgpt_site("https://shuto.tokengremlin.chatgpt.site/"))
        self.assertFalse(verify.is_chatgpt_site("https://chatgpt.com/s/abc"))

    def test_canonical_play_url(self):
        self.assertEqual(
            verify.canonical_play_url("https://Game.example/play/?utm_source=x&a=1#frag"),
            "https://game.example/play/?a=1",
        )


class EvaluateObservationTests(unittest.TestCase):
    def setUp(self):
        self.pub = mock.patch.object(verify, "is_public_http_url", return_value=True)
        self.pub.start()

    def tearDown(self):
        self.pub.stop()

    def test_ok(self):
        self.assertEqual(verify.evaluate_observation(make_obs(), "Neon Drift 3D — Synthwave Highway Racer"), (True, "ok"))

    def test_status_and_scheme(self):
        self.assertEqual(verify.evaluate_observation(make_obs(status=403), "Neon Drift 3D"), (False, "http-status:403"))
        self.assertEqual(verify.evaluate_observation(make_obs(status=None), "Neon Drift 3D"), (False, "http-status:None"))
        self.assertEqual(
            verify.evaluate_observation(make_obs(final_url="http://game.example/play/"), "Neon Drift 3D"),
            (False, "not-https"),
        )

    def test_redirect_to_gate_or_private(self):
        obs = make_obs(final_url="https://claude.ai/artifact/abc")
        self.assertEqual(verify.evaluate_observation(obs, "Neon Drift 3D"), (False, "sign-in:claude"))
        with mock.patch.object(verify, "is_public_http_url", return_value=False):
            self.assertEqual(
                verify.evaluate_observation(make_obs(), "Neon Drift 3D"), (False, "final-url-not-public")
            )

    def test_canvas_requirements(self):
        small = make_obs(canvases=[{"w": 200, "h": 120, "x": 0, "y": 0, "visible": True}])
        self.assertEqual(verify.evaluate_observation(small, "Neon Drift 3D"), (False, "no-playable-canvas"))
        hidden = make_obs(canvases=[{"w": 1280, "h": 720, "x": 0, "y": 0, "visible": False}])
        self.assertEqual(verify.evaluate_observation(hidden, "Neon Drift 3D"), (False, "no-playable-canvas"))
        offscreen = make_obs(canvases=[{"w": 1280, "h": 720, "x": 1400, "y": 0, "visible": True}])
        self.assertEqual(verify.evaluate_observation(offscreen, "Neon Drift 3D"), (False, "no-playable-canvas"))
        self.assertEqual(verify.evaluate_observation(make_obs(canvases=[]), "Neon Drift 3D"), (False, "no-playable-canvas"))

    def test_wall_patterns(self):
        sign_in = make_obs(text="Sign in to continue playing this game.")
        self.assertEqual(verify.evaluate_observation(sign_in, "Neon Drift 3D"), (False, "sign-in-wall"))
        challenge = make_obs(title="Just a moment...", text="Checking your browser before accessing.")
        self.assertEqual(verify.evaluate_observation(challenge, "Neon Drift 3D"), (False, "bot-challenge"))
        nojs = make_obs(text="Please enable JavaScript to run this game.")
        self.assertEqual(verify.evaluate_observation(nojs, "Neon Drift 3D"), (False, "requires-javascript"))
        missing = make_obs(title="404 Not Found", text="Page not found")
        self.assertEqual(verify.evaluate_observation(missing, "Neon Drift 3D"), (False, "error-page"))

    def test_title_relevance(self):
        obs = make_obs(title="Some other website", h1="Welcome", meta_description="", text="Nothing relevant here.")
        self.assertEqual(verify.evaluate_observation(obs, "Neon Drift 3D"), (False, "title-mismatch"))
        # A title fragment in the page title is enough.
        obs2 = make_obs(title="Neon Drift 3D", h1="", text="loading")
        self.assertEqual(verify.evaluate_observation(obs2, "Neon Drift 3D — Synthwave Highway Racer"), (True, "ok"))
        # Non-Latin titles skip the token check rather than failing on transliteration.
        self.assertEqual(verify.evaluate_observation(make_obs(title="x", text="y"), "机の上のブラックホール"), (True, "ok"))


class ImageQualityTests(unittest.TestCase):
    def test_blank_and_solid_fail_but_rich_gradient_passes(self):
        white = Image.new("RGB", (800, 500), (255, 255, 255))
        self.assertFalse(verify.is_meaningful_image(white)[0])
        dark = Image.new("RGB", (800, 500), (4, 4, 8))
        self.assertFalse(verify.is_meaningful_image(dark)[0])

        rich = Image.new("RGB", (800, 500))
        px = rich.load()
        for y in range(500):
            for x in range(800):
                px[x, y] = ((x * 255) // 800, (y * 255) // 500, ((x + y) * 131) % 256)
        draw = ImageDraw.Draw(rich)
        draw.rectangle((100, 80, 360, 260), fill=(255, 60, 20))
        draw.ellipse((480, 180, 720, 420), fill=(20, 40, 200))
        ok, metrics = verify.is_meaningful_image(rich)
        self.assertTrue(ok, metrics)
        self.assertGreater(metrics["std"], 15)

    def test_frame_to_webp_is_800x500(self):
        import io

        rich = Image.new("RGB", (1280, 800), (30, 60, 90))
        ImageDraw.Draw(rich).rectangle((200, 100, 900, 650), fill=(240, 180, 30))
        data = verify.frame_to_webp(rich)
        self.assertTrue(data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        im = Image.open(io.BytesIO(data))
        self.assertEqual(im.size, (800, 500))


class BuildEntryTests(unittest.TestCase):
    def make_cand(self, title="Neon Drift 3D", desc="Race a neon car on a highway at sunset.", url="https://game.example/play/", tags=()):
        return Candidate(
            source="beatapi", source_id="x", title=title, url=url, desc=desc,
            models=["Claude Opus 5.6"], model_label="Claude Opus 5.6", creator="@tester", likes=1234,
            tags=list(tags), listing="https://example.com/list", attribution="fixture",
        )

    def entry(self, **kwargs):
        models = kwargs.pop("models", ["Claude Opus 5.6"])
        return verify.build_game_entry(
            self.make_cand(**kwargs), "neon-drift-3d", models, today_label="24 Dec 2026", today_iso="2026-12-24"
        )

    def test_chapters(self):
        self.assertEqual(self.entry()["chapter"], "driving")
        self.assertEqual(self.entry(models=["MiniMax M4"])["chapter"], "othermodels")
        self.assertEqual(self.entry(models=["Gemini 4 Neon"])["chapter"], "driving")
        self.assertEqual(self.entry(models=["Gemini Neon"])["chapter"], "othermodels")
        self.assertEqual(self.entry(title="Pixel Art Puzzler", desc="A cosy pixel art puzzle.")["chapter"], "stylised")
        self.assertTrue(self.entry(title="Pixel Art Puzzler", desc="A cosy pixel art puzzle.")["stylised"])
        self.assertEqual(self.entry(models=["Claude Opus 5.6", "GPT-6.3 Astra"])["chapter"], "driving")

    def test_entry_fields(self):
        e = self.entry()
        self.assertEqual(e["id"], "neon-drift-3d")
        self.assertEqual(e["model"], "Claude Opus 5.6")
        self.assertEqual(e["modelFamily"], "Claude Opus 5.6")
        self.assertEqual(e["models"], ["Claude Opus 5.6"])
        self.assertEqual(e["likes"], 1234)
        self.assertEqual(e["creator"], "@tester")
        self.assertEqual(e["url"], "https://game.example/play/")
        self.assertTrue(e["autoAdded"])
        self.assertTrue(e["preview"]["file"] == "thumbs/neon-drift-3d.webp")
        self.assertEqual(e["preview"]["kind"], "capture")
        self.assertFalse(e["needsBrowserHeaders"])
        self.assertIsNone(e["auth"])
        chat = self.entry(url="https://demo.tokengremlin.chatgpt.site/")
        self.assertTrue(chat["needsBrowserHeaders"])
        self.assertEqual(chat["preview"]["source"], "https://demo.tokengremlin.chatgpt.site/")
        blank = self.entry(desc="")
        self.assertIn("Claude Opus 5.6", blank["desc"])

    def test_entry_keeps_listed_url_only_when_source_url_differs_from_play_url(self):
        self.assertNotIn("listedUrl", self.entry())
        moved = verify.build_game_entry(
            self.make_cand(url="http://game.example/old"),
            "neon-drift-3d",
            ["Claude Opus 5.6"],
            today_label="24 Dec 2026",
            today_iso="2026-12-24",
            url="https://game.example/play/",
        )
        self.assertEqual(moved["url"], "https://game.example/play/")
        self.assertEqual(moved["listedUrl"], "http://game.example/old")
        same = verify.build_game_entry(
            self.make_cand(url="http://game.example/play"),
            "neon-drift-3d",
            ["Claude Opus 5.6"],
            today_label="24 Dec 2026",
            today_iso="2026-12-24",
            url="http://game.example/play",
        )
        self.assertNotIn("listedUrl", same)


if __name__ == "__main__":
    unittest.main()
