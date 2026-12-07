"""Printable PDF report for a completed assessment."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from fpsc.exam import evaluator, session
from fpsc.export.exporter import exports_dir

INK_HEX, MUTED_HEX, TEAL_HEX, AMBER_HEX = "#1F2933", "#5A6570", "#2F6F6B", "#B7791F"
INK = colors.HexColor(INK_HEX)
MUTED = colors.HexColor(MUTED_HEX)
TEAL = colors.HexColor(TEAL_HEX)
AMBER = colors.HexColor(AMBER_HEX)
HEADER_BG = colors.HexColor("#EFEAE0")
ROW_BG = colors.HexColor("#FAF8F4")

SYMBOLS = {
    "✅": "[Correct]", "❌": "[Wrong]", "⬜": "[Unanswered]", "⏱": "", "✓": "OK",
    "→": "->", "–": "-", "—": "-", "…": "...", "·": "-", "\u2019": "'",
    "\u201c": '"', "\u201d": '"', "\u2010": "-", "\u2011": "-", "\u00a0": " ",
}


def _clean(text: str | None) -> str:
    text = text or ""
    for symbol, replacement in SYMBOLS.items():
        text = text.replace(symbol, replacement)
    return escape(text)


@lru_cache(maxsize=1)
def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        ("SegoeUI", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
        ("Arial", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
    ]
    for name, regular, bold in candidates:
        if Path(regular).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont(name, regular))
            pdfmetrics.registerFont(TTFont(f"{name}-Bold", bold))
            return name, f"{name}-Bold"
    return "Helvetica", "Helvetica-Bold"


@lru_cache(maxsize=1)
def _styles() -> dict[str, ParagraphStyle]:
    body_font, bold_font = _fonts()
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("title", parent=base["Title"], fontName=bold_font,
                                fontSize=19, leading=24, textColor=TEAL,
                                alignment=0, spaceAfter=2),
        "subtitle": ParagraphStyle("subtitle", fontName=body_font, fontSize=9.5,
                                   leading=13, textColor=MUTED, spaceAfter=10),
        "h2": ParagraphStyle("h2", fontName=bold_font, fontSize=12.5, leading=16,
                             textColor=INK, spaceBefore=10, spaceAfter=4),
        "body": ParagraphStyle("body", fontName=body_font, fontSize=9.3, leading=12.6,
                               textColor=INK),
        "option": ParagraphStyle("option", fontName=body_font, fontSize=9.1, leading=12,
                                 leftIndent=8, textColor=INK),
        "small": ParagraphStyle("small", fontName=body_font, fontSize=8.2, leading=11,
                                textColor=MUTED),
        "note": ParagraphStyle("note", fontName=body_font, fontSize=9.1, leading=12.4,
                               textColor=INK, leftIndent=8, borderPadding=6,
                               backColor=colors.HexColor("#F4F1E9"), spaceBefore=4),
    }


def _styled_table(data: list[list], widths: list[float], header: bool = True) -> Table:
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    commands = [
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E4DFD5")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        commands += [
            ("BACKGROUND", (0, 0), (-1, 0), HEADER_BG),
            ("FONTNAME", (0, 0), (-1, 0), _fonts()[1]),
            ("TEXTCOLOR", (0, 0), (-1, 0), INK),
        ]
        commands.append(("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ROW_BG]))
    table.setStyle(TableStyle(commands))
    return table


def _decorate(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(18 * mm, 11 * mm,
                      "FPSC Library Assistant - practice report, not an official FPSC document")
    canvas.drawRightString(A4[0] - 18 * mm, 11 * mm, f"Page {doc.page}")
    canvas.restoreState()


def export_exam_pdf(conn, exam_id: str, path: Path | None = None) -> Path:
    exam = conn.execute("SELECT * FROM mock_exams WHERE id=?", (exam_id,)).fetchone()
    if not exam:
        raise ValueError(f"Unknown exam: {exam_id}")
    result = evaluator.stored_result(conn, exam_id) or evaluator.evaluate(conn, exam_id)
    items = session.exam_questions(conn, exam_id)
    notes = {
        row["question_id"]: row["feedback"]
        for row in conn.execute(
            "SELECT question_id, feedback FROM ai_feedback WHERE exam_id=?", (exam_id,)
        )
    }
    styles = _styles()
    path = path or exports_dir() / f"assessment-{exam_id}.pdf"

    story = [
        Paragraph("FPSC Library Assistant", styles["title"]),
        Paragraph("Mock examination report - practice questions, not official FPSC past papers.",
                  styles["subtitle"]),
    ]

    stamp = (exam["submitted_at"] or exam["created_at"] or "")[:19].replace("T", " ")
    info = [
        ["Exam", exam["id"], "Date", stamp],
        ["Mode", exam["mode"], "Difficulty", exam["difficulty"] or "-"],
        ["Duration", f"{exam['duration_minutes']} min", "Marks", str(exam["total_marks"])],
    ]
    story += [Spacer(1, 4), _styled_table(info, [18 * mm, 67 * mm, 20 * mm, 65 * mm], header=False)]

    story += [Paragraph("Result", styles["h2"])]
    score = [
        ["Total", "Obtained", "%", "Correct", "Incorrect", "Unanswered", "English", "Professional"],
        [str(result.get("total_marks", "")), str(result.get("obtained_marks", "")),
         str(result.get("percentage", "")), str(result.get("correct", "")),
         str(result.get("incorrect", "")), str(result.get("unanswered", "")),
         str(result.get("english_score", "")), str(result.get("professional_score", ""))],
    ]
    story.append(_styled_table(score, [15 * mm] + [21.4 * mm] * 7))

    breakdown = result.get("topic_breakdown") or {}
    if breakdown:
        story += [Paragraph("Topic breakdown", styles["h2"])]
        rows = [["Topic", "Total", "Correct", "Incorrect", "Unanswered", "Accuracy"]]
        for topic, bucket in sorted(breakdown.items()):
            attempted = bucket.get("correct", 0) + bucket.get("incorrect", 0)
            accuracy = f"{round(100 * bucket.get('correct', 0) / attempted)}%" if attempted else "-"
            rows.append([topic, bucket.get("total", 0), bucket.get("correct", 0),
                         bucket.get("incorrect", 0), bucket.get("unanswered", 0), accuracy])
        story.append(_styled_table(rows, [70 * mm, 18 * mm, 20 * mm, 22 * mm, 24 * mm, 20 * mm]))

    story += [Paragraph("Answer review", styles["h2"])]
    for item in items:
        story.append(Paragraph(
            f"Q{item['number']}. {_clean(item['topic'])} - {item['section']} - {item['difficulty']}",
            styles["h2"],
        ))
        story.append(Paragraph(_clean(item["question"]), styles["body"]))
        for letter, text in item["options"].items():
            story.append(Paragraph(f"<b>{letter})</b> {_clean(text)}", styles["option"]))
        saved, correct = item.get("saved_answer"), item.get("correct_display")
        if saved is None:
            your_answer, color = "Unanswered", MUTED_HEX
        elif saved == correct:
            your_answer, color = f"{saved}) {item['options'][saved]}  [Correct]", TEAL_HEX
        else:
            your_answer, color = f"{saved}) {item['options'][saved]}  [Wrong]", AMBER_HEX
        story.append(Spacer(1, 2))
        story.append(Paragraph(
            f'<font color="{color}"><b>Your answer:</b> {_clean(your_answer)}</font>', styles["body"]
        ))
        correct_text = f"{correct}) {item['options'].get(correct, '')}"
        story.append(Paragraph(
            f"<b>Correct answer:</b> {_clean(correct_text)}", styles["body"]
        ))
        if item.get("explanation"):
            story.append(Paragraph(f"<b>Explanation:</b> {_clean(item['explanation'])}", styles["body"]))
        if item["question_id"] in notes:
            story.append(Paragraph(
                f"<b>Teacher's note:</b> {_clean(notes[item['question_id']])}", styles["note"]
            ))
        story.append(Spacer(1, 5))

    doc = SimpleDocTemplate(
        str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=18 * mm,
        title=f"FPSC Mock Examination {exam_id}", author="FPSC Library Assistant",
    )
    doc.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return path
