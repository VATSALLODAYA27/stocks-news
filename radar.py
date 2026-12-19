"""Overnight news radar: read news from everywhere, match it to themes, show which Indian stocks
each story touches and whether it leans positive or negative for them.

The lean is a keyword-based guess to speed up your research, not a buy or sell signal.

Usage:
  python radar.py              # news from the last 18 hours -> reports/YYYY-MM-DD.html
  python radar.py --hours 66   # wider window, e.g. Monday morning to cover the weekend
  python radar.py --open       # also open the report in your browser
  python radar.py --check      # test every feed and show which ones work
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import ratings

ROOT = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))  # India has no daylight saving, so a fixed offset is exact
HEADERS = {"User-Agent": "Mozilla/5.0 (personal news-radar)"}
FLIP = {"positive": "negative", "negative": "positive"}


# ---------- config ----------
def load(name):
    return json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))


def all_feeds(feeds, themes):
    """Fixed feeds plus one Google News search per theme (covers outlets without their own feed)."""
    out = list(feeds)
    for t in themes:
        if t.get("news_query"):
            q = urllib.parse.quote(t["news_query"] + " when:1d")
            out.append({"name": f"Google News: {t['theme']}", "official": False,
                        "url": f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"})
    return out


# ---------- fetching and parsing ----------
def fetch(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
        return r.read()


def _text(el):
    return (el.text or "").strip() if el is not None else ""


def _clean(s):
    """Feed text often contains HTML; reduce it to plain text."""
    # unescaped twice: some feeds (Mint) escape twice, which would show "&amp;nbsp;" as "&nbsp;"
    return re.sub(r"\s+", " ", html.unescape(html.unescape(re.sub(r"<[^>]+>", " ", s)))).strip()


def _date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)  # RSS dates: "Wed, 03 Dec 2026 14:00:00 GMT"
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # Atom dates: "2026-12-03T14:00:00Z"
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _xml(xml_bytes):
    try:
        return ET.fromstring(xml_bytes)
    except ET.ParseError:
        # common publisher bug: a bare "&" in a headline. Escape bare ampersands and try once more.
        return ET.fromstring(re.sub(rb"&(?!#?\w+;)", b"&amp;", xml_bytes))


def parse(xml_bytes):
    """Return [{title, link, summary, published}] from an RSS 2.0 or Atom feed."""
    root = _xml(xml_bytes)
    for el in root.iter():  # drop XML namespaces so RSS and Atom tags read the same way
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    items = []
    for it in root.iter("item"):
        items.append({"title": _clean(_text(it.find("title"))), "link": _text(it.find("link")),
                      "summary": _clean(_text(it.find("description")))[:400],
                      "published": _date(_text(it.find("pubDate")) or _text(it.find("date")))})
    for e in root.iter("entry"):
        link = next((l.get("href", "") for l in e.findall("link") if l.get("rel") in (None, "alternate")), "")
        items.append({"title": _clean(_text(e.find("title"))), "link": link,
                      "summary": _clean(_text(e.find("summary")) or _text(e.find("content")))[:400],
                      "published": _date(_text(e.find("published")) or _text(e.find("updated")))})
    return items


def read_feed(feed):
    for attempt in (1, 2):
        try:
            return feed, parse(fetch(feed["url"])), None
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:  # rate-limited: wait once politely, then give up
                time.sleep(10)
                continue
            err = e
        except Exception as e:  # one broken feed must not stop the rest
            err = e
        return feed, [], f"{type(err).__name__}: {err}"[:120]


def read_all(feeds):
    with ThreadPoolExecutor(max_workers=4) as pool:  # few at a time, so Google News doesn't rate-limit us
        return list(pool.map(read_feed, feeds))


# ---------- matching ----------
def _patterns(words):
    """Words with a capital letter match exactly (Fed, IT, NSA); lowercase ones ignore case (gold, tariff).
    Whole words only, so 'gold' doesn't match 'Goldman'."""
    exact = [w for w in words if w != w.lower()]
    loose = [w for w in words if w == w.lower()]
    # longest first, so "rate cut" wins over "cut" when both are listed
    return [re.compile(r"(?<!\w)(" + "|".join(map(re.escape, sorted(ws, key=len, reverse=True))) + r")(?!\w)", flags)
            for ws, flags in ((exact, 0), (loose, re.I)) if ws]


