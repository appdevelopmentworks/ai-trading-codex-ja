---
name: trade
description: Command router for the Codex Japanese multi-agent trading research organization. Use for /trade analyze, quick, technical, fundamental, sentiment, risk, thesis, report-pdf, screen, watchlist, sector, compare, options, earnings, or portfolio style requests.
---

# Trade Command Router

This router delegates to `skills/codex-trade-analyst-ja`.

Internal execution language: English Markdown.

User-facing language: Japanese.

## Commands

- `/trade analyze <ticker>`: run five-agent research and produce Japanese Markdown.
- `/trade analyze 7203.T --market JP`: run five-agent research for a Japanese stock and produce Japanese Markdown/PDF-ready output.
- `/trade quick <ticker>`: concise Japanese snapshot, no subagents unless explicitly requested.
- `/trade technical <ticker>`: technical role only.
- `/trade fundamental <ticker>`: fundamental role only.
- `/trade sentiment <ticker>`: sentiment role only.
- `/trade risk <ticker>`: risk role only.
- `/trade thesis <ticker>`: thesis role only.
- `/trade report-pdf <markdown>`: render Japanese Markdown to PDF.

All commands are research-only and must include a financial-advice disclaimer in Japanese.

For Japanese stocks, normalize four-digit codes to a Japan-aware identifier such as `7203.T` when a data source needs it, use yen levels, and consult `skills/codex-trade-analyst-ja/references/japan-market.md`.
