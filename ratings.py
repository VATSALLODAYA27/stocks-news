"""Analyst consensus for the radar's stocks, from Yahoo Finance via yfinance (free, no login).

Ratings change slowly, so each stock is fetched at most every 12 hours, a few per poll, and cached in
data/ratings.json. If yfinance is missing or Yahoo refuses, the dashboard simply shows no rating.
Yahoo's numbers are a consensus of brokerage analysts: a research lead, not advice.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "data" / "ratings.json"
MAX_AGE = timedelta(hours=12)
PER_POLL = 15  # all 80-odd stocks refresh within the first hour, without hammering Yahoo


def load(path=CACHE):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(cache, path=CACHE):
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def label(score):
    """Yahoo's 1-5 scale (1 = strong buy, 5 = strong sell) as a word."""
    return "strong buy" if score <= 1.5 else "buy" if score <= 2.5 else "hold" if score <= 3.5 else "sell" if score <= 4.5 else "strong sell"


def fetch_one(symbol):
    """One stock's consensus, or None when Yahoo has no analyst coverage for it."""
    import yfinance as yf
    t = yf.Ticker(f"{symbol}.NS")
    info = t.info or {}
    if not info.get("shortName") and not info.get("longName"):
        raise LookupError("empty answer from Yahoo")  # throttled: retry next poll instead of caching "no coverage"
    out = {"target": info.get("targetMeanPrice"), "low": info.get("targetLowPrice"), "high": info.get("targetHighPrice"),
           "price": info.get("currentPrice") or info.get("regularMarketPrice"),
           "analysts": info.get("numberOfAnalystOpinions"), "score": info.get("recommendationMean")}
    try:  # how the analysts split this month
        r = t.recommendations_summary.iloc[0]
        sb, b, h, se, ss = (int(r[k]) for k in ("strongBuy", "buy", "hold", "sell", "strongSell"))
        n = sb + b + h + se + ss
        if n:
            out |= {"buy": sb + b, "hold": h, "sell": se + ss, "analysts": out["analysts"] or n,
                    "score": out["score"] or (sb + 2 * b + 3 * h + 4 * se + 5 * ss) / n}
    except Exception:
        pass
    if not out["analysts"] or not out["score"]:
        return None
    # Yahoo sometimes leaves recommendationKey as "none" even with 30+ analysts, so the word comes from the score
    out["rating"] = label(out["score"])
    return out


def refresh(symbols, cache, now=None, fetch=fetch_one, limit=PER_POLL):
    """Fetch the stalest few symbols (those shown first in `symbols` win ties). Returns how many were fetched."""
    now = now or datetime.now(timezone.utc)
    stale = [s for s in symbols if s not in cache
             or now - datetime.fromisoformat(cache[s]["at"]) > MAX_AGE]
    done = fails = 0
    for sym in stale[:limit]:
        try:
            cache[sym] = {"at": now.isoformat(), "data": fetch(sym)}
            done += 1
            fails = 0
        except ImportError:
            return done  # yfinance not installed: no ratings at all
        except Exception:
            # keep any older answer, and retry this one in about 30 minutes instead of blocking the others
            old = cache.get(sym, {}).get("data")
            cache[sym] = {"at": (now - MAX_AGE + timedelta(minutes=30)).isoformat(), "data": old}
            fails += 1
            if fails >= 3:  # Yahoo is refusing everything right now: stop until the next poll
                break
    return done


def for_report(cache):
    return {s: v["data"] for s, v in cache.items() if v.get("data")}


# ---------- current market price ----------
QUOTES = ROOT / "data" / "quotes.json"


def fetch_quotes(symbols):
    """Last price and change vs the previous close for every symbol, in two Yahoo requests.
    NSE prices on Yahoo are about 15 minutes delayed; outside market hours this is the last close.
    Yahoo's daily bars sometimes miss the latest day for a stock, so hourly bars fill that gap."""
    import yfinance as yf
    tickers = [f"{s}.NS" for s in symbols]
    daily = yf.download(tickers, period="5d", interval="1d", progress=False, auto_adjust=False, threads=True)["Close"]
    hourly = yf.download(tickers, period="5d", interval="60m", progress=False, auto_adjust=False, threads=True)["Close"]
    out = {}
    for s in symbols:
        d = daily[f"{s}.NS"].dropna() if f"{s}.NS" in daily else None
        h = hourly[f"{s}.NS"].dropna() if f"{s}.NS" in hourly else None
        if d is None or len(d) < 2:
            continue
        if h is not None and len(h) and h.index[-1].date() > d.index[-1].date():
            price, prev, day = float(h.iloc[-1]), float(d.iloc[-1]), h.index[-1]  # daily bar missing: use the hourly price
        else:
            price, prev, day = float(d.iloc[-1]), float(d.iloc[-2]), d.index[-1]
        out[s] = {"price": round(price, 2), "change": round(price - prev, 2),
                  "pct": round((price / prev - 1) * 100, 2), "date": day.strftime("%Y-%m-%d")}
    return out


def refresh_quotes(symbols, path=QUOTES, fetch=fetch_quotes):
    """Fresh quotes each poll; if Yahoo fails, the last good ones are kept (each carries its date)."""
    old = load(path)
    try:
        new = fetch(symbols)
    except ImportError:
        raise  # yfinance missing: let the report say so instead of quietly showing old prices
    except Exception:
        return old
    if new:
        old |= new
        save(old, path)
    return old
