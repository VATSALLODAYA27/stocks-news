# News radar

Reads global news while India sleeps and maps each story to the Indian stocks it could move. You get a morning list before the market opens at 9:15 IST.

Built after the Dec 2026 encryption warning: the NSA and Big Tech news came out on US daytime, Indian stocks such as eMudhra and Quick Heal only moved the next morning, and none of it was on NSE or BSE.

**This finds news, not trades.** Many people see the same headlines, stocks often open already up, and themes reverse. Use the report as a starting point for your own research.

## Run it (Streamlit app, works on your phone too)

```powershell
cd C:\Users\Vatsu\Desktop\project\news-radar
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

- **On this PC:** open http://localhost:8501.
- **On your phone:** connect to the same Wi‑Fi and open the "Network URL" Streamlit prints, like `http://192.168.1.34:8501`.

The app checks every source every 5 minutes in the background, even when no one has the page open, and the page picks up each new report within a minute. It shows the same dashboard as `reports/latest.html`.

To use it away from home, deploy the folder to Streamlit Community Cloud. It's free and needs a GitHub account. Its memory resets whenever the cloud app restarts or sleeps after a long idle time.

### Live app and keeping it awake

The live app is at https://stocks-news.streamlit.app and redeploys whenever `main` changes.

Streamlit puts free apps to sleep after about 12 hours without a browser visit. `.github/workflows/keep-awake.yml` runs `tools/wake.py` every 4 hours on GitHub Actions. That script opens the app in a real browser, and if it's asleep, clicks "get this app back up". To check it or run it by hand, use the repo's **Actions** tab, then **Keep app awake**, then **Run workflow**.

GitHub pauses scheduled workflows in repos with no commits for 60 days and emails you first. Re-enable the workflow from the Actions tab, or push any small change.

## Run it without Streamlit

Needs Python 3.10+ and nothing else (standard library only).

```powershell
cd C:\Users\Vatsu\Desktop\project\news-radar
python radar.py --open
```

| Command | What it does |
|---|---|
| `python radar.py --watch 5 --open` | **Live mode:** keeps running, checks every feed every 5 minutes, page refreshes itself |
| `python radar.py` | News from the last 18 hours, saved to `reports\YYYY-MM-DD.html` and `reports\latest.html` |
| `python radar.py --open` | Same, then opens the report in your browser |
| `python radar.py --hours 66` | Wider window, e.g. Monday morning to include the weekend |
| `python radar.py --check` | Tests every feed and shows which ones work |
| `python -m unittest discover tests` | Runs the tests |

### Live mode and why no story is lost

`--watch 5` polls every feed every 5 minutes. Every story it sees is saved in `data/seen.json` and kept for 3 days, so a story stays in the report even after it scrolls off a busy feed (Google News keeps only about 100 per search). Stories first seen in the last hour get a **NEW** badge, and the tab title shows how many there are. The open page reloads itself after each poll and keeps your search, filters and scroll position. Edits to the config files apply at the next poll, with no restart.

Limits: a story is only caught if one of the sources carries it and it matches a theme keyword. If the PC is off or asleep, stories that scroll off a feed during that time are lost; on return the radar catches up with whatever the feeds still show.

Best time to run: around 8:30 AM IST.

## Project layout

```
news-radar/
  radar.py            fetch feeds -> remember -> match themes -> score positive/negative -> write report
  config/
    feeds.json        fixed sources (government, Indian and global business news, company blogs)
    themes.json       YOUR theme map: keywords -> Indian stocks, with signal words and a reason for each
    signals.json      shared word lists for price-driven and growth-driven themes
  templates/
    report.html       the dashboard design (edit freely; Python only fills in the data)
  data/seen.json      memory of every story seen in the last 3 days (safe to delete)
  reports/            generated reports (safe to delete)
  tests/              tests for parsing, matching and link safety
```

## How it works

1. **Fetch.** Reads every feed in `feeds.json`, plus one Google News search per theme (`news_query` in `themes.json`). Google News covers outlets without their own feed, like Reuters and CNBC.
2. **Filter.** Keeps only dated items from the time window and drops duplicate headlines.
3. **Match.** Checks each headline and summary against each theme's keywords.
4. **Rank.** Most keywords matched first, then official sources, then newest.
5. **Report.** Writes an HTML page grouped by theme. Each theme shows its stocks and the matching headlines, and stock chips link to the NSE quote page.

