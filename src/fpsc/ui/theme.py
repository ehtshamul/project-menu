"""Application theme and CSS: a calm, reader-friendly paper-and-teal palette."""

from __future__ import annotations

import gradio as gr

THEME = gr.themes.Soft(
    primary_hue=gr.themes.colors.teal,
    secondary_hue=gr.themes.colors.amber,
    neutral_hue=gr.themes.colors.slate,
    font=["Segoe UI", "system-ui", "sans-serif"],
    font_mono=["Consolas", "monospace"],
).set(
    body_background_fill="#F6F3EC",
    body_background_fill_dark="#14181C",
    body_text_color="#1F2933",
    body_text_color_dark="#E6E2D8",
    block_background_fill="#FFFDF9",
    block_background_fill_dark="#1B2026",
    block_border_color="#E6E0D4",
    block_border_color_dark="#2A3037",
    block_radius="12px",
    button_primary_background_fill="#2F6F6B",
    button_primary_background_fill_dark="#3C8C87",
    button_primary_background_fill_hover="#275C59",
    button_primary_background_fill_hover_dark="#4EA19B",
    button_primary_text_color="#FFFFFF",
    button_primary_text_color_dark="#0E1418",
    button_secondary_background_fill="#EFEAE0",
    button_secondary_background_fill_dark="#252B32",
    button_secondary_text_color="#1F2933",
    button_secondary_text_color_dark="#E6E2D8",
    input_background_fill="#FFFDF9",
    input_background_fill_dark="#1F242B",
    input_border_color="#D9D2C4",
    input_border_color_dark="#333A42",
    link_text_color="#2F6F6B",
    link_text_color_dark="#7FC4BE",
)

CUSTOM_CSS = """
.gradio-container { max-width: 1180px !important; margin: 0 auto !important; }
.prose h1 { letter-spacing: -0.02em; }
.prose h2, .prose h3 { letter-spacing: -0.01em; }
"""