def _find(patterns, text):
    return {h.lower() for p in patterns for h in p.findall(text)}


def compile_themes(themes, signal_sets=None):
    """Attach compiled keyword and signal patterns. A theme's "signals" may name a shared set
    in signals.json with "use", and add its own extra words."""
    signal_sets = signal_sets or {}
    for t in themes:
        t["_patterns"] = _patterns(t["keywords"])
        s = t.get("signals") or {}
        base = signal_sets.get(s.get("use"), {})
        t["_pos"] = _patterns(base.get("positive", []) + s.get("positive", []))
        t["_neg"] = _patterns(base.get("negative", []) + s.get("negative", []))
    return themes


def match(item, themes):
    """Return [(theme, sorted hit words)] for every theme the item mentions."""
    text = f"{item['title']} {item['summary']}"
    out = []
    for t in themes:
        hits = _find(t["_patterns"], text)
        if hits:
            out.append((t, sorted(hits)))
    return out


def signal(item, theme):
    """Which way does this story point for the theme? Returns (label, words that decided it)."""
    text = f"{item['title']} {item['summary']}"
    pos, neg = _find(theme["_pos"], text), _find(theme["_neg"], text)
    label = "mixed" if pos and neg else "positive" if pos else "negative" if neg else "unclear"
    return label, sorted(pos | neg)


def effect(lean, react):
    """Apply a stock's reaction ("same", "opposite", "mixed") to a theme's lean."""
    if lean == "unclear":
        return "unclear"
    if react == "mixed":
        return "mixed"
    return FLIP.get(lean, lean) if react == "opposite" else lean


def lean_of(pos, neg):
    if not pos and not neg:
        return "unclear"
    return "positive" if pos > neg else "negative" if neg > pos else "mixed"


def story_key(title):
    """Same story from two outlets -> same key: Google News appends " - Outlet", and case varies."""
    t = re.sub(r"\s+[-|]\s+[^-|]{2,60}$", "", title.lower())
    return re.sub(r"\W+", " ", t).strip()


def safe_link(url):
    """Feed links are untrusted: only allow http(s) so a feed can't inject javascript: links."""
    return url if urllib.parse.urlparse(url).scheme in ("http", "https") else ""


# ---------- memory: every story seen in the last few days ----------
STORE = ROOT / "data" / "seen.json"
KEEP = timedelta(days=3)
NEW_FOR = timedelta(hours=1)  # a story keeps its NEW badge this long after it is first seen


def load_store(path=STORE):
    if not path.exists():
        return {}
    store = json.loads(path.read_text(encoding="utf-8"))
    for it in store.values():
        it["published"] = datetime.fromisoformat(it["published"])
        it["first_seen"] = datetime.fromisoformat(it["first_seen"])
    return store


def save_store(store, path=STORE):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: {**v, "published": v["published"].isoformat(), "first_seen": v["first_seen"].isoformat()}
                               for k, v in store.items()}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # swap in one step, so a crash mid-write can't corrupt the store


def remember(store, results, now, backfill=False):
    """Add every new story to the store, so stories that later drop off a busy feed are kept.
    backfill (first run): date stories by when they were published, so old ones aren't flagged NEW.
    Returns the keys that were new this time."""
    new = []
    for feed, items, _ in results:
        for it in items:
            key = story_key(it["title"])
            if (not key or key in store or not it["published"] or it["published"] < now - KEEP
                    or not safe_link(it["link"])):
                continue
            store[key] = {**it, "source": feed["name"], "official": feed.get("official", False),
                          "first_seen": min(it["published"], now) if backfill else now}
            new.append(key)
    for k in [k for k, v in store.items() if v["published"] < now - KEEP]:
        del store[k]
    return new


