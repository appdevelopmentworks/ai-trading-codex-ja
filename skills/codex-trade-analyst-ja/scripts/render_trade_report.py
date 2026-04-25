#!/usr/bin/env python3
"""Render Japanese trade Markdown into a polished PDF report."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    Flowable,
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


PAGE_WIDTH, PAGE_HEIGHT = A4
FONT_GOTHIC = "HeiseiKakuGo-W5"
FONT_MINCHO = "HeiseiMin-W3"

INK = colors.HexColor("#172033")
MUTED = colors.HexColor("#5B6475")
SUBTLE = colors.HexColor("#EEF2F6")
PAPER = colors.HexColor("#FBFCFE")
ACCENT = colors.HexColor("#0F766E")
ACCENT_DARK = colors.HexColor("#0B4F4A")
GOLD = colors.HexColor("#B7791F")
GREEN = colors.HexColor("#15803D")
AMBER = colors.HexColor("#B45309")
RED = colors.HexColor("#B91C1C")
BLUE = colors.HexColor("#1D4ED8")


@dataclass
class ReportMeta:
    title: str
    ticker: str = ""
    company: str = ""
    score: int | None = None
    grade: str = ""
    signal: str = ""
    market: str = ""
    currency: str = ""
    entry: str = ""
    target: str = ""
    stop: str = ""
    disclaimer: str = ""


SCORE_LABELS = {
    "technical": "テクニカル",
    "fundamental": "ファンダメンタル",
    "sentiment": "センチメント",
    "risk": "リスク",
    "thesis": "投資仮説",
}


def register_fonts() -> None:
    pdfmetrics.registerFont(UnicodeCIDFont(FONT_GOTHIC))
    pdfmetrics.registerFont(UnicodeCIDFont(FONT_MINCHO))


def strip_markdown(text: str) -> str:
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    return text.strip()


def inline_markup(text: str) -> str:
    placeholders: list[str] = []

    def hold_bold(match: re.Match[str]) -> str:
        placeholders.append(f"<b>{html.escape(match.group(1))}</b>")
        return f"@@BOLD{len(placeholders) - 1}@@"

    text = re.sub(r"\*\*(.*?)\*\*", hold_bold, text)
    text = re.sub(r"`([^`]*)`", lambda m: html.escape(m.group(1)), text)
    text = html.escape(text)
    for index, value in enumerate(placeholders):
        text = text.replace(f"@@BOLD{index}@@", value)
    return text


def paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(inline_markup(text), style)


def parse_chart_data(markdown: str) -> dict:
    match = re.search(r"<!--\s*chart-data:\s*(.*?)\s*-->", markdown, re.S)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(1).strip())
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_markdown(markdown: str) -> tuple[ReportMeta, list[tuple[str, list[str]]]]:
    lines = markdown.splitlines()
    title = next((line[2:].strip() for line in lines if line.startswith("# ")), "トレード分析レポート")
    meta = ReportMeta(title=strip_markdown(title))
    if ":" in meta.title:
        tail = meta.title.split(":", 1)[1].strip()
        meta.ticker = tail.split("（", 1)[0].strip()
        company_match = re.search(r"（([^）]+)）", tail)
        if company_match:
            meta.company = strip_markdown(company_match.group(1))

    sections: list[tuple[str, list[str]]] = []
    current_title = ""
    current_lines: list[str] = []
    for line in lines:
        if line.startswith(">") and not meta.disclaimer:
            meta.disclaimer = strip_markdown(line.lstrip("> "))
        if line.startswith("## "):
            if current_title:
                sections.append((current_title, current_lines))
            current_title = strip_markdown(line[3:])
            current_lines = []
        elif current_title and not line.startswith("# "):
            current_lines.append(line)
    if current_title:
        sections.append((current_title, current_lines))

    text = "\n".join(lines)
    score_match = re.search(r"総合スコアは\s*\*\*(\d+)/100（([^）]+)）\*\*.*?姿勢は\s*\*\*([^*]+)\*\*", text, re.S)
    if score_match:
        meta.score = int(score_match.group(1))
        meta.grade = score_match.group(2)
        meta.signal = strip_markdown(score_match.group(3))

    market_match = re.search(r"対象市場は\s*\*\*([^*]+)\*\*、通貨は\s*\*\*([^*]+)\*\*", text)
    if market_match:
        meta.market = market_match.group(1)
        meta.currency = market_match.group(2)

    level_match = re.search(
        r"エントリー候補は\s*\*\*([^*]+)\*\*、上値目標は\s*\*\*([^*]+)\*\*、損切り・無効化目安は\s*\*\*([^*]+)\*\*",
        text,
    )
    if level_match:
        meta.entry = level_match.group(1)
        meta.target = level_match.group(2)
        meta.stop = level_match.group(3)

    summary = dict(sections).get("エグゼクティブサマリー", [])
    if summary:
        first_sentence = strip_markdown(" ".join(line for line in summary if line.strip()))
        company_match = re.match(r"(.+?)\s+のサンプル分析", first_sentence)
        if company_match:
            meta.company = company_match.group(1).strip()

    return meta, sections


def score_rows_from_sections(sections: list[tuple[str, list[str]]]) -> dict[str, int]:
    for title, lines in sections:
        if title != "スコアカード":
            continue
        parsed = parse_table(lines)
        if not parsed:
            return {}
        _, rows = parsed
        inferred: dict[str, int] = {}
        for row in rows:
            if len(row) < 2:
                continue
            try:
                score = int(re.search(r"\d+", row[1]).group(0))  # type: ignore[union-attr]
            except Exception:
                continue
            label = row[0]
            if "テクニカル" in label:
                inferred["technical"] = score
            elif "ファンダ" in label:
                inferred["fundamental"] = score
            elif "センチ" in label:
                inferred["sentiment"] = score
            elif "リスク" in label:
                inferred["risk"] = score
            elif "仮説" in label:
                inferred["thesis"] = score
        return inferred
    return {}


def parse_table(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    table_lines = [line.strip() for line in lines if line.strip().startswith("|") and line.strip().endswith("|")]
    if len(table_lines) < 2:
        return None
    rows: list[list[str]] = []
    for line in table_lines:
        cells = [strip_markdown(cell.strip()) for cell in line.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in cells):
            continue
        rows.append(cells)
    if len(rows) < 2:
        return None
    return rows[0], rows[1:]


def non_table_lines(lines: list[str]) -> list[str]:
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            continue
        if re.fullmatch(r"\|?[\s\-:|]+\|?", stripped):
            continue
        output.append(line)
    return output


def score_color(score: int | None) -> colors.Color:
    if score is None:
        return MUTED
    if score >= 75:
        return GREEN
    if score >= 60:
        return ACCENT
    if score >= 45:
        return AMBER
    return RED


def parse_level_value(value: str) -> float | None:
    numbers = [float(item.replace(",", "")) for item in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", value)]
    if not numbers:
        return None
    return sum(numbers) / len(numbers)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class MetricStrip(Flowable):
    def __init__(self, meta: ReportMeta, width: float) -> None:
        super().__init__()
        self.meta = meta
        self.width = width
        self.height = 34 * mm

    def draw(self) -> None:
        c = self.canv
        card_gap = 4 * mm
        card_width = (self.width - card_gap * 3) / 4
        cards = [
            ("総合スコア", f"{self.meta.score if self.meta.score is not None else '-'} / 100", score_color(self.meta.score)),
            ("グレード", self.meta.grade or "-", GOLD),
            ("姿勢", self.meta.signal or "-", ACCENT),
            ("市場 / 通貨", " / ".join(x for x in [self.meta.market, self.meta.currency] if x) or "-", BLUE),
        ]
        for index, (label, value, color) in enumerate(cards):
            x = index * (card_width + card_gap)
            c.setFillColor(colors.white)
            c.setStrokeColor(colors.HexColor("#D8DEE8"))
            c.roundRect(x, 0, card_width, self.height, 6, stroke=1, fill=1)
            c.setFillColor(color)
            c.roundRect(x, self.height - 4.2 * mm, card_width, 4.2 * mm, 6, stroke=0, fill=1)
            c.setFillColor(MUTED)
            c.setFont(FONT_GOTHIC, 8.5)
            c.drawString(x + 4 * mm, self.height - 12 * mm, label)
            c.setFillColor(INK)
            c.setFont(FONT_GOTHIC, 15)
            text = value if len(value) <= 15 else value[:14] + "..."
            c.drawString(x + 4 * mm, self.height - 23 * mm, text)


class ScoreBar(Flowable):
    def __init__(self, score: int, width: float = 42 * mm, height: float = 4.5 * mm) -> None:
        super().__init__()
        self.score = max(0, min(100, score))
        self.width = width
        self.height = height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.HexColor("#E5EAF1"))
        c.roundRect(0, 0, self.width, self.height, 2, stroke=0, fill=1)
        c.setFillColor(score_color(self.score))
        c.roundRect(0, 0, self.width * self.score / 100, self.height, 2, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont(FONT_GOTHIC, 7)
        c.drawRightString(self.width, self.height + 1.5, f"{self.score}")


class LevelStrip(Flowable):
    def __init__(self, meta: ReportMeta, width: float) -> None:
        super().__init__()
        self.meta = meta
        self.width = width
        self.height = 25 * mm

    def draw(self) -> None:
        c = self.canv
        gap = 4 * mm
        card_width = (self.width - gap * 2) / 3
        cards = [
            ("ENTRY", self.meta.entry or "-", ACCENT),
            ("TARGET", self.meta.target or "-", GREEN),
            ("INVALIDATION", self.meta.stop or "-", RED),
        ]
        for index, (label, value, color) in enumerate(cards):
            x = index * (card_width + gap)
            c.setFillColor(colors.white)
            c.setStrokeColor(colors.HexColor("#D8DEE8"))
            c.roundRect(x, 0, card_width, self.height, 5, stroke=1, fill=1)
            c.setFillColor(color)
            c.setFont("Helvetica-Bold", 7.5)
            c.drawString(x + 4 * mm, self.height - 8 * mm, label)
            c.setFillColor(INK)
            c.setFont(FONT_GOTHIC, 11)
            c.drawString(x + 4 * mm, self.height - 17 * mm, value[:24])


class Callout(Flowable):
    def __init__(self, text: str, width: float, accent: colors.Color = GOLD) -> None:
        super().__init__()
        self.text = strip_markdown(text)
        self.width = width
        self.accent = accent
        self.height = 22 * mm

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.HexColor("#FFF8E8"))
        c.setStrokeColor(colors.HexColor("#F3D08A"))
        c.roundRect(0, 0, self.width, self.height, 5, stroke=1, fill=1)
        c.setFillColor(self.accent)
        c.rect(0, 0, 3 * mm, self.height, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont(FONT_GOTHIC, 8.8)
        max_chars = 56
        lines = [self.text[i : i + max_chars] for i in range(0, len(self.text), max_chars)][:3]
        y = self.height - 7 * mm
        for line in lines:
            c.drawString(6 * mm, y, line)
            y -= 5 * mm


class SectionBand(Flowable):
    def __init__(self, title: str, width: float, color: colors.Color = ACCENT_DARK) -> None:
        super().__init__()
        self.title = title
        self.width = width
        self.color = color
        self.height = 10 * mm

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(self.color)
        c.roundRect(0, 0, self.width, self.height, 4, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont(FONT_GOTHIC, 10.5)
        c.drawString(5 * mm, 3.2 * mm, self.title)


class RadarChart(Flowable):
    def __init__(self, scores: dict[str, int], width: float, height: float) -> None:
        super().__init__()
        self.scores = scores
        self.width = width
        self.height = height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.HexColor("#D8DEE8"))
        c.roundRect(0, 0, self.width, self.height, 6, stroke=1, fill=1)
        c.setFillColor(INK)
        c.setFont(FONT_GOTHIC, 10)
        c.drawString(5 * mm, self.height - 8 * mm, "5軸スコア・レーダー")
        c.setFillColor(MUTED)
        c.setFont(FONT_GOTHIC, 7.2)
        c.drawString(5 * mm, self.height - 13 * mm, "各専門エージェントの強弱を可視化")

        keys = ["technical", "fundamental", "sentiment", "risk", "thesis"]
        cx = self.width / 2
        cy = self.height / 2 - 6 * mm
        radius = min(self.width, self.height) * 0.28
        angles = [math.radians(-90 + i * 360 / len(keys)) for i in range(len(keys))]

        c.setStrokeColor(colors.HexColor("#E3E8EF"))
        c.setLineWidth(0.5)
        for step in range(1, 6):
            r = radius * step / 5
            path = c.beginPath()
            for index, angle in enumerate(angles):
                x = cx + math.cos(angle) * r
                y = cy + math.sin(angle) * r
                if index == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            path.close()
            c.drawPath(path, stroke=1, fill=0)

        for key, angle in zip(keys, angles):
            c.setStrokeColor(colors.HexColor("#D8DEE8"))
            c.line(cx, cy, cx + math.cos(angle) * radius, cy + math.sin(angle) * radius)
            label = SCORE_LABELS[key]
            lx = cx + math.cos(angle) * (radius + 12)
            ly = cy + math.sin(angle) * (radius + 12)
            c.setFillColor(INK)
            c.setFont(FONT_GOTHIC, 6.8)
            c.drawCentredString(lx, ly - 2, label)

        path = c.beginPath()
        points = []
        for index, (key, angle) in enumerate(zip(keys, angles)):
            score = clamp(float(self.scores.get(key, 0)), 0, 100)
            r = radius * score / 100
            x = cx + math.cos(angle) * r
            y = cy + math.sin(angle) * r
            points.append((x, y, score))
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.close()
        c.setFillColor(colors.HexColor("#D7F0ED"))
        c.setStrokeColor(ACCENT)
        c.setLineWidth(1.4)
        c.drawPath(path, stroke=1, fill=1)
        c.setFillColor(ACCENT_DARK)
        for x, y, score in points:
            c.circle(x, y, 2.2, stroke=0, fill=1)
            c.setFont("Helvetica-Bold", 6.5)
            c.drawCentredString(x, y + 4, f"{int(score)}")


class PriceChart(Flowable):
    def __init__(self, prices: list[dict], meta: ReportMeta, width: float, height: float) -> None:
        super().__init__()
        self.prices = prices
        self.meta = meta
        self.width = width
        self.height = height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.HexColor("#D8DEE8"))
        c.roundRect(0, 0, self.width, self.height, 6, stroke=1, fill=1)
        c.setFillColor(INK)
        c.setFont(FONT_GOTHIC, 10)
        c.drawString(5 * mm, self.height - 8 * mm, "株価チャート")
        c.setFillColor(MUTED)
        c.setFont(FONT_GOTHIC, 7.2)
        c.drawString(5 * mm, self.height - 13 * mm, "価格推移と研究上の価格水準")

        values = [float(point.get("close", 0)) for point in self.prices if isinstance(point.get("close", 0), (int, float))]
        if len(values) < 2:
            c.setFillColor(MUTED)
            c.setFont(FONT_GOTHIC, 9)
            c.drawCentredString(self.width / 2, self.height / 2, "価格データ未取得")
            return

        left = 9 * mm
        right = self.width - 7 * mm
        bottom = 13 * mm
        top = self.height - 20 * mm
        data_min = min(values)
        data_max = max(values)
        level_values = [value for value in [parse_level_value(self.meta.entry), parse_level_value(self.meta.target), parse_level_value(self.meta.stop)] if value]
        if level_values:
            data_min = min(data_min, min(level_values))
            data_max = max(data_max, max(level_values))
        pad = max((data_max - data_min) * 0.12, 1)
        low = data_min - pad
        high = data_max + pad

        def x_at(index: int) -> float:
            return left + (right - left) * index / (len(values) - 1)

        def y_at(value: float) -> float:
            return bottom + (top - bottom) * (value - low) / (high - low)

        c.setStrokeColor(colors.HexColor("#E3E8EF"))
        c.setLineWidth(0.5)
        for step in range(5):
            y = bottom + (top - bottom) * step / 4
            c.line(left, y, right, y)
            label_value = low + (high - low) * step / 4
            c.setFillColor(MUTED)
            c.setFont("Helvetica", 6.3)
            c.drawRightString(left - 2, y - 2, f"{label_value:,.0f}")

        c.setStrokeColor(colors.HexColor("#CBD5E1"))
        c.line(left, bottom, right, bottom)
        c.line(left, bottom, left, top)

        path = c.beginPath()
        for index, value in enumerate(values):
            x = x_at(index)
            y = y_at(value)
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        c.setStrokeColor(ACCENT)
        c.setLineWidth(2)
        c.drawPath(path, stroke=1, fill=0)

        c.setFillColor(ACCENT_DARK)
        for index, value in enumerate(values):
            c.circle(x_at(index), y_at(value), 1.6, stroke=0, fill=1)

        for label, raw, color in [
            ("ENTRY", self.meta.entry, ACCENT),
            ("TARGET", self.meta.target, GREEN),
            ("STOP", self.meta.stop, RED),
        ]:
            parsed = parse_level_value(raw)
            if parsed is None:
                continue
            y = y_at(parsed)
            c.setStrokeColor(color)
            c.setDash(2, 2)
            c.line(left, y, right, y)
            c.setDash()
            c.setFillColor(color)
            c.setFont("Helvetica-Bold", 6.5)
            c.drawString(right - 26 * mm, y + 2, f"{label}: {raw[:18]}")

        c.setFillColor(MUTED)
        c.setFont("Helvetica", 6.5)
        labels = [str(point.get("label", "")) for point in self.prices]
        if labels:
            c.drawString(left, bottom - 8, labels[0])
            c.drawRightString(right, bottom - 8, labels[-1])


class SectorComparisonChart(Flowable):
    def __init__(self, rows: list[dict], width: float, height: float) -> None:
        super().__init__()
        self.rows = rows
        self.width = width
        self.height = height

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(colors.white)
        c.setStrokeColor(colors.HexColor("#D8DEE8"))
        c.roundRect(0, 0, self.width, self.height, 6, stroke=1, fill=1)
        c.setFillColor(INK)
        c.setFont(FONT_GOTHIC, 10)
        c.drawString(5 * mm, self.height - 8 * mm, "セクター・指数比較")
        c.setFillColor(MUTED)
        c.setFont(FONT_GOTHIC, 7.2)
        c.drawString(5 * mm, self.height - 13 * mm, "相対強度 0-100。高いほど相対的に強い想定")

        rows = [
            (str(row.get("name", "")), int(row.get("relative_strength", 0)))
            for row in self.rows
            if row.get("name")
        ][:7]
        if not rows:
            c.setFillColor(MUTED)
            c.setFont(FONT_GOTHIC, 9)
            c.drawCentredString(self.width / 2, self.height / 2, "比較データ未取得")
            return

        label_w = 34 * mm
        bar_left = label_w + 8 * mm
        bar_right = self.width - 13 * mm
        y = self.height - 23 * mm
        row_gap = 8 * mm
        for index, (name, strength) in enumerate(rows):
            color = ACCENT if index == 0 else score_color(strength)
            c.setFillColor(INK)
            c.setFont(FONT_GOTHIC, 7.5)
            c.drawString(6 * mm, y - 1, name[:18])
            c.setFillColor(colors.HexColor("#E5EAF1"))
            c.roundRect(bar_left, y - 2, bar_right - bar_left, 4.2 * mm, 2, stroke=0, fill=1)
            c.setFillColor(color)
            c.roundRect(bar_left, y - 2, (bar_right - bar_left) * clamp(strength, 0, 100) / 100, 4.2 * mm, 2, stroke=0, fill=1)
            c.setFillColor(INK)
            c.setFont("Helvetica-Bold", 7)
            c.drawRightString(self.width - 6 * mm, y - 0.5, f"{strength}")
            y -= row_gap


def make_styles() -> dict[str, ParagraphStyle]:
    return {
        "cover_title": ParagraphStyle(
            "cover_title",
            fontName=FONT_GOTHIC,
            fontSize=23,
            leading=30,
            textColor=INK,
            alignment=TA_LEFT,
            spaceAfter=8,
        ),
        "cover_subtitle": ParagraphStyle(
            "cover_subtitle",
            fontName=FONT_GOTHIC,
            fontSize=10,
            leading=15,
            textColor=MUTED,
            alignment=TA_LEFT,
        ),
        "body": ParagraphStyle(
            "body",
            fontName=FONT_MINCHO,
            fontSize=9.5,
            leading=15,
            textColor=INK,
            spaceAfter=5,
        ),
        "bullet": ParagraphStyle(
            "bullet",
            fontName=FONT_MINCHO,
            fontSize=9.2,
            leading=14,
            textColor=INK,
            leftIndent=8 * mm,
            firstLineIndent=-4 * mm,
            spaceAfter=3,
        ),
        "small": ParagraphStyle(
            "small",
            fontName=FONT_GOTHIC,
            fontSize=8,
            leading=11,
            textColor=MUTED,
        ),
        "center": ParagraphStyle(
            "center",
            fontName=FONT_GOTHIC,
            fontSize=9,
            leading=12,
            textColor=MUTED,
            alignment=TA_CENTER,
        ),
    }


def page_background(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, PAGE_WIDTH, PAGE_HEIGHT, stroke=0, fill=1)
    canvas.setFillColor(ACCENT_DARK)
    canvas.rect(0, PAGE_HEIGHT - 15 * mm, PAGE_WIDTH, 15 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 8)
    canvas.drawString(18 * mm, PAGE_HEIGHT - 9.5 * mm, "CODEX TRADE ANALYST JA")
    canvas.setFillColor(MUTED)
    canvas.setStrokeColor(colors.HexColor("#D8DEE8"))
    canvas.line(18 * mm, 15 * mm, PAGE_WIDTH - 18 * mm, 15 * mm)
    canvas.setFont(FONT_GOTHIC, 7.5)
    canvas.drawString(18 * mm, 9 * mm, "教育・研究目的のレポート。投資助言、売買推奨、利益保証ではありません。")
    canvas.drawRightString(PAGE_WIDTH - 18 * mm, 9 * mm, f"{doc.page}")
    canvas.restoreState()


def build_cover(meta: ReportMeta, styles: dict[str, ParagraphStyle], content_width: float) -> list:
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    subtitle = "内部分析は英語Markdown、ユーザー向け出力は日本語で構成したマルチエージェント調査レポートです。"
    story = [
        Spacer(1, 14 * mm),
        paragraph(meta.title, styles["cover_title"]),
        paragraph(subtitle, styles["cover_subtitle"]),
        Spacer(1, 8 * mm),
        MetricStrip(meta, content_width),
        Spacer(1, 7 * mm),
    ]
    if meta.entry or meta.target or meta.stop:
        story.extend([LevelStrip(meta, content_width), Spacer(1, 7 * mm)])
    overview_rows = [
        ["銘柄", meta.ticker or "-"],
        ["会社名", meta.company or "-"],
        ["作成日時", generated],
        ["レポート種別", "Research"],
    ]
    table = Table(overview_rows, colWidths=[32 * mm, content_width - 32 * mm])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_GOTHIC),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("TEXTCOLOR", (0, 0), (0, -1), MUTED),
                ("TEXTCOLOR", (1, 0), (1, -1), INK),
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D8DEE8")),
                ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#D8DEE8")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 8 * mm))
    if meta.disclaimer:
        story.append(Callout(meta.disclaimer, content_width))
    story.extend(
        [
            Spacer(1, 12 * mm),
            HRFlowable(width=content_width, thickness=0.8, color=colors.HexColor("#D8DEE8")),
            Spacer(1, 4 * mm),
            paragraph("このPDFは、スコアだけでなく不確実性・無効化条件・確認事項を読むためのレポートです。実データ分析では、価格、開示、ニュース、マクロ環境を必ず最新ソースで検証します。", styles["small"]),
            PageBreak(),
        ]
    )
    return story


def build_visual_page(
    meta: ReportMeta,
    sections: list[tuple[str, list[str]]],
    chart_data: dict,
    styles: dict[str, ParagraphStyle],
    content_width: float,
) -> list:
    scores = chart_data.get("scores") if isinstance(chart_data.get("scores"), dict) else {}
    scores = {key: int(value) for key, value in scores.items() if isinstance(value, (int, float, str)) and str(value).isdigit()}
    if not scores:
        scores = score_rows_from_sections(sections)

    prices = chart_data.get("price_history", [])
    if not isinstance(prices, list):
        prices = []
    sector_rows = chart_data.get("sector_comparison", [])
    if not isinstance(sector_rows, list):
        sector_rows = []

    if not scores and not prices and not sector_rows:
        return []

    half_width = (content_width - 5 * mm) / 2
    top_charts = Table(
        [[RadarChart(scores, half_width, 82 * mm), PriceChart(prices, meta, half_width, 82 * mm)]],
        colWidths=[half_width, half_width],
    )
    top_charts.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    return [
        SectionBand("ビジュアル分析サマリー", content_width),
        Spacer(1, 4 * mm),
        top_charts,
        Spacer(1, 6 * mm),
        SectorComparisonChart(sector_rows, content_width, 65 * mm),
        Spacer(1, 5 * mm),
        paragraph(
            "チャートは分析を読みやすくするための補助表示です。価格、出来高、指数、同業比較は取得時点のソースと更新時刻を確認して読み替えてください。",
            styles["small"],
        ),
        PageBreak(),
    ]


def scorecard_table(headers: list[str], rows: list[list[str]], content_width: float, styles: dict[str, ParagraphStyle]) -> Table:
    data: list[list] = [["項目", "スコア", "ウェイト", "読み方"]]
    for row in rows:
        name = row[0] if len(row) > 0 else ""
        score_text = row[1] if len(row) > 1 else "0"
        weight = row[2] if len(row) > 2 else ""
        note = row[3] if len(row) > 3 else ""
        try:
            score = int(re.search(r"\d+", score_text).group(0))  # type: ignore[union-attr]
        except Exception:
            score = 0
        data.append(
            [
                paragraph(name, styles["body"]),
                ScoreBar(score),
                paragraph(weight, styles["body"]),
                paragraph(note, styles["body"]),
            ]
        )
    table = Table(data, colWidths=[34 * mm, 48 * mm, 22 * mm, content_width - 104 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), FONT_GOTHIC),
                ("FONTSIZE", (0, 0), (-1, 0), 8.5),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT_DARK),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D8DEE8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def generic_table(headers: list[str], rows: list[list[str]], content_width: float, styles: dict[str, ParagraphStyle]) -> Table:
    column_count = max(len(headers), max((len(row) for row in rows), default=0))
    widths = [content_width / column_count] * column_count
    data = [[paragraph(cell, styles["body"]) for cell in headers]]
    for row in rows:
        padded = row + [""] * (column_count - len(row))
        data.append([paragraph(cell, styles["body"]) for cell in padded[:column_count]])
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_GOTHIC),
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT_DARK),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F7FA")]),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D8DEE8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def render_section(title: str, lines: list[str], content_width: float, styles: dict[str, ParagraphStyle]) -> list:
    flowables: list = [SectionBand(title, content_width), Spacer(1, 4 * mm)]
    parsed = parse_table(lines)
    if parsed:
        headers, rows = parsed
        if title == "スコアカード":
            flowables.extend([scorecard_table(headers, rows, content_width, styles), Spacer(1, 5 * mm)])
        else:
            flowables.extend([generic_table(headers, rows, content_width, styles), Spacer(1, 5 * mm)])

    for line in non_table_lines(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("- "):
            flowables.append(paragraph("・" + stripped[2:], styles["bullet"]))
        elif re.match(r"^\d+\.\s+", stripped):
            flowables.append(paragraph(stripped, styles["bullet"]))
        elif stripped.startswith(">"):
            flowables.append(Callout(stripped.lstrip("> "), content_width))
            flowables.append(Spacer(1, 3 * mm))
        elif stripped.startswith("### "):
            flowables.append(paragraph(strip_markdown(stripped[4:]), styles["body"]))
        else:
            flowables.append(paragraph(stripped, styles["body"]))
    flowables.append(Spacer(1, 5 * mm))
    return [KeepTogether(flowables[:3])] + flowables[3:] if len(flowables) > 3 else flowables


def render(markdown_path: Path, pdf_path: Path, title: str | None = None) -> None:
    register_fonts()
    markdown = markdown_path.read_text(encoding="utf-8")
    meta, sections = parse_markdown(markdown)
    chart_data = parse_chart_data(markdown)
    if title:
        meta.title = title

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    margin_x = 17 * mm
    margin_top = 23 * mm
    margin_bottom = 20 * mm
    content_width = PAGE_WIDTH - margin_x * 2
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        rightMargin=margin_x,
        leftMargin=margin_x,
        topMargin=margin_top,
        bottomMargin=margin_bottom,
        title=meta.title,
        author="Codex Trade Analyst JA",
    )
    styles = make_styles()
    story: list = build_cover(meta, styles, content_width)
    story.extend(build_visual_page(meta, sections, chart_data, styles, content_width))
    for section_title, section_lines in sections:
        story.extend(render_section(section_title, section_lines, content_width, styles))
    doc.build(story, onFirstPage=page_background, onLaterPages=page_background)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render Japanese Markdown to a polished PDF report.")
    parser.add_argument("--input", required=True, type=Path, help="Japanese Markdown input file")
    parser.add_argument("--output", required=True, type=Path, help="PDF output path")
    parser.add_argument("--title", default=None, help="PDF metadata title")
    args = parser.parse_args(argv)

    if not args.input.exists():
        parser.error(f"input file not found: {args.input}")
    render(args.input, args.output, args.title)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
