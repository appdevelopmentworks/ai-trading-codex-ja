#!/usr/bin/env python3
"""Fetch live Japanese equity price data and generate a Japanese PDF report."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import importlib.util
import io
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
RENDERER_PATH = ROOT / "skills" / "codex-trade-analyst-ja" / "scripts" / "render_trade_report.py"
DEFAULT_BENCHMARKS = [
    ("TOPIX ETF", "1308.T"),
    ("日経225 ETF", "1321.T"),
    ("日経平均", "^N225"),
]
WEIGHTS = {
    "technical": 0.25,
    "fundamental": 0.25,
    "sentiment": 0.20,
    "risk": 0.15,
    "thesis": 0.15,
}
YANOSHIN_TDNET_BASE = "https://webapi.yanoshin.jp/webapi/tdnet/list"
EDINET_API_BASE = "https://api.edinet-fsa.go.jp/api/v2"
CACHE_DIR = ROOT / ".cache" / "edinet" / "documents"
EDINET_CSV_CACHE_DIR = ROOT / ".cache" / "edinet" / "csv"
EDINET_CSV_COLUMNS = {
    "element_id": "要素ID",
    "name": "項目名",
    "context": "コンテキストID",
    "relative_year": "相対年度",
    "consolidated": "連結・個別",
    "period_type": "期間・時点",
    "unit_id": "ユニットID",
    "unit": "単位",
    "value": "値",
}
EDINET_FINANCIAL_METRICS = [
    {
        "key": "revenue",
        "label": "売上収益",
        "kind": "duration",
        "patterns": [
            "OperatingRevenuesIFRSKeyFinancialData",
            "RevenueIFRSSummaryOfBusinessResults",
            "NetSalesSummaryOfBusinessResults",
            "OperatingRevenue1SummaryOfBusinessResults",
            "TotalNetRevenuesIFRS",
            "OperatingRevenuesIFRS",
        ],
    },
    {
        "key": "operating_profit",
        "label": "営業利益",
        "kind": "duration",
        "patterns": [
            "OperatingProfitLossIFRS",
            "OperatingIncomeLossSummaryOfBusinessResults",
            "OperatingProfitLossIFRSSummaryOfBusinessResults",
            "OperatingIncome",
        ],
    },
    {
        "key": "profit_before_tax",
        "label": "税引前利益",
        "kind": "duration",
        "patterns": [
            "ProfitLossBeforeTaxIFRSSummaryOfBusinessResults",
            "ProfitBeforeTax",
            "IncomeBeforeIncomeTaxes",
        ],
    },
    {
        "key": "net_income",
        "label": "親会社所有者帰属利益",
        "kind": "duration",
        "patterns": [
            "ProfitLossAttributableToOwnersOfParentIFRSSummaryOfBusinessResults",
            "ProfitLossAttributableToOwnersOfParent",
            "NetIncomeLoss",
        ],
    },
    {
        "key": "operating_cf",
        "label": "営業CF",
        "kind": "duration",
        "patterns": [
            "CashFlowsFromUsedInOperatingActivitiesIFRSSummaryOfBusinessResults",
            "NetCashProvidedByUsedInOperatingActivities",
        ],
    },
    {
        "key": "total_assets",
        "label": "総資産",
        "kind": "instant",
        "patterns": [
            "TotalAssetsIFRSSummaryOfBusinessResults",
            "TotalAssetsSummaryOfBusinessResults",
            ":AssetsIFRS",
        ],
    },
    {
        "key": "equity",
        "label": "自己資本相当",
        "kind": "instant",
        "patterns": [
            "EquityAttributableToOwnersOfParentIFRSSummaryOfBusinessResults",
            "EquityAttributableToOwnersOfParentIFRS",
            "NetAssetsSummaryOfBusinessResults",
            ":EquityIFRS",
        ],
    },
    {
        "key": "cash",
        "label": "現金及び現金同等物",
        "kind": "instant",
        "patterns": [
            "CashAndCashEquivalentsIFRSSummaryOfBusinessResults",
            "CashAndCashEquivalentsIFRS",
        ],
    },
    {
        "key": "eps",
        "label": "EPS",
        "kind": "duration",
        "patterns": [
            "BasicEarningsLossPerShareIFRSSummaryOfBusinessResults",
            "BasicEarningsLossPerShare",
        ],
    },
    {
        "key": "equity_ratio",
        "label": "自己資本比率",
        "kind": "instant",
        "patterns": [
            "RatioOfOwnersEquityToGrossAssetsIFRSSummaryOfBusinessResults",
            "EquityToAssetRatioSummaryOfBusinessResults",
        ],
    },
]


def load_renderer():
    spec = importlib.util.spec_from_file_location("render_trade_report", RENDERER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load renderer from {RENDERER_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_env_file(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_edinet_api_key() -> str:
    load_env_file()
    return os.environ.get("EDINET_API_KEY", "").strip()


def normalize_jp_symbol(raw: str) -> str:
    value = raw.strip().upper()
    value = value.replace("．", ".")
    if re.fullmatch(r"\d{4}", value):
        return f"{value}.T"
    if re.fullmatch(r"\d{4}\.T", value):
        return value
    if re.fullmatch(r"\d{4}\.JP", value):
        return value.replace(".JP", ".T")
    raise ValueError(
        f"日本株の4桁コードまたは4桁.T形式で指定してください。例: 7203 または 7203.T。企業名検索は次フェーズで追加予定です: {raw}"
    )


def symbol_to_security_code(symbol: str) -> str:
    return symbol.split(".", 1)[0]


def edinet_sec_code(symbol: str) -> str:
    return f"{symbol_to_security_code(symbol)}0"


def yahoo_chart_url(symbol: str, period: str, interval: str) -> str:
    query = urllib.parse.urlencode({"range": period, "interval": interval, "events": "div,splits"})
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{query}"


def fetch_chart(symbol: str, period: str = "1y", interval: str = "1d") -> dict:
    url = yahoo_chart_url(symbol, period, interval)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 CodexTradeAnalystJA/1.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Yahoo Financeからデータを取得できませんでした: {exc}") from exc

    chart = payload.get("chart", {})
    error = chart.get("error")
    if error:
        raise RuntimeError(f"Yahoo Finance API error for {symbol}: {error}")
    results = chart.get("result") or []
    if not results:
        raise RuntimeError(f"Yahoo Financeにデータがありません: {symbol}")
    result = results[0]
    timestamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    meta = result.get("meta", {})

    rows = []
    for index, timestamp in enumerate(timestamps):
        close = value_at(quote.get("close", []), index)
        if close is None:
            continue
        rows.append(
            {
                "date": dt.datetime.fromtimestamp(timestamp, dt.UTC).date().isoformat(),
                "open": value_at(quote.get("open", []), index),
                "high": value_at(quote.get("high", []), index),
                "low": value_at(quote.get("low", []), index),
                "close": float(close),
                "volume": value_at(quote.get("volume", []), index) or 0,
            }
        )
    if len(rows) < 30:
        raise RuntimeError(f"分析に必要な日足データが不足しています: {symbol} ({len(rows)} rows)")
    return {"symbol": symbol, "meta": meta, "rows": rows, "url": url}


def fetch_json_url(url: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 CodexTradeAnalystJA/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_tdnet_yanoshin(symbol: str, limit: int = 8, has_xbrl: bool = False) -> dict:
    security_code = symbol_to_security_code(symbol)
    query = {"limit": str(limit)}
    if has_xbrl:
        query["hasXBRL"] = "1"
    url = f"{YANOSHIN_TDNET_BASE}/{security_code}.json2?{urllib.parse.urlencode(query)}"
    try:
        payload = fetch_json_url(url)
    except Exception as exc:
        return {
            "source": "Yanoshin TDnet WEB-API",
            "url": url,
            "error": str(exc),
            "items": [],
        }
    items = []
    for raw in payload.get("items", [])[:limit]:
        if not isinstance(raw, dict):
            continue
        items.append(
            {
                "pubdate": str(raw.get("pubdate") or ""),
                "company_code": str(raw.get("company_code") or ""),
                "company_name": str(raw.get("company_name") or ""),
                "title": str(raw.get("title") or ""),
                "document_url": str(raw.get("document_url") or ""),
                "xbrl_url": str(raw.get("url_xbrl") or raw.get("url_report_type_summary") or ""),
                "markets": str(raw.get("markets_string") or ""),
            }
        )
    return {
        "source": "Yanoshin TDnet WEB-API",
        "url": url,
        "total_count": payload.get("total_count", len(items)),
        "condition_desc": payload.get("condition_desc", ""),
        "items": items,
    }


def edinet_documents_url(date_value: str, api_key: str | None = None) -> str:
    query = {"date": date_value, "type": "2"}
    if api_key:
        query["Subscription-Key"] = api_key
    return f"{EDINET_API_BASE}/documents.json?{urllib.parse.urlencode(query)}"


def safe_edinet_documents_url(date_value: str) -> str:
    return edinet_documents_url(date_value, None)


def fetch_edinet_documents_for_date(date_value: str, api_key: str, use_cache: bool = True) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{date_value}.json"
    if use_cache and cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    request = urllib.request.Request(
        edinet_documents_url(date_value, api_key),
        headers={
            "User-Agent": "Mozilla/5.0 CodexTradeAnalystJA/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def edinet_document_url(doc_id: str, document_type: int, api_key: str | None = None) -> str:
    query = {"type": str(document_type)}
    if api_key:
        query["Subscription-Key"] = api_key
    return f"{EDINET_API_BASE}/documents/{urllib.parse.quote(doc_id)}?{urllib.parse.urlencode(query)}"


def fetch_edinet_document_zip(doc_id: str, document_type: int, api_key: str, use_cache: bool = True) -> Path:
    EDINET_CSV_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "csv" if document_type == 5 else f"type{document_type}"
    cache_path = EDINET_CSV_CACHE_DIR / f"{doc_id}.{suffix}.zip"
    if use_cache and cache_path.exists() and zipfile.is_zipfile(cache_path):
        return cache_path
    request = urllib.request.Request(
        edinet_document_url(doc_id, document_type, api_key),
        headers={
            "User-Agent": "Mozilla/5.0 CodexTradeAnalystJA/1.0",
            "Accept": "application/zip,application/octet-stream,*/*",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read()
    cache_path.write_bytes(data)
    if not zipfile.is_zipfile(cache_path):
        cache_path.unlink(missing_ok=True)
        raise RuntimeError(f"EDINET document response was not a ZIP file for {doc_id} type={document_type}")
    return cache_path


def read_edinet_csv_zip(zip_path: Path) -> list[dict]:
    rows: list[dict] = []
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.lower().endswith(".csv"):
                continue
            raw = archive.read(name)
            text = None
            for encoding in ("utf-16", "utf-8-sig", "cp932"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                continue
            reader = csv.DictReader(io.StringIO(text), delimiter="\t")
            for row in reader:
                row["_source_file"] = name
                rows.append(row)
    return rows


def parse_numeric(value: str | None) -> float | None:
    if value is None:
        return None
    cleaned = str(value).strip().replace(",", "").replace("△", "-")
    if cleaned in {"", "-", "－", "―", "None"}:
        return None
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = f"-{cleaned[1:-1]}"
    try:
        return float(cleaned)
    except ValueError:
        return None


def metric_pattern_matches(element_id: str, pattern: str) -> bool:
    if pattern.startswith(":"):
        tail = pattern[1:]
        return element_id.endswith(f":{tail}") or element_id.endswith(tail)
    return pattern.lower() in element_id.lower()


def edinet_context_rank(context: str, kind: str, prior: bool = False) -> int | None:
    if any(token in context for token in ["Member", "Axis", "Segment"]):
        return None
    duration_current = ["InterimDuration", "CurrentYearDuration", "CurrentYTDDuration", "CurrentQuarterDuration"]
    duration_prior = ["Prior1InterimDuration", "Prior1YearDuration", "Prior1YTDDuration", "Prior1QuarterDuration"]
    instant_current = ["InterimInstant", "CurrentYearInstant", "CurrentQuarterInstant", "FilingDateInstant"]
    instant_prior = ["Prior1InterimInstant", "Prior1YearInstant", "Prior1QuarterInstant"]
    candidates = duration_prior if prior and kind == "duration" else duration_current if kind == "duration" else instant_prior if prior else instant_current
    for index, candidate in enumerate(candidates):
        if context == candidate:
            return index
    return None


def extract_edinet_metric(rows: list[dict], definition: dict, prior: bool = False) -> dict | None:
    matches: list[tuple[int, int, dict, float]] = []
    for row in rows:
        element_id = str(row.get(EDINET_CSV_COLUMNS["element_id"], ""))
        value = parse_numeric(row.get(EDINET_CSV_COLUMNS["value"]))
        if value is None:
            continue
        context = str(row.get(EDINET_CSV_COLUMNS["context"], ""))
        context_rank = edinet_context_rank(context, definition["kind"], prior)
        if context_rank is None:
            continue
        for pattern_rank, pattern in enumerate(definition["patterns"]):
            if metric_pattern_matches(element_id, pattern):
                matches.append((context_rank, pattern_rank, row, value))
                break
    if not matches:
        return None
    context_rank, pattern_rank, row, value = sorted(matches, key=lambda item: (item[0], item[1]))[0]
    return {
        "value": value,
        "element_id": row.get(EDINET_CSV_COLUMNS["element_id"], ""),
        "name": row.get(EDINET_CSV_COLUMNS["name"], ""),
        "context": row.get(EDINET_CSV_COLUMNS["context"], ""),
        "relative_year": row.get(EDINET_CSV_COLUMNS["relative_year"], ""),
        "unit": row.get(EDINET_CSV_COLUMNS["unit"], ""),
        "source_file": row.get("_source_file", ""),
    }


def extract_edinet_financial_metrics(rows: list[dict]) -> dict:
    metrics: dict[str, dict] = {}
    for definition in EDINET_FINANCIAL_METRICS:
        current = extract_edinet_metric(rows, definition, prior=False)
        prior = extract_edinet_metric(rows, definition, prior=True)
        if not current and not prior:
            continue
        entry = {
            "label": definition["label"],
            "kind": definition["kind"],
            "current": current,
            "prior": prior,
        }
        if current and prior and prior["value"]:
            entry["change_pct"] = pct_change(prior["value"], current["value"])
        metrics[definition["key"]] = entry

    revenue = metrics.get("revenue", {}).get("current", {}).get("value")
    operating_profit = metrics.get("operating_profit", {}).get("current", {}).get("value")
    net_income = metrics.get("net_income", {}).get("current", {}).get("value")
    total_assets = metrics.get("total_assets", {}).get("current", {}).get("value")
    equity = metrics.get("equity", {}).get("current", {}).get("value")
    if revenue:
        if operating_profit is not None:
            metrics["operating_margin"] = {
                "label": "営業利益率",
                "kind": "ratio",
                "current": {"value": operating_profit / revenue * 100, "unit": "%"},
            }
        if net_income is not None:
            metrics["net_margin"] = {
                "label": "純利益率",
                "kind": "ratio",
                "current": {"value": net_income / revenue * 100, "unit": "%"},
            }
    if equity and total_assets:
        metrics["calculated_equity_ratio"] = {
            "label": "自己資本比率（概算）",
            "kind": "ratio",
            "current": {"value": equity / total_assets * 100, "unit": "%"},
        }
    return metrics


def fetch_edinet_financial_snapshot(financial_items: list[dict], api_key: str, use_cache: bool = True) -> dict:
    for item in financial_items:
        if not item.get("csv_available"):
            continue
        doc_id = item.get("doc_id", "")
        if not doc_id:
            continue
        try:
            zip_path = fetch_edinet_document_zip(doc_id, 5, api_key, use_cache)
            rows = read_edinet_csv_zip(zip_path)
            metrics = extract_edinet_financial_metrics(rows)
        except Exception as exc:
            return {"error": str(exc), "source_doc_id": doc_id}
        return {
            "source_doc_id": doc_id,
            "source_description": item.get("doc_description", ""),
            "submit_datetime": item.get("submit_datetime", ""),
            "edinet_code": item.get("edinet_code", ""),
            "row_count": len(rows),
            "metric_count": len(metrics),
            "metrics": metrics,
            "cache_path": str(zip_path.relative_to(ROOT)),
        }
    return {"error": "No CSV-enabled financial EDINET filing was found in the scanned period."}


def simplify_edinet_doc(raw: dict) -> dict:
    description = str(raw.get("docDescription") or "")
    if any(keyword in description for keyword in ["有価証券報告書", "半期報告書", "四半期報告書"]):
        category = "financial"
    elif any(keyword in description for keyword in ["大量保有", "変更報告書"]):
        category = "large-holding"
    elif any(keyword in description for keyword in ["自己株券買付状況", "自己株券買付"]):
        category = "buyback"
    else:
        category = "other"
    return {
        "doc_id": str(raw.get("docID") or ""),
        "edinet_code": str(raw.get("edinetCode") or ""),
        "sec_code": str(raw.get("secCode") or ""),
        "filer_name": str(raw.get("filerName") or ""),
        "submit_datetime": str(raw.get("submitDateTime") or ""),
        "doc_description": description,
        "category": category,
        "doc_type_code": str(raw.get("docTypeCode") or ""),
        "form_code": str(raw.get("formCode") or ""),
        "period_start": str(raw.get("periodStart") or ""),
        "period_end": str(raw.get("periodEnd") or ""),
        "csv_available": str(raw.get("csvFlag") or "") == "1",
        "xbrl_available": str(raw.get("xbrlFlag") or "") == "1",
        "pdf_available": str(raw.get("pdfFlag") or "") == "1",
    }


def fetch_edinet_filings(
    symbol: str,
    lookback_days: int = 160,
    max_docs: int = 6,
    delay_seconds: float = 0.0,
    use_cache: bool = True,
    fetch_financial_csv: bool = True,
) -> dict:
    api_key = get_edinet_api_key()
    security_code = edinet_sec_code(symbol)
    if not api_key:
        return {
            "source": "EDINET official API v2",
            "security_code": security_code,
            "error": "EDINET_API_KEY is not set in .env or environment.",
            "items": [],
            "scanned_days": 0,
        }

    today = dt.datetime.now(ZoneInfo("Asia/Tokyo")).date()
    items: list[dict] = []
    scanned_days = 0
    errors: list[str] = []
    for offset in range(lookback_days):
        day = today - dt.timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        date_value = day.isoformat()
        scanned_days += 1
        cache_path = CACHE_DIR / f"{date_value}.json"
        was_cached = cache_path.exists()
        try:
            payload = fetch_edinet_documents_for_date(date_value, api_key, use_cache)
        except Exception as exc:
            errors.append(f"{date_value}: {exc}")
            continue
        for raw in payload.get("results", []) or []:
            sec_code = str(raw.get("secCode") or "")
            if sec_code == security_code or sec_code.startswith(symbol_to_security_code(symbol)):
                items.append(simplify_edinet_doc(raw))
        if delay_seconds > 0 and not was_cached:
            time.sleep(delay_seconds)

    items.sort(key=lambda item: item.get("submit_datetime", ""), reverse=True)
    financial_items = [item for item in items if item.get("category") == "financial"]
    financial_snapshot = {}
    if fetch_financial_csv:
        financial_snapshot = fetch_edinet_financial_snapshot(financial_items, api_key, use_cache)
    return {
        "source": "EDINET official API v2",
        "security_code": security_code,
        "safe_url_example": safe_edinet_documents_url(today.isoformat()),
        "items": items[:max_docs],
        "financial_items": financial_items[:max_docs],
        "financial_snapshot": financial_snapshot,
        "scanned_days": scanned_days,
        "lookback_days": lookback_days,
        "errors": errors[:3],
    }


def value_at(values: list, index: int):
    if index >= len(values):
        return None
    value = values[index]
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def simple_ma(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return sum(values[-window:]) / window


def pct_change(start: float, end: float) -> float:
    if start == 0:
        return 0.0
    return (end / start - 1) * 100


def daily_returns(values: list[float]) -> list[float]:
    return [(values[i] / values[i - 1] - 1) for i in range(1, len(values)) if values[i - 1] != 0]


def rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    changes = [values[i] - values[i - 1] for i in range(len(values) - period, len(values))]
    gains = [max(change, 0) for change in changes]
    losses = [abs(min(change, 0)) for change in changes]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def max_drawdown(values: list[float]) -> float:
    peak = values[0]
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak:
            worst = min(worst, value / peak - 1)
    return worst * 100


def annualized_volatility(values: list[float]) -> float:
    returns = daily_returns(values)
    if len(returns) < 2:
        return 0.0
    return statistics.stdev(returns) * math.sqrt(252) * 100


def clamp_int(value: float, low: int = 0, high: int = 100) -> int:
    return int(round(max(low, min(high, value))))


def analyze_prices(chart: dict) -> dict:
    rows = chart["rows"]
    closes = [row["close"] for row in rows]
    volumes = [float(row.get("volume") or 0) for row in rows]
    latest = closes[-1]
    previous = closes[-2]
    ma20 = simple_ma(closes, 20)
    ma50 = simple_ma(closes, 50)
    ma100 = simple_ma(closes, 100)
    ma200 = simple_ma(closes, 200)
    latest_rsi = rsi(closes)
    vol = annualized_volatility(closes[-120:])
    drawdown = max_drawdown(closes[-120:])
    ret_1m = pct_change(closes[-22], latest) if len(closes) >= 22 else 0
    ret_3m = pct_change(closes[-63], latest) if len(closes) >= 63 else 0
    ret_6m = pct_change(closes[-126], latest) if len(closes) >= 126 else pct_change(closes[0], latest)
    avg_volume_20 = sum(volumes[-20:]) / min(20, len(volumes))

    technical = 50
    if ma20 and latest > ma20:
        technical += 8
    if ma50 and latest > ma50:
        technical += 10
    if ma20 and ma50 and ma20 > ma50:
        technical += 8
    if ma50 and ma100 and ma50 > ma100:
        technical += 5
    if ret_3m > 8:
        technical += 8
    elif ret_3m > 0:
        technical += 4
    else:
        technical -= 6
    if latest_rsi is not None:
        if 45 <= latest_rsi <= 70:
            technical += 7
        elif latest_rsi > 78:
            technical -= 8
        elif latest_rsi < 35:
            technical -= 5

    risk = 74
    if vol > 45:
        risk -= 18
    elif vol > 32:
        risk -= 10
    elif vol < 20:
        risk += 5
    if drawdown < -25:
        risk -= 14
    elif drawdown < -15:
        risk -= 7
    if avg_volume_20 < 100_000:
        risk -= 12
    elif avg_volume_20 > 1_000_000:
        risk += 4

    fundamental = 58
    sentiment = 56
    thesis = round((technical * 0.45) + (risk * 0.25) + (fundamental * 0.2) + (sentiment * 0.1))
    scores = {
        "technical": clamp_int(technical),
        "fundamental": clamp_int(fundamental),
        "sentiment": clamp_int(sentiment),
        "risk": clamp_int(risk),
        "thesis": clamp_int(thesis),
    }

    stop = min(latest * 0.92, ma50 * 0.98 if ma50 else latest * 0.92)
    entry_low = latest * 0.97
    entry_high = latest * 1.01
    target = max(max(closes[-63:]), latest * 1.08)
    return {
        "latest": latest,
        "previous": previous,
        "change_pct": pct_change(previous, latest),
        "ma20": ma20,
        "ma50": ma50,
        "ma100": ma100,
        "ma200": ma200,
        "rsi": latest_rsi,
        "volatility": vol,
        "drawdown": drawdown,
        "ret_1m": ret_1m,
        "ret_3m": ret_3m,
        "ret_6m": ret_6m,
        "avg_volume_20": avg_volume_20,
        "scores": scores,
        "levels": {
            "entry": f"{entry_low:,.0f}-{entry_high:,.0f}円",
            "target": f"{target:,.0f}円",
            "stop": f"{stop:,.0f}円",
        },
    }


def apply_tdnet_signal(metrics: dict, tdnet: dict) -> None:
    items = tdnet.get("items") or []
    if not items:
        return
    positive_keywords = ["上方修正", "増配", "自己株式取得", "自社株買", "公開買付け", "株式分割"]
    negative_keywords = ["下方修正", "減配", "赤字", "損失", "不適切", "訂正", "訴訟", "不正"]
    score_delta = 0
    titles = [str(item.get("title", "")) for item in items[:8]]
    for title in titles:
        if any(keyword in title for keyword in positive_keywords):
            score_delta += 3
        if any(keyword in title for keyword in negative_keywords):
            score_delta -= 4
    metrics["scores"]["sentiment"] = clamp_int(metrics["scores"]["sentiment"] + score_delta)
    metrics["scores"]["thesis"] = clamp_int(
        round(
            metrics["scores"]["technical"] * 0.45
            + metrics["scores"]["risk"] * 0.25
            + metrics["scores"]["fundamental"] * 0.2
            + metrics["scores"]["sentiment"] * 0.1
        )
    )


def apply_edinet_signal(metrics: dict, edinet: dict) -> None:
    items = edinet.get("items") or []
    financial_items = edinet.get("financial_items") or []
    financial_snapshot = edinet.get("financial_snapshot") or {}
    if not items and not financial_items and not financial_snapshot:
        return
    candidates = financial_items or items
    has_recent_annual = any("有価証券報告書" in item.get("doc_description", "") for item in candidates)
    has_recent_quarter_or_half = any(
        ("半期報告書" in item.get("doc_description", ""))
        or ("四半期報告書" in item.get("doc_description", ""))
        for item in candidates
    )
    delta = 0
    if has_recent_annual:
        delta += 3
    if has_recent_quarter_or_half:
        delta += 2
    snapshot_metrics = financial_snapshot.get("metrics") or {}
    if snapshot_metrics:
        delta += 1
    revenue_growth = snapshot_metrics.get("revenue", {}).get("change_pct")
    net_income_growth = snapshot_metrics.get("net_income", {}).get("change_pct")
    operating_margin = snapshot_metrics.get("operating_margin", {}).get("current", {}).get("value")
    equity_ratio = (
        snapshot_metrics.get("calculated_equity_ratio", {}).get("current", {}).get("value")
        or snapshot_metrics.get("equity_ratio", {}).get("current", {}).get("value")
    )
    if equity_ratio is not None and abs(equity_ratio) <= 1:
        equity_ratio *= 100
    if revenue_growth is not None:
        delta += 2 if revenue_growth > 3 else -2 if revenue_growth < -5 else 0
    if net_income_growth is not None:
        delta += 2 if net_income_growth > 5 else -2 if net_income_growth < -10 else 0
    if operating_margin is not None:
        delta += 2 if operating_margin > 8 else -1 if operating_margin < 3 else 0
    if equity_ratio is not None:
        delta += 2 if equity_ratio > 35 else -2 if equity_ratio < 20 else 0
    metrics["scores"]["fundamental"] = clamp_int(metrics["scores"]["fundamental"] + delta)
    metrics["scores"]["thesis"] = clamp_int(
        round(
            metrics["scores"]["technical"] * 0.45
            + metrics["scores"]["risk"] * 0.25
            + metrics["scores"]["fundamental"] * 0.2
            + metrics["scores"]["sentiment"] * 0.1
        )
    )


def weighted_score(scores: dict[str, int]) -> int:
    return round(sum(scores[key] * WEIGHTS[key] for key in WEIGHTS))


def grade(score: int) -> tuple[str, str]:
    if score >= 85:
        return "A+", "強い買い候補"
    if score >= 70:
        return "A", "買い候補"
    if score >= 55:
        return "B", "中立・様子見"
    if score >= 40:
        return "C", "注意"
    if score >= 25:
        return "D", "強い注意"
    return "F", "回避候補"


def downsample_price_history(rows: list[dict], points: int = 24) -> list[dict]:
    if len(rows) <= points:
        selected = rows
    else:
        step = (len(rows) - 1) / (points - 1)
        selected = [rows[round(i * step)] for i in range(points)]
    return [{"label": row["date"][5:], "close": round(row["close"], 2)} for row in selected]


def relative_strength(name: str, chart: dict) -> dict:
    closes = [row["close"] for row in chart["rows"]]
    lookback = min(63, len(closes) - 1)
    ret = pct_change(closes[-lookback - 1], closes[-1]) if lookback > 0 else 0
    return {"name": name, "relative_strength": clamp_int(50 + ret * 2), "return_pct": round(ret, 2)}


def build_sector_comparison(target_symbol: str, target_chart: dict, period: str, interval: str) -> list[dict]:
    rows = [relative_strength(target_symbol, target_chart)]
    for name, symbol in DEFAULT_BENCHMARKS:
        try:
            rows.append(relative_strength(name, fetch_chart(symbol, period, interval)))
        except Exception:
            continue
    return rows


def format_optional(value: float | None, suffix: str = "", digits: int = 1) -> str:
    if value is None:
        return "未取得"
    return f"{value:,.{digits}f}{suffix}"


def tdnet_internal_lines(tdnet: dict) -> list[str]:
    if tdnet.get("error"):
        return [f"- TDnet source error: {tdnet['error']}", f"- URL: {tdnet.get('url', '')}"]
    lines = [
        f"- Source: {tdnet.get('source', 'Yanoshin TDnet WEB-API')}",
        f"- URL: {tdnet.get('url', '')}",
        f"- Retrieved items: {len(tdnet.get('items', []))}",
    ]
    for item in tdnet.get("items", [])[:8]:
        lines.append(f"- {item.get('pubdate', '')} | {item.get('title', '')} | {item.get('document_url', '')}")
    return lines


def edinet_internal_lines(edinet: dict) -> list[str]:
    if edinet.get("error"):
        return [f"- EDINET source error: {edinet['error']}"]
    snapshot = edinet.get("financial_snapshot") or {}
    lines = [
        f"- Source: {edinet.get('source', 'EDINET official API v2')}",
        f"- Security code: {edinet.get('security_code', '')}",
        f"- Scanned business days: {edinet.get('scanned_days', 0)}",
        f"- Retrieved filings: {len(edinet.get('items', []))}",
        f"- Retrieved financial filings: {len(edinet.get('financial_items', []))}",
    ]
    if snapshot.get("metrics"):
        lines.append(
            f"- Financial CSV snapshot: {snapshot.get('source_doc_id', '')} | "
            f"rows={snapshot.get('row_count', 0)} | metrics={snapshot.get('metric_count', 0)}"
        )
    elif snapshot.get("error"):
        lines.append(f"- Financial CSV snapshot warning: {snapshot.get('error', '')}")
    for item in edinet.get("financial_items", [])[:8]:
        lines.append(
            f"- Financial: {item.get('submit_datetime', '')} | {item.get('doc_description', '')} | "
            f"{item.get('edinet_code', '')} | {item.get('doc_id', '')}"
        )
    for item in edinet.get("items", [])[:8]:
        lines.append(
            f"- {item.get('submit_datetime', '')} | {item.get('doc_description', '')} | "
            f"{item.get('edinet_code', '')} | {item.get('doc_id', '')}"
        )
    for error in edinet.get("errors", [])[:3]:
        lines.append(f"- Warning: {error}")
    return lines


def build_internal_markdown(symbol: str, chart: dict, metrics: dict, source_time: str, tdnet: dict, edinet: dict) -> str:
    scores = metrics["scores"]
    tdnet_lines = "\n".join(tdnet_internal_lines(tdnet))
    edinet_lines = "\n".join(edinet_internal_lines(edinet))
    return f"""# Internal Live Japanese Equity Research Packet: {symbol}