## What the dashboard shows

1. **Most affected stocks (last 6 hours):** stocks ranked by how fresh their news is: each story counts half as much every 2 hours, so new news moves a stock up and old news fades, and no theme gets more than 2 cards. Each card shows the current market price (CMP) and today's change (Yahoo Finance, about 15 minutes delayed, refreshed every check; the last close when the market is shut), why the stock reacts, Yahoo Finance's analyst consensus (rating, number of analysts, average target price and the buy/hold/sell split, refreshed every 12 hours), the latest broker call naming it, and the 3 stories behind the verdict. Stocks hit by exactly the same stories share one card.
2. **Latest news:** the 15 newest matching stories, each with a one or two sentence summary when the source provides one.
3. **Themes:** an overview card for each theme. Click one to jump to its full story list, which has search and filters.

About summaries: they come from the source's own feed text, cut to its first sentence or two. Google News sends only the headline, so most of its stories have no summary.

**Analyst & economist calls (last 24 hours):** brokerage upgrades, downgrades and target prices, and economist or ratings-agency outlooks (IMF, Moody's, Crisil...) found in the news, using the word lists in `config/calls.json`. Analyst ratings come from Yahoo Finance through `ratings.py` (cached in `data/ratings.json`); small caps without coverage show none. Both are leads to read further, not advice.

## Positive or negative, and for which stock

Each story gets a lean from **signal words** in its headline and summary:

- A theme's `signals` lists words that mean good news (`positive`) or bad news (`negative`) for it, such as "warning letter" for pharma or "rate cut" for interest rates.
- `"use": "price"` or `"use": "growth"` also pulls in the shared word lists from `signals.json` ("rises", "falls", "record", "slowdown"...).
- Both kinds of words present: **mixed**. Neither: **unclear**.

Then each stock's `react` setting turns that into good or bad **for that stock**:

| `react` | Meaning | Example |
|---|---|---|
| `same` (default) | moves with the theme | crude up = good for ONGC |
| `opposite` | moves against it | crude up = bad for BPCL (its main cost) |
| `mixed` | could go either way | rate cut: banks lend more but earn less per loan |

The theme's overall lean is whichever side has more stories. **This is a keyword guess, not a judgment.** It misreads sarcasm, questions ("will oil fall?") and stories about other countries. Always read the story.

## Editing the theme map (the part that makes you better)

`config/themes.json` is meant to grow as you learn. Each theme has:

```json
{
  "theme": "Cybersecurity & encryption",
  "keywords": ["encryption", "post-quantum", "NSA"],
  "news_query": "cybersecurity OR \"post-quantum\" OR encryption warning",
  "stocks": [{"symbol": "EMUDHRA", "name": "eMudhra", "why": "digital certificates; direct link"}]
}
```

**Keyword rule:** a keyword with a capital letter matches exactly (`Fed`, `NSA`, `IT`), so "fed up" doesn't match `Fed`. An all-lowercase keyword ignores case (`gold` matches "Gold"). Keywords match whole words only, so `gold` doesn't match "Goldman".

When a stock moves on news the radar missed, ask why. Was a keyword missing, or a stock missing from the theme? Add it. Always write the `why`.

**Check symbols** on nseindia.com before relying on them; companies sometimes rename or demerge.

## Sources and their limits

- **Working:** White House, Federal Reserve, US EIA, RBI, Google, Google Security, Microsoft Security, OpenAI, Cloudflare, Nvidia, Techmeme, Hacker News, plus 11 Google News searches.
- **Dropped:**
  - CISA blocks automated readers.
  - The NSA feed was empty.
  - The FDA feed address returned 404.
  - PIB's feed is Hindi-only with no dates.

  News from all of these still arrives through the Google News searches.
- **Not covered:** X (Twitter) has no free API, so follow those accounts yourself.

## Auto-start at login

`start-radar.cmd` starts the Streamlit app (which includes the 5-minute poller) in a minimized window. A copy of it is in your Windows Startup folder, so it runs every time you log in:

`C:\Users\Vatsu\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\News Radar.cmd`

- **To stop auto-start:** delete that copy.
- **To stop it for now:** close the minimized "News Radar" window.
- **Don't run `radar.py --watch` at the same time.** Both would poll the same feeds and write the same memory file.

A Task Scheduler login task would need admin rights, so the Startup folder is used instead.
