import json
import unittest

from updater import sources


class FakeResponse:
    def __init__(self, text="", data=None, status=200):
        self.status_code = status
        self.text = text
        self.content = text.encode("utf-8")
        self._data = data

    def json(self):
        if self._data is not None:
            return self._data
        return json.loads(self.text)


class FakeSession:
    def __init__(self, responses):
        self.responses = responses
        self.requested = []

    def get(self, url, timeout=30):
        self.requested.append(url)
        value = self.responses.get(url)
        if value is None:
            return FakeResponse("not found", status=404)
        if isinstance(value, Exception):
            raise value
        return value


BEATAPI_FIXTURE = [
    {
        "id": "play-neon-drift-3d", "slug": "play-neon-drift-3d", "playable": True,
        "gameUrl": "https://beatapi.github.io/awesome-ai-games/games/neon-drift-3d/",
        "liveUrl": "https://beatapi.github.io/awesome-ai-games/games/neon-drift-3d/",
        "modelLabel": "Claude Fable 5.2", "title": "Neon Drift 3D — Synthwave Highway Racer",
        "summary": "Single-file pseudo-3D OutRun synthwave racer with nitro boost.",
        "stack": ["Single HTML", "Playable Now"], "likes": 0, "author": "BeatAPI Arcade",
        "genre": "Racing & Flight", "selfHosted": True,
    },
    {
        "id": "starry", "playable": True, "liveUrl": "https://starrynightrider.com",
        "modelLabel": "Claude Fable 5.2", "title": "Starry Nightrider",
        "summary": "Van Gogh riding through his Starry Night, as a game.",
        "likes": 17949, "author": "@ebbyamir", "genre": "Racing, Flight & Rhythm",
    },
    {
        "id": "video-only", "playable": False, "liveUrl": "https://example.com/video",
        "modelLabel": "Claude Fable 5.2", "title": "A demo video",
    },
]


class BeatAPITests(unittest.TestCase):
    def test_parse_beatapi_filters_unplayable_and_normalises(self):
        cands = sources.parse_beatapi(BEATAPI_FIXTURE)
        self.assertEqual(len(cands), 2)
        first, second = cands
        self.assertEqual(first.source, "beatapi")
        self.assertEqual(first.title, "Neon Drift 3D — Synthwave Highway Racer")
        self.assertEqual(first.models, ["Claude Fable 5.2"])
        self.assertEqual(first.model_label, "Claude Fable 5.2")
        self.assertIsNone(first.likes)  # zero likes treated as not recorded
        self.assertEqual(first.creator, "BeatAPI Arcade")
        self.assertEqual(first.url, "https://beatapi.github.io/awesome-ai-games/games/neon-drift-3d/")
        self.assertIn("Racing & Flight", first.tags)
        self.assertEqual(second.likes, 17949)
        self.assertEqual(second.creator, "@ebbyamir")

    def test_collect_beatapi_handles_fetch_error(self):
        session = FakeSession({sources.BEATAPI_URL: RuntimeError("boom")})
        res = sources.collect_beatapi(session)
        self.assertEqual(res.candidates, [])
        self.assertEqual(len(res.errors), 1)
        self.assertIn("beatapi", res.errors[0])


OPUS_FIXTURE = """
<table>
<tr>
<td width="33%" valign="top">
<a href="https://games.tslop.org/slopwater-opus/"><img src="../assets/gifs/112.gif" width="100%" alt="Slopwater"></a><br>
<b><a href="https://games.tslop.org/slopwater-opus/">Slopwater</a></b><br>
<sub>🆕 · <a href="https://x.com/theo">@theo</a> · ♥ 4.0k · <a href="https://x.com/theo/status/2135100311656366451">▶ Video</a></sub><br>
<sub>Play the Opus 5.6 edition in your browser and watch the trailer recorded in the same build.</sub>
</td>
<td width="33%" valign="top">
<a href="https://claude.ai/artifact/abc"><img src="../assets/gifs/026.gif" alt="Motion"></a><br>
<b><a href="https://claude.ai/artifact/abc">Motion-controlled snowboarding</a></b><br>
<sub>🆕 · <a href="https://x.com/maxleiter">@maxleiter</a> · ♥ 488</sub><br>
<sub>Lean in front of your webcam and the rider on screen leans too.</sub>
</td>
</tr>
</table>
"""


class AwesomeOpusTests(unittest.TestCase):
    def test_parse_cards(self):
        cands = sources.parse_awesome_opus(OPUS_FIXTURE, "all/games.md")
        self.assertEqual(len(cands), 2)
        first = cands[0]
        self.assertEqual(first.title, "Slopwater")
        self.assertEqual(first.url, "https://games.tslop.org/slopwater-opus/")
        self.assertEqual(first.creator, "@theo")
        self.assertEqual(first.likes, 4000)
        self.assertEqual(first.models, ["Claude Opus 5.6"])
        self.assertEqual(first.desc, "Play the Opus 5.6 edition in your browser and watch the trailer recorded in the same build.")
        self.assertEqual(first.category, "games")
        self.assertEqual(first.attribution[:20], "awesome-opus-5.6 lis")
        second = cands[1]
        self.assertEqual(second.creator, "@maxleiter")
        self.assertEqual(second.likes, 488)
        self.assertTrue(second.url.startswith("https://claude.ai/artifact/"))

    def test_collect_awesome_opus_partial_failure(self):
        session = FakeSession({
            sources.AWESOME_OPUS_BASE + "all/games.md": FakeResponse(OPUS_FIXTURE),
            sources.AWESOME_OPUS_BASE + "all/3d-worlds.md": FakeResponse("missing", status=500),
        })
        res = sources.collect_awesome_opus(session)
        self.assertEqual(len(res.candidates), 2)
        self.assertEqual(len(res.errors), 1)
        self.assertEqual(res.stats["awesome-opus"]["cards"], 2)


