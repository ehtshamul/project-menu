"""Launch the FPSC Library Assistant (Streamlit entry point)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import streamlit as st  # noqa: E402

# Map Streamlit secrets onto the environment variables the backend already reads.
for _key in ("GROQ_API_KEY", "GROQ_MODEL", "SEARCH_PROVIDER", "SEARCH_API_KEY", "IMAGES_DIR", "TESSERACT_CMD"):
    if os.environ.get(_key):
        continue
    try:
        _value = st.secrets.get(_key)
    except Exception:  # noqa: BLE001 - no secrets configured
        _value = None
    if _value:
        os.environ[_key] = str(_value)

# On Streamlit Cloud the scans ship with the repository; point at them when unset.
if not os.environ.get("IMAGES_DIR"):
    _images = ROOT / "Images-by-Topic"
    if _images.is_dir():
        os.environ["IMAGES_DIR"] = str(_images)

from fpsc.stui.app import main  # noqa: E402

main()
