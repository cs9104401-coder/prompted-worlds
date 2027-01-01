import copy
import unittest
from datetime import date

from updater import store
from updater.sources import Candidate
from updater.verify import build_game_entry


def sample_auto_item(gid="auto-test-game", title="Auto Test Racer", url="https://auto-test.example/game/", model="Claude Opus 5.6"):
    cand = Candidate(
        source="beatapi", source_id="auto-test", title=title, url=url,
        desc="Race a small car around a generated circuit at sunset.",
        models=[model], model_label=model, creator="@tester", likes=1234,
        tags=["Racing"], listing="https://example.com/list", attribution="fixture",
    )
    return build_game_entry(cand, gid, [model], today_label="24 Dec 2026", today_iso="2026-12-24")


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.site = store.load_site()
        self.base_count = sum(1 for g in self.site["games"] if not g.get("autoAdded"))
        # The live site.json may already carry auto-added entries from earlier updater runs.
        self.base_auto = sum(1 for g in self.site["games"] if g.get("autoAdded"))

    def test_merge_adds_entry_and_updates_stats(self):
        item = sample_auto_item()
        merged = store.merge_auto_games(self.site, [item], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        self.assertEqual(len(merged["games"]), self.base_count + 1)
        added = [g for g in merged["games"] if g.get("autoAdded")]
        self.assertEqual(len(added), 1)  # previous auto entries are stripped, only the fresh list is replayed
        mine = [g for g in added if g["id"] == "auto-test-game"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["preview"]["file"], "thumbs/auto-test-game.webp")
        meta = merged["meta"]
        self.assertEqual(meta["updatedOn"], "24 Dec 2026")
        self.assertEqual(meta["updatedOnIso"], "2026-12-24")
        self.assertEqual(meta["checkedOn"], self.site["meta"]["checkedOn"])  # original check date stays
        self.assertEqual(meta["stats"]["playable"], self.base_count + 1)
        self.assertEqual(meta["stats"]["realistic"], meta["stats"]["playable"] - meta["stats"]["stylised"])
        self.assertEqual(meta["autoAddedCount"], 1)
        base_capture = sum(1 for g in self.site["games"] if not g.get("autoAdded") and (g.get("preview") or {}).get("kind") == "capture")
        self.assertEqual(meta["previewKinds"]["capture"], base_capture + 1)
        self.assertIn("Claude Opus 5.6", [m["name"] for m in meta["modelCounts"]])
        self.assertEqual(sum(m["count"] for m in meta["modelCounts"]), self.base_count + 1)
        self.assertEqual(sum(t["count"] for t in meta["topicCounts"]), self.base_count + 1)
        # base input must not be mutated
        self.assertEqual(len([g for g in self.site["games"] if g.get("autoAdded")]), self.base_auto)

    def test_merge_is_idempotent(self):
        item = sample_auto_item()
        once = store.merge_auto_games(self.site, [item], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        twice = store.merge_auto_games(once, [item], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        self.assertEqual(len(once["games"]), len(twice["games"]))
        self.assertEqual(once["meta"]["stats"], twice["meta"]["stats"])
        # merge_auto_games always rebuilds from plain base + the given auto list, so the
        # stale auto entries already inside `once` are replaced by the fresh list (1 item).
        self.assertEqual(sum(1 for g in twice["games"] if g.get("autoAdded")), 1)
        self.assertEqual(once["meta"]["stats"], twice["meta"]["stats"])

    def test_merge_dedupes_urls_and_drops_stale_auto_entries(self):
        item = sample_auto_item()
        merged = store.merge_auto_games(self.site, [item], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        # Removing it from auto list removes it from the merged site again.
        removed = store.merge_auto_games(merged, [], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        self.assertFalse(any(g.get("autoAdded") for g in removed["games"]))
        # A URL already in the base catalogue is never duplicated.
        base = next(g for g in self.site["games"] if not g.get("autoAdded") and not g.get("stylised"))
        dup = copy.deepcopy(item)
        dup["id"] = "dup-id"
        dup["url"] = base["url"]
        merged2 = store.merge_auto_games(self.site, [dup], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        self.assertEqual(len(merged2["games"]), self.base_count)

    def test_stylised_and_othermodel_counts(self):
        stylised = sample_auto_item("auto-pixel", "Pixel Art Puzzler", "https://auto-test.example/pixel/")
        stylised["stylised"] = True
        stylised["chapter"] = "stylised"
        other = sample_auto_item("auto-minimax", "Rally Stage", "https://auto-test.example/rally/", model="MiniMax M4")
        other["chapter"] = "othermodels"
        base_stylised = sum(1 for g in self.site["games"] if not g.get("autoAdded") and g.get("stylised"))
        merged = store.merge_auto_games(self.site, [stylised, other], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        self.assertEqual(merged["meta"]["stats"]["stylised"], base_stylised + 1)
        self.assertEqual(merged["meta"]["stats"]["playable"], self.base_count + 2)
        self.assertIn("MiniMax M4", [m["name"] for m in merged["meta"]["modelCounts"]])

    def test_write_and_refresh_index_roundtrip(self):
        item = sample_auto_item()
        merged = store.merge_auto_games(self.site, [item], updated_label="24 Dec 2026", updated_iso="2026-12-24")
        html = (store.ROOT / "index.html").read_text(encoding="utf-8")
        new_html = store.refresh_index_html(html, merged)
        stats = merged["meta"]["stats"]
        self.assertIn(f"field guide to {stats['playable']} playable browser worlds", new_html)
        self.assertIn(f"content=\"{stats['playable']} playable AI-built worlds", new_html)
        self.assertIn(f"not counted among the {stats['realistic']} realistic worlds", new_html)
        self.assertIn('<time data-updated datetime="2026-12-24">24 Dec 2026</time>', new_html)
        self.assertNotIn('data-updated datetime="2026-12-23"', new_html)
        self.assertIn(f'data-stat="playable">{stats["playable"]}<', new_html)
        self.assertIn("Original links checked 23 Dec 2026", new_html)
        # Idempotent
        self.assertEqual(store.refresh_index_html(new_html, merged), new_html)


class IdAndPendingTests(unittest.TestCase):
    def test_make_unique_id(self):
        existing = {"neon-drift", "neon-drift-2"}
        self.assertEqual(store.make_unique_id("Neon Drift", existing), "neon-drift-3")
        self.assertEqual(store.make_unique_id("Brand New Game", existing), "brand-new-game")
        self.assertEqual(store.make_unique_id("!!!", existing), "game")

    def test_should_skip_pending(self):
        today = date(2026, 12, 24)
        self.assertTrue(store.should_skip_pending({"reason": "sign-in:claude", "attempts": 1, "lastTried": "2026-12-24"}, today))
        self.assertTrue(store.should_skip_pending({"reason": "not-a-game-link: repo", "attempts": 1, "lastTried": "2020-01-01"}, today))
        self.assertTrue(store.should_skip_pending({"reason": "timeout", "attempts": 1, "lastTried": "2026-12-20"}, today))
        self.assertFalse(store.should_skip_pending({"reason": "timeout", "attempts": 1, "lastTried": "2026-12-01"}, today))
        self.assertTrue(store.should_skip_pending({"reason": "timeout", "attempts": 3, "lastTried": "2026-01-01"}, today))

    def test_record_pending_keeps_first_seen_and_counts_attempts(self):
        pending = {"items": {}}
        cand = Candidate(source="beatapi", source_id="x", title="A | Game", url="https://example.com/a/", models=["Claude Opus 5.6"], model_label="Claude Opus 5.6")
        r1 = store.record_pending(pending, cand, "timeout", today_iso="2026-12-24")
        r2 = store.record_pending(pending, cand, "no-playable-canvas", today_iso="2027-01-05")
        self.assertEqual(r2["attempts"], 2)
        self.assertEqual(r2["firstSeen"], r1["firstSeen"])
        self.assertEqual(r2["reason"], "no-playable-canvas")
        self.assertEqual(len(pending["items"]), 1)
        md = store.render_pending_markdown(pending)
        self.assertIn("A \\| Game", md)
        self.assertIn("`no-playable-canvas` × 1", md)
        self.assertNotIn("A | Game", md)

    def test_prune_seen(self):
        seen = {"agentplugins": {"/old/": "2026-01-01", "/new/": "2026-12-20", "/bad/": "nope"}}
        out = store.prune_seen(seen, date(2026, 12, 24), days=150)
        self.assertEqual(list(out["agentplugins"].keys()), ["/new/"])


class CatalogueKeyTests(unittest.TestCase):
    def test_keys_cover_play_urls_and_auto_listed_urls(self):
        item = sample_auto_item()
        item["listedUrl"] = "http://auto-test.example/old-home/"
        site = {"games": [{"url": "https://base.example/game/"}, {"url": ""}, {}]}
        keys = store.catalogue_url_keys(site, [item])
        self.assertEqual(
            keys,
            {
                "https://base.example/game",
                "https://auto-test.example/game",
                "http://auto-test.example/old-home",
            },
        )

    def test_listed_source_url_prevents_re_adding_the_same_source_candidate(self):
        item = sample_auto_item(url="https://auto-test.example/game/")
        cand = Candidate(source="beatapi", source_id="auto-test", title="Auto Test Racer", url="http://auto-test.example/old-home")
        self.assertNotEqual(store.pending_key(cand.url), store.normalize_url(item["url"]))
        keys = store.catalogue_url_keys({"games": []}, [{**item, "listedUrl": cand.url}])
        self.assertIn(store.pending_key(cand.url), keys)


if __name__ == "__main__":
    unittest.main()