> Internal working document. English only. User-facing reports are Japanese.

## Objective
- Ticker: {symbol}
- Market: JP
- Currency: JPY
- Data timestamp: {source_time}
- Purpose: Generate a live-data price/technical report for a Japanese equity.

## Data Sources
- Yahoo Finance chart API: {chart['url']}
- Yanoshin TDnet WEB-API: {tdnet.get('url', 'not requested')}
- EDINET official API v2: {edinet.get('safe_url_example', 'not requested')}
- Scope: daily OHLCV price data, unofficial TDnet disclosure index, official EDINET filing metadata, and first available EDINET CSV financial snapshot.

## Technical Agent
- Raw score: {scores['technical']}/100
- Latest close: {metrics['latest']:,.0f}
- 1M return: {metrics['ret_1m']:.2f}%
- 3M return: {metrics['ret_3m']:.2f}%
- RSI(14): {format_optional(metrics['rsi'])}
- MA20: {format_optional(metrics['ma20'], digits=0)}
- MA50: {format_optional(metrics['ma50'], digits=0)}

## Fundamental Agent
- Raw score: {scores['fundamental']}/100
- Current implementation uses price data, EDINET filing metadata, and EDINET CSV financial snapshot metrics when available.

## EDINET Filing Agent
{edinet_lines}

