#!/usr/bin/env python3
"""Generate a deterministic sample report for the Codex Trade Analyst JA workflow."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RENDERER_PATH = ROOT / "skills" / "codex-trade-analyst-ja" / "scripts" / "render_trade_report.py"
SAMPLE_PATH = ROOT / "examples" / "sample_research_packet.json"


def load_renderer():
    spec = importlib.util.spec_from_file_location("render_trade_report", RENDERER_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load renderer from {RENDERER_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def weighted_score(scores: dict[str, int], weights: dict[str, float]) -> int:
    return round(sum(scores[name] * weights[name] for name in weights))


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


def build_internal_markdown(packet: dict) -> str:
    scores = packet["scores"]
    weights = packet["weights"]
    composite = weighted_score(scores, weights)
    market = packet.get("market", "US")
    currency = packet.get("currency", "USD")
    lines = [
        f"# Internal Multi-Agent Research Packet: {packet['ticker']}",
        "",
        "> Internal working document. English only. This fixture is illustrative and not live market data.",
        "",
        "## Objective",
        f"- Ticker: {packet['ticker']}",
        f"- Company: {packet['company']}",
        f"- Market: {market}",
        f"- Currency: {currency}",
        f"- Horizon: {packet['horizon']}",
        f"- As of: {packet['as_of']}",
        "- Purpose: Demonstrate the Codex Japanese multi-agent analysis workflow.",
        "",
        "## Data Sources",
        f"- Fixture: {packet.get('fixture_name', 'examples/sample_research_packet.json')}",
        "- Status: illustrative; not verified against live market data.",
        "",
    ]
    for key, title in [
        ("technical", "Technical Agent"),
        ("fundamental", "Fundamental Agent"),
        ("sentiment", "Sentiment Agent"),
        ("risk", "Risk Agent"),
        ("thesis", "Thesis Agent"),
    ]:
        lines.extend([f"## {title}", f"- Raw score: {scores[key]}/100", f"- Weight: {weights[key] * 100:.0f}%", ""])
        for item in packet["agent_findings"][key]:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(
        [
            "## Composite Score",
            f"- Weighted score: {composite}/100",
            "- Formula: technical 25%, fundamental 25%, sentiment 20%, risk 15%, thesis 15%.",
            "",
            "## Open Questions",
            "- Replace this fixture with current market data before using the framework for real research.",
            "- Verify price, news, earnings, options, and macro context from current sources.",
        ]
    )
    return "\n".join(lines) + "\n"


def build_japanese_report(packet: dict) -> str:
    scores = packet["scores"]
    weights = packet["weights"]
    composite = weighted_score(scores, weights)
    grade_value, signal = grade(composite)
    levels = packet["levels"]
    market = packet.get("market", "US")
    currency = packet.get("currency", "USD")
    is_japan = market.upper() == "JP" or packet["ticker"].endswith(".T")
    level_label = "円建ての価格帯" if is_japan else "価格帯"
    jp_section = ""
    if is_japan:
        jp_section = f"""
## 日本株固有の確認ポイント

- 銘柄コードは **{packet['ticker']}**、市場区分は **{packet.get('segment', '未確認')}** として扱うサンプルです。
- 売買単位は **{packet.get('trading_unit', '通常100株単位。要確認')}** です。1単元の概算投資額は株価 × 単元株数で確認します。
- TOPIX、日経平均、同業種指数、海外投資家フローの影響を確認します。
- 輸出・海外売上比率が高い企業では、USD/JPYなど為替感応度を必ず確認します。
- 最新分析では、会社IR、TDnet、EDINET、JPX/TSE、現在株価と出来高を確認します。
"""
    chart_data = {
        "scores": scores,
        "levels": levels,
        "market": market,
        "currency": currency,
        "price_history": packet.get("chart_data", {}).get("price_history", []),
        "sector_comparison": packet.get("chart_data", {}).get("sector_comparison", []),
    }
    chart_comment = json.dumps(chart_data, ensure_ascii=False, separators=(",", ":"))
    return f"""# トレード分析レポート: {packet['ticker']}（デモ）

<!-- chart-data: {chart_comment} -->

> このレポートは動作確認用のサンプルです。数値はライブ市場データではありません。教育・研究目的であり、投資助言ではありません。