AGENT_OVERVIEW = '<section class="gallery-latest gallery-overview" data-overview="/ai-games/claude-opus-5-6/"></section>'
AGENT_GALLERY = """
<a class="card gallery-card" href="/ai-games/claude-opus-5-6/snowbody/" data-entry="snowbody" data-likes="1185" data-added="2026-12-22" data-published="2026-12-21" data-category="sports" data-tools="threejs webrtc" data-has-play data-preview="/x.mp4"><span class="card-media"></span><span class="card-body"><span class="card-line"><span class="card-name">Snowbody</span></span><span class="card-meta"><span class="card-agents">Max Leiter</span><span class="card-likes">1.2K likes</span></span></span></a>
<a class="card gallery-card" href="/ai-games/claude-opus-5-6/no-play/" data-entry="no-play" data-likes="5" data-added="2026-12-21" data-category="other"><span class="card-body"><span class="card-name">No play</span></span></a>
"""
AGENT_DETAIL = """
<html><head><title>Snowbody | AgentPlugins</title>
<meta name="description" content="Lean in front of your webcam and the rider on screen leans too. By Max Leiter.">
</head><body>
<h1>Snowbody: snowboarding with your whole body made with Claude Opus 5.6</h1>
<dl>
<div><dt>Made by</dt><dd><a href="https://x.com/maxleiter" target="_blank" rel="noopener">Max Leiter</a><span class="handle"> @maxleiter</span></dd></div>
<div><dt>Made with</dt><dd class="chips"><span class="chip">Claude Opus 5.6</span><span class="chip">Three.js</span></dd></div>
</dl>
<a class="btn btn-primary" href="https://snowbody.example/play/?x=1" target="_blank" rel="noopener" data-play data-track="play">Play</a>
</body></html>
"""


class AgentPluginsTests(unittest.TestCase):
    def test_parse_gallery_and_detail(self):
        cards = sources.parse_agentplugins_gallery(AGENT_GALLERY, "claude-opus-5-6")
        self.assertEqual(len(cards), 2)
        self.assertTrue(cards[0]["has_play"])
        self.assertFalse(cards[1]["has_play"])
        self.assertEqual(cards[0]["likes"], 1185)
        self.assertEqual(cards[0]["category"], "sports")
        self.assertEqual(cards[0]["tools"], ["threejs", "webrtc"])
        parsed = sources.parse_agentplugins_detail(AGENT_DETAIL, cards[0])
        self.assertEqual(parsed["play_url"], "https://snowbody.example/play/?x=1")
        self.assertEqual(parsed["title"], "Snowbody: snowboarding with your whole body")
        self.assertEqual(parsed["models"], ["Claude Opus 5.6"])
        self.assertEqual(parsed["tech"], ["Three.js"])
        self.assertEqual(parsed["creator"], "@maxleiter")
        self.assertEqual(parsed["desc"], "Lean in front of your webcam and the rider on screen leans too.")

    def test_collect_agentplugins_tracks_seen(self):
        url_overview = sources.AGENTPLUGINS_OVERVIEW
        url_gallery = sources.AGENTPLUGINS_ORIGIN + "/ai-games/claude-opus-5-6/"
        url_detail = sources.AGENTPLUGINS_ORIGIN + "/ai-games/claude-opus-5-6/snowbody/"
        session = FakeSession({
            url_overview: FakeResponse(AGENT_OVERVIEW),
            url_gallery: FakeResponse(AGENT_GALLERY),
            url_detail: FakeResponse(AGENT_DETAIL),
        })
        res = sources.collect_agentplugins(session, {}, "2026-12-24")
        self.assertEqual(len(res.candidates), 1)
        cand = res.candidates[0]
        self.assertEqual(cand.url, "https://snowbody.example/play/?x=1")
        self.assertEqual(cand.models, ["Claude Opus 5.6"])
        self.assertEqual(cand.creator, "@maxleiter")
        self.assertEqual(cand.likes, 1185)
        self.assertEqual(cand.listing, url_detail)
        self.assertEqual(res.seen_updates, {"/ai-games/claude-opus-5-6/snowbody/": "2026-12-24"})
        # Second run with the seen map performs no detail fetch.
        session2 = FakeSession({url_overview: FakeResponse(AGENT_OVERVIEW), url_gallery: FakeResponse(AGENT_GALLERY)})
        res2 = sources.collect_agentplugins(session2, res.seen_updates, "2026-12-25")
        self.assertEqual(res2.candidates, [])
        self.assertEqual(res2.stats["agentplugins"]["detailFetches"], 0)


if __name__ == "__main__":
    unittest.main()
