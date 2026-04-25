---
name: codex-trade-analyst-ja
description: Japanese-facing multi-agent market research workflow for Codex. Use when the user asks to analyze stocks, ETFs, sectors, options setups, portfolio risk, watchlists, or trading theses with a Codex-style multi-agent organization; produce internal working notes in English Markdown and user-facing chat, Markdown reports, and PDFs in Japanese. Educational research only; do not execute trades or present output as financial advice.
---

# Codex Trade Analyst JA

## Operating Contract

Use this skill for market research, not investment advice or trade execution. Never connect to a brokerage, place orders, manage money, or imply guaranteed returns.

Keep all internal agent prompts, scratch notes, scorecards, and synthesis packets in English Markdown. Keep all user-facing chat, final Markdown reports, PDF reports, and file names intended for the user in Japanese.

If the user asks for current prices, news, earnings, analyst ratings, macro data, or "latest" conditions, verify with current sources before scoring. Cite sources in the Japanese report. If current data access is unavailable, clearly label the report as stale or illustrative.

Support Japanese equities as first-class targets. Accept forms such as `7203`, `7203.T`, `トヨタ`, or `トヨタ自動車`; normalize listed Japanese stocks to a market-aware internal identifier such as `7203.T` when possible. Japanese-stock user reports should use yen, mention the trading unit when relevant, and account for TSE market segment, TOPIX/Nikkei context, sector rotation in Japan, BoJ/rate sensitivity, FX sensitivity, and company IR/TDnet/EDINET disclosures.

## Workflow

1. Clarify only if required. Otherwise infer a reasonable scope from the request: ticker, market, horizon, objective, and risk posture.
2. Create an English internal research packet with these sections: `Objective`, `Data Sources`, `Assumptions`, `Technical Agent`, `Fundamental Agent`, `Sentiment Agent`, `Risk Agent`, `Thesis Agent`, `Composite Score`, `Open Questions`.
3. When the active user request explicitly asks for multi-agent or parallel analysis and subagents are available, run five bounded agents in parallel. Otherwise emulate the five roles sequentially in the same thread.
4. Each agent must return English Markdown using the schema in `references/report-schema.md`.
5. Synthesize scores with the default weights: technical 25%, fundamental 25%, sentiment 20%, risk 15%, thesis 15%.
6. Convert the synthesis into a Japanese user report. Include clear uncertainty, scenario ranges, invalidation conditions, and "教育・研究目的であり投資助言ではありません".
7. Generate a polished Japanese PDF from the Japanese Markdown when requested, using `scripts/render_trade_report.py`. The renderer uses ReportLab when available and should preserve a report-style layout: cover page, score cards, price-level cards, visual analysis page, radar chart, price chart, sector comparison bars, score bars, section bands, callouts, and page footers.
8. For chart-enabled reports, embed a hidden Markdown comment with JSON in the form `<!-- chart-data: {...} -->`. Include `scores`, `price_history`, and `sector_comparison` when available. Keep the visible report text in Japanese.

For Japanese stocks, load `references/japan-market.md` before producing the final Japanese report.

For live Japanese price reports, use `scripts/run_live_jp_analysis.py`. It accepts `7203` and `7203.T`, normalizes four-digit Japanese stock codes to `.T`, fetches Yahoo Finance chart data, writes English internal Markdown, writes Japanese user Markdown, and renders the Japanese PDF.

The live script can use Yanoshin TDnet WEB-API as a no-key, unofficial substitute for TDnet disclosure index lookup. Treat it as an index and link source, not as an official JPX contract feed. Include a user-facing caveat that final confirmation should be done on TDnet or the source PDF. Use `--no-tdnet` to disable it, `--tdnet-limit` to change item count, and `--tdnet-xbrl-only` to request XBRL disclosures only.

The live script reads `EDINET_API_KEY` from the project `.env` or environment for official EDINET API v2 filing metadata and, when available, EDINET `type=5` CSV financial snapshots from the latest financial filing. Never print or write the API key to reports. Use `--no-edinet` to disable, `--no-edinet-csv` to skip CSV extraction, `--edinet-lookback-days` to scan further back, `--edinet-max-docs` to change output count, and `--edinet-delay` when respecting slower request pacing. Daily EDINET document-list responses and downloaded CSV ZIP files are cached under `.cache/edinet/`.

## Agent Roles

Use the role files in `references/agents/` as prompt material:

- `technical.md`: trend, momentum, levels, volume, market structure.
- `fundamental.md`: valuation, growth, profitability, balance sheet, moat.
- `sentiment.md`: news tone, analyst posture, positioning, social or market attention.
- `risk.md`: volatility, liquidity, drawdown, position sizing, correlation, scenario loss.
- `thesis.md`: bull case, bear case, catalysts, timing, entry/exit plan, decision memo.

Each role should be self-contained and should not assume another agent's conclusion.

## Output Rules

For Japanese chat responses, summarize the conclusion first, then provide the score table, key reasons, risks, and next steps. Avoid overly confident language.

For Japanese reports, use this order:

1. 表紙
2. エグゼクティブサマリー
3. スコアカード
4. テクニカル分析
5. ファンダメンタル分析
6. センチメント分析
7. リスク分析
8. 投資仮説
9. シナリオと無効化条件
10. 免責事項

For PDF generation:

```powershell
& "<python>" "skills/codex-trade-analyst-ja/scripts/render_trade_report.py" --input "reports/TRADE-ANALYSIS-AAPL.ja.md" --output "reports/TRADE-ANALYSIS-AAPL.ja.pdf"
```

Replace `<python>` with the bundled Python path if `python` is not on PATH.

## Safety

Never recommend an all-in allocation, margin use, uncovered short options, or immediate real-money execution. Position sizing should be framed as a research example, not a directive. Always state that the user should verify data and consult a licensed professional for personal financial advice.