## Sentiment Agent
- Raw score: {scores['sentiment']}/100
- Current implementation adjusts a neutral placeholder with simple TDnet title keyword signals.

## TDnet Disclosure Agent
{tdnet_lines}

## Risk Agent
- Raw score: {scores['risk']}/100
- Annualized volatility estimate: {metrics['volatility']:.2f}%
- 120-session max drawdown estimate: {metrics['drawdown']:.2f}%
- 20-session average volume: {metrics['avg_volume_20']:,.0f}

## Thesis Agent
- Raw score: {scores['thesis']}/100
- Thesis combines current trend quality, risk profile, and neutral fundamental/sentiment placeholders.

## Composite Score
- Weighted score: {weighted_score(scores)}/100
- Formula: technical 25%, fundamental 25%, sentiment 20%, risk 15%, thesis 15%.
"""


def tdnet_report_section(tdnet: dict) -> str:
    if tdnet.get("error"):
        return f"""## TDnet適時開示

- Yanoshin TDnet WEB-APIから適時開示を取得しようとしましたが、取得に失敗しました。
- エラー: {tdnet['error']}
- 参照URL: {tdnet.get('url', '')}
"""
    items = tdnet.get("items", [])
    if not items:
        return f"""## TDnet適時開示

- Yanoshin TDnet WEB-APIで直近開示を確認しましたが、この条件では開示項目が見つかりませんでした。
- 参照URL: {tdnet.get('url', '')}
"""
    lines = [
        "## TDnet適時開示",
        "",
        f"- 取得元: {tdnet.get('source', 'Yanoshin TDnet WEB-API')}（非公式API）",
        f"- 参照URL: {tdnet.get('url', '')}",
        f"- 取得件数: {len(items)}件",
        "",
        "| 日時 | タイトル | PDF |",
        "| --- | --- | --- |",
    ]
    for item in items[:8]:
        title = str(item.get("title", "")).replace("|", "｜")
        url = item.get("document_url") or ""
        pdf_label = "PDF" if url else "-"
        lines.append(f"| {item.get('pubdate', '')} | {title} | {pdf_label} |")
    lines.extend(
        [
            "",
            "- 注意: Yanoshin TDnet WEB-APIは非公式のインデックス情報です。最終確認はTDnetまたは開示元PDFで行ってください。",
        ]
    )
    return "\n".join(lines)


def format_financial_value(metric_key: str, item: dict | None) -> str:
    if not item:
        return "-"
    value = item.get("value")
    if value is None:
        return "-"
    if metric_key in {"eps"}:
        return f"{value:,.2f}円"
    if metric_key in {"equity_ratio", "operating_margin", "net_margin", "calculated_equity_ratio"}:
        ratio_value = value * 100 if abs(value) <= 1 else value
        return f"{ratio_value:,.1f}%"
    if abs(value) >= 1_000_000_000_000:
        return f"{value / 1_000_000_000_000:,.2f}兆円"
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:,.1f}億円"
    return f"{value:,.0f}円"


def financial_snapshot_report_section(snapshot: dict) -> list[str]:
    if not snapshot:
        return []
    if snapshot.get("error"):
        return [
            "### EDINET CSV財務サマリー",
            "",
            f"- CSV財務数値の取得は未完了です: {snapshot.get('error', '')}",
            "",
        ]
    metrics = snapshot.get("metrics") or {}
    if not metrics:
        return []
    lines = [
        "### EDINET CSV財務サマリー",
        "",
        f"- 対象書類: {snapshot.get('source_description', '')}",
        f"- 提出日時: {snapshot.get('submit_datetime', '')}",
        f"- docID: {snapshot.get('source_doc_id', '')}",
        f"- 読み取り行数: {snapshot.get('row_count', 0):,}行",
        "",
        "| 指標 | 当期/当中間 | 前年同期/前期 | 変化率 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key in [
        "revenue",
        "operating_profit",
        "profit_before_tax",
        "net_income",
        "operating_cf",
        "total_assets",
        "equity",
        "cash",
        "eps",
        "operating_margin",
        "net_margin",
        "calculated_equity_ratio",
    ]:
        metric = metrics.get(key)
        if not metric:
            continue
        change = metric.get("change_pct")
        change_text = "-" if change is None else f"{change:+.1f}%"
        lines.append(
            f"| {metric.get('label', key)} | {format_financial_value(key, metric.get('current'))} | "
            f"{format_financial_value(key, metric.get('prior'))} | {change_text} |"
        )
    lines.extend(
        [
            "",
            "- 注意: EDINET CSVから抽出した主要項目です。会計基準や企業独自タグにより、完全な財務モデリングには追加検証が必要です。",
            "",
        ]
    )
    return lines


def edinet_report_section(edinet: dict) -> str:
    if edinet.get("error"):
        return f"""## EDINET提出書類

