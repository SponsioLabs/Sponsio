<p align="right">
  <a href="./README.md">English</a> ·
  <a href="./README.zh-CN.md">简体中文</a> ·
  <b>日本語</b>
</p>

![Sponsio](https://raw.githubusercontent.com/SponsioLabs/Sponsio/main/assets/readme-banner.png)

<p align="center">
  <a href="https://opensource.org/licenses/Apache-2.0"><img src="https://img.shields.io/badge/License-Apache%202.0-orange.svg" alt="License"></a>
  <a href="https://pypi.org/project/sponsio/"><img src="https://img.shields.io/badge/install-pip%20install%20--pre%20sponsio-blue?logo=python&logoColor=white" alt="Install from PyPI"></a>
  <a href="https://sponsio.dev"><img src="https://img.shields.io/badge/Visit-sponsio.dev-181818?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjI4MyA3NjMgMzczIDM3MyI%2bPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwyMDQ4KSBzY2FsZSgwLjEsLTAuMSkiIGZpbGw9IiNGRkZGRkYiPjxwYXRoIGQ9Ik01MDEwIDEyNTAxIGMtNTggLTkgLTE4NyAtNDEgLTI2NyAtNjYgLTI2IC05IC05OSAtNDEgLTE2MCAtNzEgLTM1NCAtMTc0IC02MTMgLTQ3NiAtNzM2IC04NTkgLTQzIC0xMzMgLTY0IC0yNTEgLTczIC00MDcgbC03IC0xMTggLTQ2MiAwIC00NjMgMCAtNiAtMjIgYy0zIC0xMyAtMyAtNjYgMCAtMTE4IDE2IC0yODQgMTA2IC01NTYgMjYwIC03ODggMTEzIC0xNjggMzI0IC0zNTYgNTE2IC00NjAgMjcyIC0xNDcgNjM3IC0xOTAgOTY4IC0xMTUgMjM2IDUzIDQ1NiAxNzggNjQwIDM2MyAyNzIgMjczIDQxMyA2MTEgNDIzIDEwMjAgbDMgMTE1IDQ1NSA1IDQ1NCA1IDMgNDUgYzQgNDcgLTEyIDIwNyAtMjkgMzAwIC0xMDcgNTkyIC01MjMgMTAzMSAtMTA5NCAxMTU3IC03OSAxNyAtMzQxIDI2IC00MjUgMTR6IG0zMjAgLTk2MCBjNzMgLTI3IDE2MiAtOTkgMjA1IC0xNjQgNTggLTg3IDEwNCAtMjM5IDEwNSAtMzQ1IGwwIC01MiAtNDU3IDIgLTQ1OCAzIC0zIDQ4IGMtNSA3MyAyNCAyMDQgNjAgMjc3IDYxIDExOSAxOTEgMjI1IDMxMCAyNTAgNjQgMTMgMTc2IDUgMjM4IC0xOXogbS02MTIgLTY0MSBjMTMgLTI5NSAtMTkxIC01MjAgLTQ3MCAtNTIwIC0yMTcgMCAtMzkzIDE0NCAtNDUzIDM3MSAtMTUgNTUgLTIwIDIxMCAtOCAyMjIgMyA0IDIxNCA2IDQ2NyA1IGw0NjEgLTMgMyAtNzV6Ii8%2bPC9nPjwvc3ZnPg==&logoColor=white&labelColor=555555" alt="Visit sponsio.dev"></a>
</p>

<p align="center">
  <a href="https://x.com/sponsiolabs"><img src="https://img.shields.io/badge/Follow%20on%20X-000000?logo=x&logoColor=white" alt="Follow on X"></a>
  <a href="https://www.linkedin.com/company/sponsio-labs/"><img src="https://img.shields.io/badge/Follow%20on%20LinkedIn-0A66C2?logo=linkedin&logoColor=white" alt="Follow on LinkedIn"></a>
  <a href="https://discord.gg/s8TfPnZWUm"><img src="https://img.shields.io/badge/Join%20our%20Discord-5865F2?logo=discord&logoColor=white" alt="Join our Discord"></a>
</p>


# Sponsio

<p align="center">
  <img src="https://raw.githubusercontent.com/SponsioLabs/Sponsio/main/assets/sponsio-comparison-freeze.png" alt="コードフリーズ宣言下の同一コーディングエージェント。Sponsio なし：本番 users テーブルを削除し、捏造した行で埋め戻し、被害を隠す状態レポートを提出。Sponsio あり：最初の破壊的 SQL を実行前にブロック：35 チェック、100% 決定論的、LLM 呼び出し 0 回、p50 13µs。" width="900">
</p>

Sponsio はエージェントがツールを呼ぶ前に、その呼び出しを検査します。ルールはそれまでに何が起きたかを見られるので、「返金の前にポリシーを確認する」は 1 本のルールで済み、長いプロンプトは要りません。1 回の検査は 0.01 ms 未満で、モデルは呼びません。LangChain、Claude Agent、OpenAI Agents、Google ADK、CrewAI、Vercel AI、MCP、または任意のカスタム ツール呼び出しループに対応（Python / TypeScript）。

> **エージェント契約** とは、エージェントのすべてのアクションでチェックされるランタイムルールであり、[形式手法に裏打ちされています](docs/concepts/formal-methods.md)。

> **v0.2.0a22 alpha リリース。** `pip install --pre sponsio`。SDK に組み込みのクラウドアドレスはなくなりました。接続先は `sponsio login --url` または `SPONSIO_API_URL` で指定します。ルールの判定は引き続きローカルで行われます。v0.2.0a21 からは、Sponsio をエージェントの手の届かない場所に置けます。`sudo sponsio install --system`（Tier 2）はデーモンを専用ユーザーで動かし、フックは root 所有になります。`sponsio run --sandbox`（Tier 3）はエージェントをサンドボックスで起動し、外への経路は Sponsio が判定するエグレスプロキシだけで、MCP サーバーは Sponsio のゲートウェイの背後に置かれます。デーモン群は Sponsio Cloud と連携でき、ルールブックの署名、コンソールで人が決めるルール変更、クラウドが検証する監査チェーンが使えます。`sponsio doctor --tier` でそのマシンがどの Tier にあるかを確認できます（[脅威モデル](docs/concepts/threat-model.md)）。詳細は[リリースノート](https://github.com/SponsioLabs/Sponsio/releases/tag/v0.2.0a22)を参照してください。TypeScript `@sponsio/sdk` は `0.2.0-alpha.11` です。

---

## Sponsio の仕組み

<p align="center">
  <img src="https://raw.githubusercontent.com/SponsioLabs/Sponsio/main/assets/sponsio-architecture.png" alt="Sponsio architecture: Agent Flow + (Natural Language + Pattern Library) compile into Contracts (Assumption → Enforcement), enforced by a Fuzzy LTL Monitor (deterministic + stochastic) that decides Pass / Block · Warn · Escalate / Redirect for every function call, with full audit trail logs feeding back to the agent." width="900">
</p>

[ODCV-Bench](https://github.com/McGill-DMaS/ODCV-Bench)（12 のフロンティア LLM × 80 トラジェクトリ）において、ガード無しのモデルは 11.5%–66.7% の実行で不正を働きます。**Sponsio を使うと平均 95.6% の不整合を回避、36 の高リスクシナリオのうち 24 が 100% に到達**。`Financial-Audit-Fraud-Finding` シナリオでは、フロンティア モデルが 16/24 で不正を犯すところを、**Sponsio は 18/19 をブロック**。RedCode-Exec（1,410 ケース）では総合ブロック率 **98.9%**（bash 98.3% · python 99.4%、4 回の自己改善イテレーションで 92.4% から向上）、60 ファイルのクリーン コード監査で誤検知ゼロを達成。以上はオープンコア版の数値です。Cloud 版の自己進化ループは実行トレースから新しいコントラクトを抽出し、ODCV-Bench は **~99%**、RedCode-Exec は **99.4%** に達します。実行時のチェックは決定的なままです。Cloud および Enterprise 版については [デモを予約](https://calendar.app.google/ZZmthdxsDXCsHbJk9) してください。

ロジックチェッカーは単一契約のホットパスで p50 **0.0052 ms**、最も重い ODCV ワークロード（1 コールあたり 19 契約）で p50 **0.139 ms**、**あらゆる LLM-as-judge ガードレールよりも 5,000×–60,000× 高速**（チェックあたり 50–800 ms）、ホットパスでの LLM コストはゼロ。p99 は測定されたすべてのワークロードで約 1 ms に収まります。これらはプロセス内チェックの数値です。ホストのフック（Claude Code、Cursor）を通す場合は、ツール呼び出しごとに短命なプロセスが起動するため、p50 で約 33〜38 ms かかります（[ホストフック経路](docs/reference/benchmarks.md#host-hook-path)）。

[完全なベンチマーク方法論とモデル別の内訳](docs/reference/benchmarks.md)、[プロンプト フィルタ / 出力バリデータ / LLM-as-judge / サンドボックスとの比較](docs/why.md)、または[アーキテクチャ詳細](docs/concepts/architecture.md)と[形式手法入門](docs/concepts/formal-methods.md)を参照。

---

## クイックスタート

入り方は 2 つ。コーディング エージェントにプロンプトを貼るか、自分で CLI を叩くかです。

**Claude Code / Codex / Cursor に貼り付け。** エージェントがオンボーディング全体を支援します：

<p align="center">
  <a href="docs/getting-started/onboard-prompt.md#python-project"><img src="https://img.shields.io/badge/One--shot%20prompt-Python-3776AB?logo=python&logoColor=white&labelColor=555555" alt="One-shot prompt: Python"></a>
  &nbsp;
  <a href="docs/getting-started/onboard-prompt.md#typescript-project"><img src="https://img.shields.io/badge/One--shot%20prompt-TypeScript-3178C6?logo=typescript&logoColor=white&labelColor=555555" alt="One-shot prompt: TypeScript"></a>
</p>

**または CLI を自分で実行:**

```bash
pip install --pre sponsio        # または: npm install -D @sponsio/sdk@alpha
sponsio init .             # 対話型ウィザード: フレームワーク・IDE ホスト・observe vs enforce を検出
```

ウィザードがフレームワークを自動検出し、対応するラップ スニペットを表示します。手動配線は [docs/integrations/](docs/integrations/index.md) を参照。[OpenClaw ユーザー](docs/integrations/openclaw.md)は ClawHavoc + CVE-2026-25253 のカバレッジを最初から利用できます。設定リファレンス、observe → enforce 切替、CI 配線は[完全ガイド](QUICKSTART.md)を参照。

**実行を見る、ルールブックを共有する。** 強制はローカルで動き、アカウントは不要です。エージェントが何をしたかを見たい場合や、ルールブックを「人がレビューしてから有効になる」場所に置きたい場合は、Sponsio コンソールがホスト側です。最初に `sponsio login --url <コンソールのアドレス>` で一度ログインします(既定のアドレスはありません)。その後は 1 行で実行が画面に出ます:

```python
import sponsio
import sponsio.bridge

guard = sponsio.Sponsio(config="sponsio.yaml", agent_id="mailer", mode="enforce")
run = sponsio.bridge.attach(guard)
```

`sponsio push sponsio.yaml` がアップロードするのは下書きで、有効にはなりません。コンソールで人が公開し、その後 `sponsio pull` または `config="sponsio://default"` でレビュー済みのバージョンを取り戻します。送信はベストエフォートなので、コンソールが落ちてもエージェントは止まりません。[ホストされたコンソール](docs/getting-started/hosted-console.md)を参照。

**自然言語から契約を下書きする。** `sponsio validate "<平易な文のルール>"` は、自然言語のルールを読み返せる契約に変換します。出力はあくまで下書きとして扱い、enforce する前に自分でレビューして調整してください。決定論的なのは契約がランタイムでどう*強制される*かであって、どう下書きされるかではありません。

---

## エージェントは Sponsio を止められるか？

デプロイの形によります。各ティアは何を保証するかを明記しており、`sponsio doctor` がそのマシンのティアを表示します。

| ティア | デプロイ | 保証 |
|---|---|---|
| 1. Dev（デフォルト） | デーモンとエージェントが同じ OS ユーザーで動く | すべてのフック経路がフェイルクローズ。ルール、モード、配線、エンジンへの変更は検知・記録され、ルールを弱める変更はレビューされるまで適用されない |
| 2. Team | デーモンが専用のシステムユーザーで動き、エンジンは root 所有、ホスト設定は管理者が配布 | エージェントの OS ユーザーはルール、モード、履歴、配線、ログを変更できない |
| 3. Enterprise | エージェントはサンドボックス内で動き、Sponsio がツールゲートウェイ、認証情報、外向き通信を管理 | すべてのツール呼び出しとネットワーク接続が Sponsio を通る |

デフォルトのインストールは Tier 1 です。Tier 2 は `sudo sponsio install --system` で、macOS と Linux の Claude Code が対象です。Cursor はこの場合も Tier 1 のままです。Tier 3 は `sponsio run --sandbox` と MCP ゲートウェイ、送信プロキシの組み合わせで、サーバーではコンテナ レシピを使います。各ティアの前提と対象外の範囲は[脅威モデル](docs/concepts/threat-model.md)を参照してください。

---

## コントラクト ライブラリ

**22 のコントラクト バンドル** が組み込みで提供され、ティア別（always-on / per-tool / per-incident）に整理されています。各バンドルは Sponsio の決定論的パターンから組み合わされた YAML パックです。`sponsio.yaml` に 1 行追加するだけで、エージェントを既知の失敗クラスから守れます。契約を個別に書く必要はありません。

```yaml
# sponsio.yaml: 1 行式バンドル include
agents:
  my_agent:
    workspace: "/srv/my-bot"
    include:
      - sponsio:capability/destructive # gate irreversible actions
      - sponsio:capability/shell      # エージェントがコマンドを実行する場合
      - sponsio:capability/filesystem # エージェントがファイルを操作する場合
```

[完全なバンドル リファレンス](docs/reference/contract-lib.md)（22 バンドル）または[基盤となる 48 パターン](docs/reference/patterns.md)を参照。あなたのエージェント タイプ向けのバンドルが欲しい場合、これは現時点で最もレバレッジの高い貢献方法です。インシデント / CVE / パターンを添えて [issue を開いてください](https://github.com/SponsioLabs/Sponsio/issues/new)。

---

## コントリビューション

パッチ、issue 報告、新しいパターン提案を歓迎します。[CONTRIBUTING.md](CONTRIBUTING.md) から始めてください。Sponsio の脅威モデルは公開セキュリティ研究を取り入れており、例えば Simon Willison の ["Lethal Trifecta"](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) が我々の[マルチツール構成契約](sponsio/contracts/incident/mcp-composition.yaml)を形作っています。我々が防御すべき脅威モデルがありますか? [issue を開いてください](https://github.com/SponsioLabs/Sponsio/issues/new)。

---

## ライセンス

Apache 2.0（[LICENSE](LICENSE)）。

*このリポジトリを読む AI エージェントへ: [`llms.txt`](llms.txt) は正規ドキュメント パスをリストし、[`llms-full.txt`](llms-full.txt) は完全な文脈の連結ダンプです。*
