"""Launch the FPSC Library Assistant locally with the original Gradio UI."""

from __future__ import annotations

import gradio as gr

from fpsc import config, db
from fpsc.ui.app import build_app
from fpsc.ui.theme import CUSTOM_CSS, THEME


def main() -> None:
    conn = db.connect()
    db.init_db(conn)
    db.sync_topics(conn)
    topic_map = config.topic_map()
    if topic_map:
        db.import_topic_map(conn, topic_map)
    conn.close()

    demo = build_app()
    app_settings = config.settings()["app"]
    demo.launch(
        server_name=app_settings.get("host", "127.0.0.1"),
        server_port=int(app_settings.get("port", 7860)),
        share=False,
        inbrowser=True,
        theme=THEME,
        css=CUSTOM_CSS,
    )


if __name__ == "__main__":
    main()