def store_results(store):
    """Turn the store back into the (feed, items, error) shape that build() reads."""
    by_source = {}
    for it in store.values():
        by_source.setdefault((it["source"], it["official"]), []).append(it)
    return [({"name": s, "official": o}, items, None) for (s, o), items in by_source.items()]


def build(results, themes, since):
    """Group fresh, de-duplicated items under the themes they match, with signals and stock effects."""
    groups = {t["theme"]: {"theme": t, "items": []} for t in themes}
    seen = set()
    # newest first, so a live blog (same link, headline keeps changing) shows once, with its latest headline
    stories = sorted(((feed, it) for feed, items, _ in results for it in items if it["published"]),
                     key=lambda p: p[1]["published"], reverse=True)
    for feed, it in stories:
        link = safe_link(it["link"])
        key = story_key(it["title"])
        # undated items were skipped above: without a date we can't tell overnight news from old news
        if not link or it["published"] < since or key in seen or link in seen:
            continue
        seen.update((key, link))
        for t, hits in match(it, themes):
            label, words = signal(it, t)
            by_effect = {"positive": [], "negative": [], "mixed": []}
            for s in t["stocks"]:
                e = effect(label, s.get("react", "same"))
                if e in by_effect:
                    by_effect[e].append(s["symbol"])
            groups[t["theme"]]["items"].append({
                **it, "link": link, "hits": hits, "source": feed["name"], "official": feed.get("official", False),
                "signal": label, "signal_words": words,
                "good": by_effect["positive"], "bad": by_effect["negative"], "mixed_for": by_effect["mixed"]})
    out = []
    for g in groups.values():
        if not g["items"]:
            continue
        g["items"].sort(key=lambda i: (-len(i["hits"]), not i["official"], -i["published"].timestamp()))
        g["pos"] = sum(i["signal"] == "positive" for i in g["items"])
        g["neg"] = sum(i["signal"] == "negative" for i in g["items"])
        g["lean"] = lean_of(g["pos"], g["neg"])
        out.append(g)
    return out


# ---------- output ----------
CALL_WINDOW = timedelta(hours=24)


def compile_calls(cfg, themes):
    """Turn config/calls.json into regexes, plus one pattern per stock to spot which stocks a call names."""
    skip = set(cfg.get("skip_names", []))
    out = {k: {f: _patterns(cfg[k][f]) for f in cfg[k]} for k in ("broker", "economist")}
    phrases = cfg.get("confusions", {}).get("phrases", [])
    out["confusions"] = re.compile("|".join(map(re.escape, sorted(phrases, key=len, reverse=True)))) if phrases else None
    stocks = {}
    for t in themes:
        for s in t["stocks"]:
            words = [w for w in [s["symbol"], s["name"], *s.get("aka", [])] if w not in skip and len(w) >= 3]
            stocks.setdefault(s["symbol"], set()).update(words)
    out["stocks"] = {sym: _patterns(sorted(ws)) for sym, ws in stocks.items()}
    return out


