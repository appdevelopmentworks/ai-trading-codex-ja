# Japanese Equity Market Guide

Use this guide when analyzing Japanese stocks.

## Normalization

- Treat four-digit codes as Japanese equities when the user context is Japan. Normalize `7203` to `7203.T` for internal data lookup when compatible with the data source.
- Keep the user-facing company name in Japanese when known.
- Use yen-denominated levels and avoid dollar notation.

## Required Checks

- Exchange and segment: Prime, Standard, Growth, ETF/REIT, or other.
- Trading unit: usually 100 shares, but verify when it matters for sizing.
- Liquidity: daily value traded, spread, and small-cap liquidity risk.
- Index context: TOPIX, Nikkei 225, sector index, and foreign-investor flow when relevant.
- Macro context: BoJ policy, JGB yields, yen direction, domestic demand, export sensitivity.
- Corporate events: earnings date, guidance revisions, dividends, buybacks, splits, shareholder benefits, TOB/M&A, governance issues.
- Disclosure sources: company IR, TDnet, EDINET, JPX/TSE.

## Reporting Conventions

- Show prices as `1,234円`, not `$1,234`.
- Explain position sizing by cash risk and trading unit. Example: "100株単位の場合、1単元の概算投資額は株価 x 100株です。"
- Mention that stop levels are research levels and execution is not guaranteed, especially around limit-up/limit-down, earnings, and low liquidity.
- For exporters, explicitly check USD/JPY sensitivity.
- For banks, insurers, real estate, and utilities, explicitly check domestic rates and policy sensitivity.
