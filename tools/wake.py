"""Open the live app in a real browser so Streamlit Community Cloud counts it as a visit and keeps it awake.
If the app is already asleep, click Streamlit's wake-up button. Run by .github/workflows/keep-awake.yml."""
import re
import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "https://stocks-news.streamlit.app/"

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=120_000)
    wake = page.get_by_role("button", name=re.compile("get this app back up", re.I))
    try:
        wake.wait_for(timeout=20_000)
        wake.click()
        print("App was asleep: clicked the wake-up button.")
    except PlaywrightTimeout:
        print("App is awake.")
    page.wait_for_timeout(90_000)  # stay connected so the visit registers (and a woken app finishes booting)
    print("Page title:", page.title())
    browser.close()