def find_calls(results, rules, since, limit=30):
    """Broker/analyst calls on stocks and economist or ratings-agency outlooks, newest first.
    A broker call needs a call word (upgrade, target price, rating...) and a who word (brokerage, analysts,
    a brokerage's name), or must come from the broker-calls feed. Same for economist outlooks."""
    stories = sorted(((f, it) for f, items, _ in results for it in items if it["published"] and it["published"] >= since),
                     key=lambda p: p[1]["published"], reverse=True)
    out, seen = [], set()
    for feed, it in stories:
        link, key = safe_link(it["link"]), story_key(it["title"])
        if not link or key in seen or link in seen:
            continue
        title = it["title"]
        b, e = rules["broker"], rules["economist"]
        if (_find(b["call"], title) and _find(b["context"], title)
                and (_find(b["who"], title) or feed["name"] == "Google News: Broker calls")):
            kind, r = "broker", b
        elif (_find(e["topic"], title) and _find(e["where"], title.replace("US$", "$"))
              and (_find(e["who"], title) or feed["name"] == "Google News: Economist outlook")):
            kind, r = "economist", e
        else:
            continue
        seen.update((key, link))
        named = rules["confusions"].sub(" ", title) if rules["confusions"] else title
        pos, neg = _find(r["positive"], title), _find(r["negative"], title)
        lean = "mixed" if pos and neg else "positive" if pos else "negative" if neg else "unclear"
        out.append({"title": title, "summary": _clean(it.get("summary", "")), "link": link, "source": feed["name"],
                    "published": it["published"], "kind": kind, "lean": lean, "words": sorted(pos | neg),
                    "stocks": [sym for sym, pats in rules["stocks"].items() if _find(pats, named)]})
        if len(out) >= limit:
            break
    return out


def report_data(groups, themes, since, now, errors, feed_count, new_since=None, refresh=0, reload=True,
                calls=(), ratings=None, quotes=None):
    """Everything the dashboard needs, as plain JSON-able data.
    new_since: stories first seen at or after this time get a NEW badge. refresh: poll interval in minutes.
    reload: the page reloads itself every refresh minutes (off under Streamlit, which refreshes it instead)."""
    iso = lambda d: d.astimezone(IST).isoformat(timespec="minutes")
    is_new = lambda i: bool(new_since and i.get("first_seen") and i["first_seen"] >= new_since)
    return {
        "generated": iso(now), "since": iso(since), "feed_count": feed_count, "errors": errors,
        "refresh": refresh, "reload": reload,
        "known": {s["symbol"]: s["name"] for t in themes for s in t["stocks"]},
        "themes": [{
            "name": g["theme"]["theme"], "lean": g["lean"], "pos": g["pos"], "neg": g["neg"],
            "stocks": [{"symbol": s["symbol"], "name": s["name"], "aka": s.get("aka", []), "why": s["why"], "react": s.get("react", "same"),
                        "effect": effect(g["lean"], s.get("react", "same"))} for s in g["theme"]["stocks"]],
            "items": [{k: i[k] for k in ("title", "summary", "link", "source", "official", "hits", "signal", "signal_words",
                                         "good", "bad", "mixed_for")}
                      | {"published": iso(i["published"]), "new": is_new(i), "summary": _clean(i["summary"])}
                      for i in g["items"][:40]],
            "total": len(g["items"]),
        } for g in groups],
        "calls": [c | {"published": iso(c["published"])} for c in calls],
        "ratings": ratings or {},
        "quotes": quotes or {},
    }


def report_html(data):
    template = (ROOT / "templates" / "report.html").read_text(encoding="utf-8")
    # "</" is escaped so feed text can never close the <script> tag that carries the data
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return template.replace("/*__DATA__*/null", payload)


