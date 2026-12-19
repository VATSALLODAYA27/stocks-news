"""Run from the project folder: python -m unittest discover tests"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import radar  # noqa: E402

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>NSA urges post-quantum &lt;b&gt;encryption&lt;/b&gt;</title><link>https://example.com/a</link>
<description>&lt;p&gt;Move now&lt;/p&gt;</description><pubDate>Wed, 03 Dec 2026 14:00:00 GMT</pubDate></item>
<item><title>No date here</title><link>https://example.com/b</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Fed signals rate cut</title><link rel="alternate" href="https://example.com/c"/>
<summary>Markets rally</summary><updated>2026-12-03T10:00:00Z</updated></entry>
</feed>"""

THEMES = [
    {"theme": "Cyber", "keywords": ["encryption", "NSA"], "stocks": []},
    {"theme": "Rates", "keywords": ["Fed", "rate cut"], "stocks": []},
    {"theme": "Gold", "keywords": ["gold"], "stocks": []},
    {"theme": "Oil", "keywords": ["OPEC+"], "stocks": []},
]


def item(title, summary=""):
    return {"title": title, "summary": summary}


class ParseTests(unittest.TestCase):
    def test_rss(self):
        a, b = radar.parse(RSS)
        self.assertEqual(a["title"], "NSA urges post-quantum encryption")  # HTML stripped
        self.assertEqual(a["summary"], "Move now")
        self.assertEqual(a["published"], datetime(2026, 12, 3, 14, tzinfo=timezone.utc))
        self.assertIsNone(b["published"])

    def test_atom(self):
        (c,) = radar.parse(ATOM)
        self.assertEqual(c["link"], "https://example.com/c")
        self.assertEqual(c["published"], datetime(2026, 12, 3, 10, tzinfo=timezone.utc))


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.themes = radar.compile_themes([dict(t) for t in THEMES])

    def names(self, text):
        return [t["theme"] for t, _ in radar.match(item(text), self.themes)]

    def test_capitalised_keywords_match_exactly(self):
        self.assertEqual(self.names("Fed holds rates"), ["Rates"])
        self.assertEqual(self.names("Investors are fed up"), [])

    def test_lowercase_keywords_ignore_case(self):
        self.assertEqual(self.names("GOLD hits record"), ["Gold"])

    def test_whole_words_only(self):
        self.assertEqual(self.names("Goldman Sachs upgrades banks"), [])

    def test_keyword_ending_in_symbol(self):
        self.assertEqual(self.names("OPEC+ agrees output cut"), ["Oil"])

    def test_hits_reported(self):
        (t, hits), = radar.match(item("New encryption rules", "NSA advisory"), self.themes)
        self.assertEqual(hits, ["encryption", "nsa"])


class BuildTests(unittest.TestCase):
    def test_window_dedupe_and_safety(self):
        themes = radar.compile_themes([dict(t) for t in THEMES])
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        fresh = {"title": "Fed cuts", "summary": "", "link": "https://x.com/1", "published": now}
        old = {**fresh, "title": "Fed old news", "link": "https://x.com/2", "published": now - timedelta(days=3)}
        dup = {**fresh, "link": "https://x.com/3"}  # same title from another feed
        evil = {**fresh, "title": "Fed evil", "link": "javascript:alert(1)"}
        undated = {**fresh, "title": "Fed undated", "link": "https://x.com/4", "published": None}
        results = [({"name": "A"}, [fresh, old, evil, undated], None), ({"name": "B"}, [dup], None)]
        groups = radar.build(results, themes, since=now - timedelta(hours=18))
        self.assertEqual([i["link"] for g in groups for i in g["items"]], ["https://x.com/1"])

    def test_live_blog_shows_once_with_newest_headline(self):
        themes = radar.compile_themes([dict(t) for t in THEMES])
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        old = {"title": "Fed live: markets wait", "summary": "", "link": "https://x.com/live", "published": now - timedelta(hours=2)}
        new = {**old, "title": "Fed live: rate cut announced", "published": now}
        groups = radar.build([({"name": "A"}, [old, new], None)], themes, since=now - timedelta(hours=5))
        self.assertEqual([i["title"] for g in groups for i in g["items"]], ["Fed live: rate cut announced"])

    def test_report_cannot_be_broken_by_feed_text(self):
        themes = radar.compile_themes([dict(THEMES[1], stocks=[{"symbol": "SBIN", "name": "SBI", "why": "bank"}])])
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        bad = {"title": "Fed </script><script>alert(1)</script>", "summary": "", "link": "https://x.com/1", "published": now}
        groups = radar.build([({"name": "A"}, [bad], None)], themes, since=now - timedelta(hours=1))
        page = radar.report_html(radar.report_data(groups, themes, now, now, [], 1))
        self.assertNotIn("</script><script>alert", page)
        self.assertIn("<\\/script>", page)


