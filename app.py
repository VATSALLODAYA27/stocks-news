"""Streamlit version of the news radar: same dashboard, viewable from any device.

Run:  python -m streamlit run app.py
A background thread polls every feed every 5 minutes for as long as the app is running,
whether or not anyone has the page open. The page picks up each new report within a minute.
"""
import importlib
import threading
import time
from types import SimpleNamespace

import streamlit as st

import radar

POLL_MINUTES = 5
LATEST = radar.ROOT / "reports" / "latest.html"

st.set_page_config(page_title="Overnight News Radar", page_icon="📰", layout="wide")
st.markdown("<style>.block-container{padding:0 0.5rem;max-width:100%} header,footer{visibility:hidden}</style>",
            unsafe_allow_html=True)


@st.cache_resource
def start_lock():
    return threading.Lock()


def poller():
    """Exactly one background poller per server process, shared by every visitor and every rerun.
    It survives code pushes, and imports the current radar.py on every check, so pushed changes apply
    within one poll without a reboot."""
    with start_lock():  # two visitors arriving at once must not start two pollers
        running = next((t for t in threading.enumerate() if t.name == "news-poller"), None)
        if running:
            return running.status
        return start_poller()


def start_poller():
    def loop():
        args = SimpleNamespace(hours=18, watch=POLL_MINUTES, reload=False)  # Streamlit refreshes the page itself
        while True:
            thread.status["busy"] = True
            try:
                # Streamlit swaps out changed modules itself; import_module returns the current one
                importlib.import_module("radar").run_once(args, quiet=True)
                thread.status["last_error"] = None
            except Exception as e:  # keep polling after a bad run (no internet, broken config)
                thread.status["last_error"] = f"{type(e).__name__}: {e}"
            thread.status["busy"] = False
            time.sleep(POLL_MINUTES * 60)

    thread = threading.Thread(target=loop, daemon=True, name="news-poller")
    thread.status = {"last_error": None}
    thread.start()
    return thread.status


def catch_up():
    """A visitor is here and the news is older than one poll (the app just woke up, or a check failed):
    run one check now instead of waiting for the poller's next turn. Returns True while it runs."""
    with start_lock():
        if status.get("busy") or any(t.name == "news-catchup" for t in threading.enumerate()):
            return True  # a check is already running; its report lands shortly
        if LATEST.exists() and time.time() - LATEST.stat().st_mtime < (POLL_MINUTES + 1) * 60:
            return False

        def once():
            try:
                importlib.import_module("radar").run_once(
                    SimpleNamespace(hours=18, watch=POLL_MINUTES, reload=False), quiet=True)
            except Exception as e:
                status["last_error"] = f"{type(e).__name__}: {e}"

        threading.Thread(target=once, daemon=True, name="news-catchup").start()
        return True


status = poller()


@st.fragment(run_every=30)
def dashboard():
    if status["last_error"]:
        st.warning(f"Last check failed: {status['last_error']}. Retrying in {POLL_MINUTES} minutes.")
    checking = catch_up()
    if not LATEST.exists():
        st.info("Running the first check of all sources. This takes about a minute.")
        return
    if checking:
        st.info("Fetching the latest news now. The page updates by itself in about a minute.")
    # sizes itself to the dashboard. Safe for feed text: the report escapes it and never inserts it as HTML.
    st.iframe(LATEST, height="content")


dashboard()