## エグゼクティブサマリー

{packet['company']} のサンプル分析では、総合スコアは **{composite}/100（{grade_value}）**、リサーチ上の姿勢は **{signal}** です。対象市場は **{market}**、通貨は **{currency}** です。事業品質と投資仮説は相対的に強めですが、短期の材料織り込み、バリュエーション、イベント前後の価格変動には注意が必要です。

## スコアカード

| 項目 | スコア | ウェイト | 読み方 |
| --- | ---: | ---: | --- |
| テクニカル | {scores['technical']} | {weights['technical'] * 100:.0f}% | トレンドと押し目の質を確認 |
| ファンダメンタル | {scores['fundamental']} | {weights['fundamental'] * 100:.0f}% | 収益性と競争優位は良好 |
| センチメント | {scores['sentiment']} | {weights['sentiment'] * 100:.0f}% | 材料は前向きだが一部織り込み済み |
| リスク | {scores['risk']} | {weights['risk'] * 100:.0f}% | 下落時の管理が必要 |
| 投資仮説 | {scores['thesis']} | {weights['thesis'] * 100:.0f}% | 条件付きで成立 |

## テクニカル分析

- 価格は主要移動平均を上回る想定で、トレンドはやや強気です。
- {level_label}として、エントリー候補は **{levels['entry']}**、上値目標は **{levels['target']}**、損切り・無効化目安は **{levels['stop']}** です。
- ただし、出来高を伴わない上昇や決算前の急変には注意が必要です。

{jp_section}

## ファンダメンタル分析

- ブランド、エコシステム、サービス収益の継続性はプラス材料です。
- 高い収益性は評価できますが、成長率の鈍化やバリュエーションの高さは慎重に見る必要があります。
- 次回決算、ガイダンス、主要製品サイクルが評価の更新ポイントです。

## センチメント分析

- 市場の関心はおおむね前向きですが、好材料がすでに価格へ織り込まれている可能性があります。
- アナリスト評価やニュースフローは、実データで再確認する必要があります。

## リスク分析

- 想定リスクリワードは **{packet['risk_reward']}** です。
- ポジションサイズ例はポートフォリオの **{packet['position_example']}** 程度までに抑える研究例です。実際の配分は個人の状況で大きく変わります。
- 決算ギャップ、指数全体の調整、規制・為替・サプライチェーンの変化が主なリスクです。

## 投資仮説

- 強気シナリオ: サービス収益と製品更新サイクルが評価され、目標レンジへ向かう。
- 基本シナリオ: 材料確認待ちでレンジ推移し、押し目の質を確認する展開。
- 弱気シナリオ: 成長鈍化や市場全体のリスクオフで無効化水準を下回る。

## 確認すべきこと

1. 現在価格、出来高、移動平均、RSIを最新データで確認する。
2. 直近決算、会社ガイダンス、主要ニュースを確認する。
3. エントリー前に損失許容額と無効化条件を明確にする。
4. このサンプルを実売買判断にそのまま使わない。

## 免責事項

本資料は教育・研究目的のサンプルであり、投資助言、売買推奨、利益保証ではありません。実際の投資判断は、最新データを確認し、必要に応じて登録された専門家へ相談してください。
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate sample internal English and user-facing Japanese trade reports.")
    parser.add_argument("--input", type=Path, default=SAMPLE_PATH)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "reports")
    args = parser.parse_args(argv)

    packet = json.loads(args.input.read_text(encoding="utf-8"))
    out_dir = args.out_dir
    internal_dir = out_dir / "internal"
    internal_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    ticker = packet["ticker"]
    internal_md = internal_dir / f"TRADE-ANALYSIS-{ticker}.internal.en.md"
    japanese_md = out_dir / f"TRADE-ANALYSIS-{ticker}.ja.md"
    japanese_pdf = out_dir / f"TRADE-ANALYSIS-{ticker}.ja.pdf"

    internal_md.write_text(build_internal_markdown(packet), encoding="utf-8")
    japanese_md.write_text(build_japanese_report(packet), encoding="utf-8")

    renderer = load_renderer()
    renderer.render(japanese_md, japanese_pdf)

    print(f"Wrote {internal_md}")
    print(f"Wrote {japanese_md}")
    print(f"Wrote {japanese_pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