def run_once(args, quiet=False):
    """One poll: fetch everything, remember new stories, rewrite the report. Returns the report path."""
    # config is re-read every poll, so edits to themes, feeds and signals apply without restarting
    themes = compile_themes(load("themes.json"), load("signals.json"))
    feeds = all_feeds(load("feeds.json"), themes)
    results = read_all(feeds)
    now = datetime.now(IST)

    store = load_store()
    new_keys = remember(store, results, now, backfill=not store)
    save_store(store)

    since = now - timedelta(hours=args.hours)
    errors = [f"{f['name']} ({err})" for f, _, err in results if err]
    groups = build(store_results(store), themes, since)

    calls = find_calls(store_results(store), compile_calls(load("calls.json"), themes), now - CALL_WINDOW)
    rating_cache = ratings.load()
    try:  # stocks in the news first, so the ones on screen get their ratings soonest
        newest = sorted((i for g in groups for i in g["items"]), key=lambda i: i["published"], reverse=True)
        in_news = [sym for i in newest for sym in i["good"] + i["bad"] + i["mixed_for"]]  # top cards = freshest news
        order = list(dict.fromkeys(in_news + [c for x in calls for c in x["stocks"]] + [s["symbol"] for t in themes for s in t["stocks"]]))
        if ratings.refresh(order, rating_cache):
            ratings.save(rating_cache)
    except Exception as e:  # ratings are a bonus; never let them break the news
        errors.append(f"analyst ratings ({type(e).__name__})")
    try:
        quotes = ratings.refresh_quotes(sorted({s["symbol"] for t in themes for s in t["stocks"]}))
    except Exception as e:
        quotes = {}
        errors.append(f"prices ({type(e).__name__})")

    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    data = report_data(groups, themes, since, now, errors, len(feeds),
                       new_since=now - NEW_FOR, refresh=args.watch or 0,
                       reload=getattr(args, "reload", True),
                       calls=calls, ratings=ratings.for_report(rating_cache), quotes=quotes)
    page = report_html(data)
    path = out_dir / f"{now:%Y-%m-%d}.html"
    path.write_text(page, encoding="utf-8")
    (out_dir / "latest.html").write_text(page, encoding="utf-8")

    if quiet:  # watch mode: one line per poll, plus each new matching headline
        fresh = [(t["name"], i) for t in data["themes"] for i in t["items"] if i["new"]]
        new_titles = {store[k]["title"] for k in new_keys}
        print(f"{now:%H:%M} polled {len(feeds)} feeds: {len(new_keys)} new stories, {len(fresh)} theme matches in the last hour"
              + (f", {len(errors)} feeds failed" if errors else ""), flush=True)
        for name, i in [(n, i) for n, i in fresh if i["title"] in new_titles][:15]:
            print(f"   NEW [{i['signal']}] {name}: {i['title'][:100]}", flush=True)
        return path

    for g in groups:
        print(f"\n== {g['theme']['theme']} ({len(g['items'])}) leaning {g['lean']} (+{g['pos']} / -{g['neg']})")
        for i in g["items"][:2]:
            print(f"   - [{i['signal']}] {i['title'][:100]}  [{i['source']}]")
    if errors:
        print(f"\n{len(errors)} feed(s) failed: " + "; ".join(errors))
    print(f"\nReport: {path}")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=18, help="look back this many hours (default 18)")
    ap.add_argument("--open", action="store_true", help="open the report in your browser")
    ap.add_argument("--check", action="store_true", help="test every feed and exit")
    ap.add_argument("--watch", type=float, metavar="MINUTES", help="keep running, polling every MINUTES (e.g. 5)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles crash on Hindi or emoji headlines otherwise

    if args.check:
        themes = compile_themes(load("themes.json"), load("signals.json"))
        results = read_all(all_feeds(load("feeds.json"), themes))
        for feed, items, err in results:
            dated = sum(1 for i in items if i["published"])
            print(f"{'FAIL' if err else 'ok  '}  {feed['name']:<40} {err or f'{len(items)} items, {dated} dated'}")
        return 1 if any(err for _, _, err in results) else 0

    if not args.watch:
        path = run_once(args)
        if args.open:
            webbrowser.open(path.as_uri())
        return 0

    print(f"Watching every {args.watch:g} minutes. Report: {ROOT / 'reports' / 'latest.html'}  (Ctrl+C to stop)", flush=True)
    opened = False
    try:
        while True:
            try:
                path = run_once(args, quiet=True)
                if args.open and not opened:
                    webbrowser.open((ROOT / "reports" / "latest.html").as_uri())
                    opened = True
            except Exception as e:  # a bad poll (no internet, broken config) must not stop the watcher
                print(f"{datetime.now(IST):%H:%M} poll failed: {type(e).__name__}: {e}", flush=True)
            time.sleep(args.watch * 60)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