- EDINET公式APIから提出書類を取得しようとしましたが、取得できませんでした。
- 理由: {edinet['error']}
- `.env` の `EDINET_API_KEY` を確認してください。
"""
    items = edinet.get("items", [])
    financial_items = edinet.get("financial_items", [])
    if not items:
        return f"""## EDINET提出書類

- EDINET公式APIで直近提出書類を検索しましたが、この条件では対象銘柄の書類が見つかりませんでした。
- 検索対象証券コード: {edinet.get('security_code', '')}
- スキャン営業日数: {edinet.get('scanned_days', 0)}日
- 必要に応じて `--edinet-lookback-days` を増やしてください。
"""
    lines = [
        "## EDINET提出書類",
        "",
        "- 取得元: EDINET公式API v2",
        f"- 検索対象証券コード: {edinet.get('security_code', '')}",
        f"- スキャン営業日数: {edinet.get('scanned_days', 0)}日",
        f"- 取得件数: {len(items)}件",
        f"- 財務系書類: {len(financial_items)}件",
        "",
    ]
    if financial_items:
        lines.extend(
            [
                "### 財務系提出書類",
                "",
                "| 提出日時 | 書類 | EDINETコード | docID | CSV | XBRL | PDF |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in financial_items[:6]:
            description = str(item.get("doc_description", "")).replace("|", "｜")
            lines.append(
                f"| {item.get('submit_datetime', '')} | {description} | {item.get('edinet_code', '')} | "
                f"{item.get('doc_id', '')} | {'有' if item.get('csv_available') else '-'} | "
                f"{'有' if item.get('xbrl_available') else '-'} | {'有' if item.get('pdf_available') else '-'} |"
            )
        lines.append("")
        lines.extend(financial_snapshot_report_section(edinet.get("financial_snapshot") or {}))
    else:
        lines.extend(
            [
                "- この検索期間では有価証券報告書・半期報告書・四半期報告書は見つかりませんでした。",
                "- 必要に応じて `--edinet-lookback-days` を増やしてください。",
                "",
            ]
        )
    lines.extend(
        [
            "### 直近提出書類",
            "",
        "| 提出日時 | 書類 | EDINETコード | docID | CSV | XBRL | PDF |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in items[:8]:
        description = str(item.get("doc_description", "")).replace("|", "｜")
        lines.append(
            f"| {item.get('submit_datetime', '')} | {description} | {item.get('edinet_code', '')} | "
            f"{item.get('doc_id', '')} | {'有' if item.get('csv_available') else '-'} | "
            f"{'有' if item.get('xbrl_available') else '-'} | {'有' if item.get('pdf_available') else '-'} |"
        )
    lines.extend(
        [
            "",
            "- 注意: EDINET提出書類メタデータと、取得可能な場合はCSV主要財務指標を表示しています。全文PDF・詳細XBRLタグの網羅抽出は次の実装ステップです。",
        ]
    )
    return "\n".join(lines)


def build_japanese_report(
    symbol: str,
    chart: dict,
    metrics: dict,
    sector_rows: list[dict],
    source_time: str,
    tdnet: dict,
    edinet: dict,
) -> str:
    scores = metrics["scores"]
    composite = weighted_score(scores)
    grade_value, signal = grade(composite)
    levels = metrics["levels"]
    chart_data = {
        "scores": scores,
        "levels": levels,
        "market": "JP",
        "currency": "JPY",
        "price_history": downsample_price_history(chart["rows"]),
        "sector_comparison": sector_rows,
    }
    chart_comment = json.dumps(chart_data, ensure_ascii=False, separators=(",", ":"))
    latest_date = chart["rows"][-1]["date"]
    company = chart.get("meta", {}).get("longName") or chart.get("meta", {}).get("shortName") or symbol
    return f"""# 実データ分析レポート: {symbol}

