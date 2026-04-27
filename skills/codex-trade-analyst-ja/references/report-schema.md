# Internal Report Schema

All internal artifacts are written in English Markdown. User-facing artifacts are written in Japanese.

## Agent Output

Each agent returns:

```markdown
# <Agent Name> Agent Report: <Ticker>

## Scope
- Ticker:
- Market:
- Time horizon:
- Objective:
- Data timestamp:

## Evidence
- Source:
- Observation:
- Confidence:

## Analysis
- Finding:
- Why it matters:
- Counterpoint:

## Score
- Raw score: <0-100>
- Confidence: <Low|Medium|High>
- Rationale:

## Risks And Invalidations
- Risk:
- Invalidation trigger:

## Handoff Notes
- What the synthesis agent should use:
- What remains uncertain:
```

## Composite Score

Default weights:

| Dimension | Weight |
| --- | ---: |
| Technical Strength | 25% |
| Fundamental Quality | 25% |
| Sentiment And Momentum | 20% |
| Risk Profile | 15% |
| Thesis Conviction | 15% |

Grade map:

| Score | Grade | User-facing signal |
| ---: | --- | --- |
| 85-100 | A+ | 強い買い候補 |
| 70-84 | A | 買い候補 |
| 55-69 | B | 中立・様子見 |
| 40-54 | C | 注意 |
| 25-39 | D | 強い注意 |
| 0-24 | F | 回避候補 |

Use signal language as research posture, not financial advice.

## Japanese User Report Requirements

The Japanese report must include:

- Research-only disclaimer.
- Data freshness and source list.
- Composite score table.
- PDF reports must include a visual analysis summary whenever enough data is available: five-axis score radar, price chart, and sector/index comparison bars.
- Markdown used for PDF rendering must include a `<!-- chart-data: {...} -->` JSON comment with `scores`, `price_history`, and `sector_comparison` when those datasets are available.
- If chart source data is unavailable, keep the visual analysis summary section and clearly state which chart data could not be verified.
- Entry, target, stop, and invalidation levels when evidence supports them.
- Risk/reward explanation.
- Position sizing only as an example.
- Bull, base, and bear scenarios.
- Final checklist of what the user should verify independently.
