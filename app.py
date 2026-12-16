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
def poller():
    """Started once per server process, shared by every visitor."""
    status = {"last_error": None}

    def loop():
        args = SimpleNamespace(hours=18, watch=POLL_MINUTES, reload=False)  # Streamlit refreshes the page itself
        while True:
            try:
                importlib.reload(radar)  # pick up code pushed to GitHub without a reboot
                radar.run_once(args, quiet=True)
                status["last_error"] = None
            except Exception as e:  # keep polling after a bad run (no internet, broken config)
                status["last_error"] = f"{type(e).__name__}: {e}"
            time.sleep(POLL_MINUTES * 60)

    threading.Thread(target=loop, daemon=True, name="radar-poller").start()
    return status


status = poller()


@st.fragment(run_every=60)
def dashboard():
    if status["last_error"]:
        st.warning(f"Last check failed: {status['last_error']}. Retrying in {POLL_MINUTES} minutes.")
    if not LATEST.exists():
        st.info("Running the first check of all sources. This takes about a minute.")
        return
    # sizes itself to the dashboard. Safe for feed text: the report escapes it and never inserts it as HTML.
    st.iframe(LATEST, height="content")


dashboard()