<!-- chart-data: {chart_comment} -->

> このレポートはYahoo Financeの公開チャートデータを使った自動生成レポートです。教育・研究目的であり、投資助言、売買推奨、利益保証ではありません。

## エグゼクティブサマリー

{company}（{symbol}）の実データ分析では、総合スコアは **{composite}/100（{grade_value}）**、リサーチ上の姿勢は **{signal}** です。対象市場は **JP**、通貨は **JPY** です。最新終値は **{metrics['latest']:,.0f}円**（日付: {latest_date}）で、前日比は **{metrics['change_pct']:.2f}%** です。

## スコアカード

| 項目 | スコア | ウェイト | 読み方 |
| --- | ---: | ---: | --- |
| テクニカル | {scores['technical']} | 25% | 価格推移、移動平均、RSIを反映 |
| ファンダメンタル | {scores['fundamental']} | 25% | 現段階では価格データのみの中立値 |
| センチメント | {scores['sentiment']} | 20% | 現段階ではニュース未取得の中立値 |
| リスク | {scores['risk']} | 15% | ボラティリティ、ドローダウン、流動性を反映 |
| 投資仮説 | {scores['thesis']} | 15% | テクニカルとリスクを中心に暫定統合 |

## データ概要

- データ取得日時: {source_time}
- データソース: Yahoo Finance chart API
- 分析対象期間: {chart['rows'][0]['date']} から {latest_date}
- 最新終値: **{metrics['latest']:,.0f}円**
- 20日平均出来高: **{metrics['avg_volume_20']:,.0f}株**
- 1か月リターン: **{metrics['ret_1m']:.2f}%**
- 3か月リターン: **{metrics['ret_3m']:.2f}%**
- 6か月リターン: **{metrics['ret_6m']:.2f}%**

