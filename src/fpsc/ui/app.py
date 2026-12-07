"""Assemble all Gradio tabs into the application."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

import gradio as gr

from fpsc import config
from fpsc.ui.exam_ui import build_exam_tab
from fpsc.ui.library_ui import build_bank_tab, build_settings_tab
from fpsc.ui.results_ui import build_analytics_tab, build_history_tab
from fpsc.ui.study_ui import build_study_tab


def _configure_logging() -> None:
    """Write server-side errors to data/app.log so failures are debuggable."""
    log_file = config.project_path("data", "app.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(handler, RotatingFileHandler) for handler in root.handlers):
        return
    handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def build_app() -> gr.Blocks:
    _configure_logging()
    with gr.Blocks(title="FPSC Library Assistant") as demo:
        with gr.Tabs():
            build_exam_tab()
            build_history_tab()
            build_analytics_tab()
            build_bank_tab()
            build_study_tab()
            build_settings_tab()
    return demo