SIGNAL_SETS = {"price": {"positive": ["rises", "surge"], "negative": ["falls", "slump"]}}


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.oil = radar.compile_themes([{
            "theme": "Oil", "keywords": ["crude"], "signals": {"use": "price", "positive": ["output cut"]},
            "stocks": [{"symbol": "ONGC", "name": "", "why": ""},
                       {"symbol": "BPCL", "name": "", "why": "", "react": "opposite"},
                       {"symbol": "X", "name": "", "why": "", "react": "mixed"}]}], SIGNAL_SETS)

    def run_item(self, title):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        it = {"title": title, "summary": "", "link": "https://x.com", "published": now}
        (g,) = radar.build([({"name": "A"}, [it], None)], self.oil, since=now - timedelta(hours=1))
        return g["items"][0]

    def test_positive_news_splits_by_reaction(self):
        i = self.run_item("Crude rises after OPEC output cut")
        self.assertEqual(i["signal"], "positive")
        self.assertEqual((i["good"], i["bad"], i["mixed_for"]), (["ONGC"], ["BPCL"], ["X"]))

    def test_negative_news_flips(self):
        i = self.run_item("Crude falls on weak demand")
        self.assertEqual((i["signal"], i["good"], i["bad"]), ("negative", ["BPCL"], ["ONGC"]))

    def test_conflicting_and_unclear(self):
        self.assertEqual(self.run_item("Crude rises then falls")["signal"], "mixed")
        i = self.run_item("Crude market update")
        self.assertEqual((i["signal"], i["good"], i["bad"]), ("unclear", [], []))

    def test_theme_lean(self):
        self.assertEqual(radar.lean_of(3, 1), "positive")
        self.assertEqual(radar.lean_of(2, 2), "mixed")
        self.assertEqual(radar.lean_of(0, 0), "unclear")


class StoreTests(unittest.TestCase):
    def test_nothing_lost_between_polls(self):
        now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
        a = {"title": "Fed cuts", "summary": "", "link": "https://x.com/1", "published": now - timedelta(minutes=30)}
        b = {**a, "title": "Fed again", "link": "https://x.com/2"}
        store = {}
        self.assertEqual(radar.remember(store, [({"name": "A"}, [a], None)], now, backfill=True), ["fed cuts"])
        self.assertEqual(store["fed cuts"]["first_seen"], a["published"])  # backfill dates by publish time
        later = now + timedelta(minutes=5)
        # poll 2: "a" has dropped off the feed and "b" appeared; both must be kept, "a" not re-added
        self.assertEqual(radar.remember(store, [({"name": "A"}, [b, a], None)], later), ["fed again"])
        self.assertEqual(set(store), {"fed cuts", "fed again"})
        self.assertEqual(store["fed again"]["first_seen"], later)

    def test_old_stories_are_forgotten_and_store_round_trips(self):
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        old = {"title": "Old", "summary": "", "link": "https://x.com/1", "published": now - timedelta(days=4)}
        new = {**old, "title": "New", "published": now}
        store = {"old": {**old, "source": "A", "official": False, "first_seen": old["published"]}}
        radar.remember(store, [({"name": "A"}, [old, new], None)], now)
        self.assertEqual(set(store), {"new"})
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seen.json"
            radar.save_store(store, path)
            self.assertEqual(radar.load_store(path), store)
        (feed, items, err), = radar.store_results(store)
        self.assertEqual((feed["name"], len(items), err), ("A", 1, None))