## テクニカル分析

- 20日移動平均: **{format_optional(metrics['ma20'], '円', 0)}**
- 50日移動平均: **{format_optional(metrics['ma50'], '円', 0)}**
- 100日移動平均: **{format_optional(metrics['ma100'], '円', 0)}**
- RSI(14): **{format_optional(metrics['rsi'])}**
- 円建ての価格帯として、エントリー候補は **{levels['entry']}**、上値目標は **{levels['target']}**、損切り・無効化目安は **{levels['stop']}** です。
- 価格が50日移動平均を明確に割り込み、出来高を伴って下落する場合は、短期の見方を弱めます。

## 日本株固有の確認ポイント

- 銘柄コードは **{symbol}** として扱います。`7203` のような4桁入力は内部で `{symbol}` 形式に正規化します。
- 売買単位は通常100株単位ですが、実際の注文前には証券会社またはJPX/TSE情報で確認してください。
- TOPIX、日経平均、同業種指数、海外投資家フローの影響を確認します。
- 輸出・海外売上比率が高い企業では、USD/JPYなど為替感応度を確認します。
- TDnet、EDINET、EDINET CSV主要財務指標は統合済みです。次段階では会社IR個別ページ、ニュース、決算短信PDF/XBRL、EDINET全文XBRLの網羅抽出を追加します。

