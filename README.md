# Codex日本語版 マルチエージェント分析組織

このプロジェクトは、Codexで使うための日本語向けマーケット分析ワークフローです。内部処理は英語Markdownで統一し、チャット、最終Markdown、PDFなどユーザー向け出力は日本語にします。

## 構成

- `skills/codex-trade-analyst-ja/SKILL.md`: Codex用のメインスキル
- `skills/codex-trade-analyst-ja/references/agents/`: 5つの内部エージェント定義
- `agents/`: Claude Code風の独立ロール定義
- `trade/SKILL.md`: `/trade` 風コマンドルーター
- `scripts/run_sample_analysis.py`: サンプル分析レポート生成
- `skills/codex-trade-analyst-ja/scripts/render_trade_report.py`: ReportLabで日本語Markdownから見やすいPDFを生成
- `reports/`: 生成された日本語レポートとPDF

## 使用方法

### Codexで使う

Codex Desktopでこのプロジェクトルートを開き、チャットで分析対象と出力形式を指定します。内部の分析メモは英語Markdownで作り、ユーザー向けの返答、Markdown、PDFは日本語で生成する設計です。

依頼例:

- `7203をTDnetとEDINET込みで分析して、日本語PDFを作成してください`
- `6758を実データで分析して、PDFは不要なのでMarkdownだけ生成してください`
- `7203.TのEDINET提出書類とCSV財務サマリーを含めて再生成してください`
- `8151.T 東洋テクニカをマルチエージェントで分析して、日本語PDFも作成してください`

Codexに自然文で依頼する場合も、実体としては `scripts/run_live_jp_analysis.py` とPDFレンダラーを使います。より細かく制御したい場合は、下のPowerShellコマンドを直接実行してください。

### 初回設定

EDINETを使う場合は、プロジェクトルートの `.env` にAPIキーを設定します。キーはレポートやログには出力しません。

```env
EDINET_API_KEY=your_edinet_api_key
```

ReportLabなどが不足する場合は、使用するPython環境で依存関係を入れます。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -m pip install -r requirements.txt
```

### 最短コマンド

7203を実データで分析して日本語MarkdownとPDFを生成します。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "7203" --tdnet-limit 5 --edinet-lookback-days 240 --edinet-max-docs 8
```

PDFなしでMarkdownだけ生成する場合:

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "7203" --no-pdf
```

生成物は通常、次の場所に出力されます。

- `reports/live/internal/TRADE-ANALYSIS-7203.T.live.internal.en.md`
- `reports/live/TRADE-ANALYSIS-7203.T.live.ja.md`
- `reports/live/TRADE-ANALYSIS-7203.T.live.ja.pdf`

## PDFレポートの体裁

PDFは、表紙、総合スコアカード、価格レンジカード、ビジュアル分析サマリー、レーダーチャート、株価チャート、セクター・指数比較バー、スコアバー付き表、色付きセクション見出し、注意喚起ボックス、ページフッターを含むレポート形式で生成されます。内部の分析メモは英語Markdownのまま保持し、ユーザー向けPDFは日本語に整形します。

チャートは日本語Markdown内の非表示コメント `<!-- chart-data: ... -->` から生成されます。実データ分析では、価格推移、スコア、セクター比較データをこのJSONに入れることで、同じPDFレイアウトに自動反映できます。

## サンプル実行

PowerShell:

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_sample_analysis.py"
```

生成物:

- `reports/internal/TRADE-ANALYSIS-AAPL.internal.en.md`
- `reports/TRADE-ANALYSIS-AAPL.ja.md`
- `reports/TRADE-ANALYSIS-AAPL.ja.pdf`

日本株サンプル:

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_sample_analysis.py" --input "examples/sample_research_packet_jp.json"
```

生成物:

- `reports/internal/TRADE-ANALYSIS-7203.T.internal.en.md`
- `reports/TRADE-ANALYSIS-7203.T.ja.md`
- `reports/TRADE-ANALYSIS-7203.T.ja.pdf`

日本株では、ライブCLIは `7203` または `7203.T` の形式に対応しています。企業名からの銘柄解決は会話上の推定対象ですが、実データCLIの自動解決は次フェーズです。実データで分析する場合は、会社IR、TDnet、EDINET、JPX/TSE、現在株価、TOPIX/日経平均、為替や金利の影響を確認します。

## 日本株ライブ分析

4桁コードは自動的に `.T` 形式へ正規化されます。たとえば `7203` と `7203.T` はどちらも `7203.T` として処理されます。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "7203"
```

別銘柄も同じ形式で取得できます。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "6758"
```

生成物:

- `reports/live/internal/TRADE-ANALYSIS-7203.T.live.internal.en.md`
- `reports/live/TRADE-ANALYSIS-7203.T.live.ja.md`
- `reports/live/TRADE-ANALYSIS-7203.T.live.ja.pdf`

現在のライブ版はYahoo Financeの公開チャートデータから日足OHLCV、移動平均、RSI、ボラティリティ、ドローダウン、指数比較を取得します。加えて、Yanoshin TDnet WEB-APIから適時開示インデックス、EDINET公式API v2から提出書類メタデータ、EDINET `type=5` CSVから主要財務指標を取得し、レポート本文とスコアへ簡易反映します。会社IR個別ページ、ニュース、決算短信PDF/XBRL、EDINET全文XBRLの網羅抽出は次フェーズです。

TDnet適時開示は、公式TDnet APIではなく、キー不要の非公式API `Yanoshin TDnet WEB-API` を代替ソースとして取得できます。通常は自動取得されます。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "7203" --tdnet-limit 5
```

オプション:

- `--no-tdnet`: Yanoshin TDnet取得を無効化
- `--tdnet-limit 5`: 取得件数を指定
- `--tdnet-xbrl-only`: XBRL付き開示のみに絞り込み

Yanoshin TDnetは非公式のインデックス情報です。レポートでは取得元を明記し、最終確認はTDnetまたは開示元PDFで行う前提にしています。

EDINET公式APIは `.env` の `EDINET_API_KEY` を読み込みます。APIキーはレポートやログには出力しません。取得した日次書類一覧は `.cache/edinet/` に保存され、再実行時に再利用されます。

```powershell
& "C:\Users\hartm\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "scripts/run_live_jp_analysis.py" "7203" --edinet-lookback-days 240
```

EDINETオプション:

- `--no-edinet`: EDINET取得を無効化
- `--edinet-lookback-days 240`: 書類検索の遡り日数を指定
- `--edinet-max-docs 8`: レポートに載せる提出書類数を指定
- `--edinet-delay 3`: 未キャッシュ日のAPIリクエスト間隔を指定
- `--no-edinet-csv`: EDINET `type=5` CSVの主要財務指標抽出を無効化
- `--no-cache`: EDINET日次レスポンスキャッシュを使わない

## 注意

これは教育・研究目的の分析支援ツールです。投資助言、売買執行、資金管理、利益保証は行いません。実運用に近づける場合は、必ずペーパートレード、データ検証、リスク制限、監査ログ、停止スイッチを追加してください。
