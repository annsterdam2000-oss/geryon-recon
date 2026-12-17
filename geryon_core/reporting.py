"""Export canonical result sets as JSON, CSV, HTML and PDF reports."""

from __future__ import annotations

import csv
import html
import io
import json
import os
from pathlib import Path
from typing import Iterable

from .analytics import summarize_results
from .contracts import ResultEnvelope


def _payload(results: Iterable[ResultEnvelope]) -> tuple[list[ResultEnvelope], dict]:
    items = list(results)
    return items, {
        "report_version": "1",
        "summary": summarize_results(items),
        "results": [item.model_dump(mode="json") for item in items],
    }


def render_json(results: Iterable[ResultEnvelope]) -> str:
    _, payload = _payload(results)
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _csv_safe(value: str) -> str:
    """Prevent spreadsheet applications from evaluating untrusted cell values."""
    if value.lstrip(" \\t\\r\\n").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def render_csv(results: Iterable[ResultEnvelope]) -> str:
    items = list(results)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["result_id", "task_id", "agent_id", "module", "status", "target_type", "target", "created_at", "data_json", "errors_json"])
    for item in items:
        cells = [
            str(item.result_id), item.task_id, item.agent_id, item.module,
            item.status, item.target.type, item.target.value,
            item.created_at.isoformat(),
            json.dumps(item.data, ensure_ascii=False, sort_keys=True),
            json.dumps([error.model_dump(mode="json") for error in item.errors], ensure_ascii=False),
        ]
        writer.writerow([
            _csv_safe(value) if isinstance(value, str) else value
            for value in cells
        ])
    return output.getvalue()


def render_html(results: Iterable[ResultEnvelope]) -> str:
    items, payload = _payload(results)
    summary = payload["summary"]
    rows = []
    for item in items:
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(item.created_at))}</td>"
            f"<td>{html.escape(item.module)}</td>"
            f"<td>{html.escape(item.status)}</td>"
            f"<td>{html.escape(item.target.type)}: {html.escape(item.target.value)}</td>"
            f"<td><pre>{html.escape(json.dumps(item.data, ensure_ascii=False, indent=2))}</pre></td>"
            "</tr>"
        )
    module_rows = "".join(
        f"<li>{html.escape(name)}: {count}</li>"
        for name, count in summary["by_module"].items()
    )
    return (
        "<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Geryon Recon — отчёт</title>"
        "<style>body{font:15px system-ui;margin:2rem;max-width:1200px;color:#20242a}"
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd2d8;padding:.55rem;text-align:left;vertical-align:top}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:34rem} .muted{color:#667}</style>"
        "</head><body><h1>Geryon Recon — отчёт</h1>"
        f"<p class=\"muted\">Версия отчёта: 1 · Результатов: {summary['total']}</p>"
        f"<h2>По модулям</h2><ul>{module_rows}</ul>"
        "<h2>Результаты</h2><table><thead><tr><th>Время</th><th>Модуль</th><th>Статус</th><th>Цель</th><th>Данные</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></body></html>"
    )


def render_pdf(results: Iterable[ResultEnvelope]) -> bytes:
    """Render a compact text-first PDF using ReportLab Platypus."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

    font_candidates = [
        os.getenv("GERYON_REPORT_FONT", ""),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    font_path = next((path for path in font_candidates if path and Path(path).is_file()), None)
    if font_path is None:
        raise RuntimeError(
            "A Unicode TTF font is required for PDF reports. "
            "Set GERYON_REPORT_FONT to a font file such as DejaVuSans.ttf."
        )
    if "GeryonUnicode" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("GeryonUnicode", font_path))

    items, payload = _payload(results)
    buffer = io.BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=14*mm, leftMargin=14*mm, topMargin=14*mm, bottomMargin=14*mm)
    styles = getSampleStyleSheet()
    for style_name in ("Title", "Heading2", "BodyText"):
        styles[style_name].fontName = "GeryonUnicode"
    styles.add(ParagraphStyle(name="SmallCell", parent=styles["BodyText"], fontName="GeryonUnicode", fontSize=7, leading=9, wordWrap="CJK"))
    story = [Paragraph("Geryon Recon — отчёт", styles["Title"]), Spacer(1, 5*mm)]
    story.append(Paragraph(f"Всего результатов: {payload['summary']['total']}", styles["Heading2"]))
    for module, count in payload["summary"]["by_module"].items():
        story.append(Paragraph(f"{module}: {count}", styles["BodyText"]))
    story.append(Spacer(1, 5*mm))
    table_data = [[Paragraph(label, styles["SmallCell"]) for label in ("Время", "Модуль", "Статус", "Цель", "Данные")]]
    for item in items:
        data_text = json.dumps(item.data, ensure_ascii=False, sort_keys=True)
        cells = [item.created_at.isoformat(), item.module, item.status, f"{item.target.type}: {item.target.value}", data_text]
        table_data.append([Paragraph(html.escape(str(value)), styles["SmallCell"]) for value in cells])
    table = Table(table_data, repeatRows=1, colWidths=[35*mm, 28*mm, 20*mm, 55*mm, 125*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#263445")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#aab4bf")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f8")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    document.build(story)
    return buffer.getvalue()