{tdnet_report_section(tdnet)}

{edinet_report_section(edinet)}

## ファンダメンタル分析

- このライブ版では、EDINET公式APIから提出書類メタデータを確認し、CSVが取得できる財務系書類では主要財務指標も抽出してファンダメンタル確認材料として反映しています。
- 財務諸表CSV/XBRLの詳細抽出はまだ未統合です。
- 実運用レベルでは、売上成長、営業利益率、ROE、自己資本比率、ガイダンス、配当、自社株買い、EDINET提出資料の本文と数値を確認します。

## センチメント分析

- このライブ版では、Yanoshin TDnet WEB-APIの開示タイトルを簡易的に確認し、ポジティブ・ネガティブなキーワードをセンチメントへ小さく反映しています。
- ニュース、アナリスト評価、開示PDF本文の精読はまだ未統合です。
- 今後は直近開示、決算説明資料、ニュースフロー、開示PDF本文を加えてセンチメントを更新します。

## リスク分析

- 年率換算ボラティリティ推定: **{metrics['volatility']:.2f}%**
- 120営業日ベースの最大ドローダウン推定: **{metrics['drawdown']:.2f}%**
- 流動性、決算ギャップ、指数全体の調整、為替変動が主な確認リスクです。
- ストップ水準は研究上の目安であり、実際の約定を保証しません。