class KeyTests(unittest.TestCase):
    def test_same_story_two_outlets(self):
        self.assertEqual(radar.story_key("Rupee Opens Higher On Trade Deal - Ommcom News"),
                         radar.story_key("Rupee opens higher on trade deal - Investment Guru India"))
        self.assertNotEqual(radar.story_key("Oil rises"), radar.story_key("Oil falls"))


class FeedRepairTests(unittest.TestCase):
    def test_bare_ampersand_is_repaired(self):
        (i,) = radar.parse(b"<rss><channel><item><title>M&M sales jump</title><link>https://x.com</link>"
                           b"<pubDate>Wed, 03 Dec 2026 14:00:00 GMT</pubDate></item></channel></rss>")
        self.assertEqual(i["title"], "M&M sales jump")


class CallTests(unittest.TestCase):
    def setUp(self):
        themes = radar.compile_themes(radar.load("themes.json"), radar.load("signals.json"))
        self.rules = radar.compile_calls(radar.load("calls.json"), themes)
        self.now = datetime(2026, 12, 4, tzinfo=timezone.utc)

    def calls(self, *titles, feed="Some outlet"):
        items = [{"title": t, "summary": "", "link": f"https://x.com/{n}", "published": self.now} for n, t in enumerate(titles)]
        return radar.find_calls([({"name": feed}, items, None)], self.rules, self.now - timedelta(hours=1))

    def test_broker_call_names_stock_and_lean(self):
        [c] = self.calls("Jefferies upgrades HAL to buy, raises target price")
        self.assertEqual((c["kind"], c["lean"], c["stocks"]), ("broker", "positive", ["HAL"]))
        [c] = self.calls("Motilal Oswal downgrades Infosys shares to sell")
        self.assertEqual((c["lean"], c["stocks"]), ("negative", ["INFY"]))

    def test_lookalike_companies_are_not_tagged(self):
        [c] = self.calls("L&T Finance stock: ICICI Securities sees 39% upside")
        self.assertEqual(c["stocks"], [])

    def test_non_calls_and_foreign_outlooks_are_skipped(self):
        self.assertEqual(self.calls("JPMorgan races to upgrade encryption by July 2027",
                                    "IMF sees Pakistan's economy growing 3.5% in FY27"), [])

    def test_economist_outlook(self):
        [c] = self.calls("Economists say India's growth engine is set to lose steam in 2027")
        self.assertEqual((c["kind"], c["lean"]), ("economist", "negative"))


class RatingTests(unittest.TestCase):
    def test_refresh_fetches_stale_only_and_survives_failures(self):
        import ratings
        now = datetime(2026, 12, 4, tzinfo=timezone.utc)
        cache = {"OLD": {"at": (now - timedelta(hours=1)).isoformat(), "data": {"rating": "buy"}}}

        def fetch(sym):
            if sym == "BAD":
                raise OSError("404")
            return {"rating": "hold"}
        n = ratings.refresh(["OLD", "BAD", "NEW"], cache, now=now, fetch=fetch)
        self.assertEqual(n, 1)  # OLD is fresh, BAD failed, NEW fetched
        self.assertEqual(cache["OLD"]["data"], {"rating": "buy"})
        self.assertEqual(cache["NEW"]["data"], {"rating": "hold"})
        self.assertEqual(ratings.refresh(["BAD"], cache, now=now + timedelta(minutes=10), fetch=fetch), 0)
        self.assertEqual(ratings.label(1.2), "strong buy")
        self.assertEqual(ratings.label(3.0), "hold")

    def test_quotes_keep_last_good_on_failure(self):
        import ratings, tempfile
        path = Path(tempfile.mkdtemp()) / "q.json"
        good = ratings.refresh_quotes(["HAL"], path, fetch=lambda s: {"HAL": {"price": 10, "change": 1, "pct": 11.1, "date": "2026-12-18"}})
        self.assertEqual(good["HAL"]["price"], 10)

        def broken(s):
            raise OSError("down")
        self.assertEqual(ratings.refresh_quotes(["HAL"], path, fetch=broken)["HAL"]["price"], 10)


if __name__ == "__main__":
    unittest.main()
