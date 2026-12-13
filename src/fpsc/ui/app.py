"""Assemble all Gradio tabs into the application."""

from __future__ import annotations

import gradio as gr

from fpsc.logging_setup import configure_logging
from fpsc.ui.exam_ui import build_exam_tab
from fpsc.ui.library_ui import build_bank_tab, build_settings_tab
from fpsc.ui.results_ui import build_analytics_tab, build_history_tab
from fpsc.ui.study_ui import build_study_tab


def build_app() -> gr.Blocks:
    configure_logging()
    with gr.Blocks(title="FPSC Library Assistant") as demo:
        with gr.Tabs():
            build_exam_tab()
            build_history_tab()
            build_analytics_tab()
            build_bank_tab()
            build_study_tab()
            build_settings_tab()
    return demo