## 投資仮説

- 強気シナリオ: 価格が主要移動平均を維持し、出来高を伴って上値目標へ向かう。
- 基本シナリオ: 指数や為替を確認しながら、エントリー候補レンジ周辺で押し目の質を見る。
- 弱気シナリオ: 無効化水準を下回り、指数全体も弱い場合は様子見を優先する。

## 確認すべきこと

1. 現在価格、出来高、移動平均、RSIを再確認する。
2. 会社IR、TDnet、EDINET、決算短信を確認する。
3. 決算日、配当落ち、株式分割、自己株買い、業績修正の有無を確認する。
4. この自動レポートだけで実売買判断をしない。

## 免責事項

本資料は教育・研究目的の自動生成レポートであり、投資助言、売買推奨、利益保証ではありません。実際の投資判断は、最新データを確認し、必要に応じて登録された専門家へ相談してください。
"""


def now_jst() -> str:
    return dt.datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M:%S JST")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch live Japanese equity price data and generate Markdown/PDF reports.")
    parser.add_argument("ticker", help="Japanese stock code, e.g. 7203 or 7203.T")
    parser.add_argument("--period", default="1y", help="Yahoo chart range, e.g. 6mo, 1y, 2y")
    parser.add_argument("--interval", default="1d", help="Yahoo chart interval, e.g. 1d, 1wk")
    parser.add_argument("--tdnet-limit", type=int, default=8, help="Number of Yanoshin TDnet disclosure items to fetch")
    parser.add_argument("--tdnet-xbrl-only", action="store_true", help="Fetch only TDnet disclosures that have XBRL data")
    parser.add_argument("--no-tdnet", action="store_true", help="Skip Yanoshin TDnet disclosure lookup")
    parser.add_argument("--no-edinet", action="store_true", help="Skip EDINET official API filing lookup")
    parser.add_argument("--edinet-lookback-days", type=int, default=160, help="Calendar days to scan backward for EDINET filings")
    parser.add_argument("--edinet-max-docs", type=int, default=6, help="Maximum EDINET filings to include")
    parser.add_argument("--edinet-delay", type=float, default=0.0, help="Optional delay between uncached EDINET requests")
    parser.add_argument("--no-edinet-csv", action="store_true", help="Skip EDINET type=5 CSV financial snapshot extraction")
    parser.add_argument("--no-cache", action="store_true", help="Disable EDINET daily response cache")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "reports" / "live")
    parser.add_argument("--no-pdf", action="store_true", help="Only write Markdown files")
    args = parser.parse_args(argv)

    symbol = normalize_jp_symbol(args.ticker)
    source_time = now_jst()
    chart = fetch_chart(symbol, args.period, args.interval)
    metrics = analyze_prices(chart)
    tdnet = {"source": "Yanoshin TDnet WEB-API", "items": [], "url": "", "skipped": True}
    if not args.no_tdnet:
        tdnet = fetch_tdnet_yanoshin(symbol, args.tdnet_limit, args.tdnet_xbrl_only)
        apply_tdnet_signal(metrics, tdnet)
    edinet = {"source": "EDINET official API v2", "items": [], "skipped": True}
    if not args.no_edinet:
        edinet = fetch_edinet_filings(
            symbol,
            lookback_days=args.edinet_lookback_days,
            max_docs=args.edinet_max_docs,
            delay_seconds=args.edinet_delay,
            use_cache=not args.no_cache,
            fetch_financial_csv=not args.no_edinet_csv,
        )
        apply_edinet_signal(metrics, edinet)
    sector_rows = build_sector_comparison(symbol, chart, args.period, args.interval)

    out_dir = args.out_dir
    internal_dir = out_dir / "internal"
    internal_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    internal_md = internal_dir / f"TRADE-ANALYSIS-{symbol}.live.internal.en.md"
    japanese_md = out_dir / f"TRADE-ANALYSIS-{symbol}.live.ja.md"
    japanese_pdf = out_dir / f"TRADE-ANALYSIS-{symbol}.live.ja.pdf"

    internal_md.write_text(build_internal_markdown(symbol, chart, metrics, source_time, tdnet, edinet), encoding="utf-8")
    japanese_md.write_text(build_japanese_report(symbol, chart, metrics, sector_rows, source_time, tdnet, edinet), encoding="utf-8")

    print(f"Wrote {internal_md}")
    print(f"Wrote {japanese_md}")
    if not args.no_pdf:
        renderer = load_renderer()
        renderer.render(japanese_md, japanese_pdf)
        print(f"Wrote {japanese_pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
