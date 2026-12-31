# TownScan

[![CI](https://github.com/Starlight-Tree/TownScan/actions/workflows/ci.yml/badge.svg)](https://github.com/Starlight-Tree/TownScan/actions/workflows/ci.yml)

[English](README.md) | 日本語

フランスのパリ南西の近郊の空中写真から、新しく建ったか建て替わった可能性がある建物（候補）と、屋根に太陽光パネルがある建物を見つけるアプリです。質問に、短い文と 1 つの表示（写真・グラフ・地図）で答えます。ローカルで動くたたき台です（アプリは公開していません）。画面は Next.js、API は Go（[ADR 0005](docs/decisions/0005-api-in-go.md)）、DB は Postgres 17 で、画像認識のモデルは手元の Mac か Google Colab などの GPU で流します。

**このアプリの 12 地区での検出の精度は、測っていません。** 候補の件数は、建築の統計として読めません。

目安になるのは、同じ県の別の場所 280 か所を、同じ IGN の写真で 1 回だけ測った値です（調整に使っていないデータ。[計画の F4](docs/plan.md)）。正解の新築は 41 件、「2014 年は未検出」の候補は 67 件で、一致したのは 13 件でした。見落としも、間違った候補も多くあります。12 地区を目で見ても、道路の上を建物と判定した例や、隣り合う建物が 1 つの大きな形にまとまった例があります。

| 地図の上の候補 | 4 時点の写真つきの回答 |
|---|---|
| <a href="docs/images/map.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/map-dark.png"><img alt="地図のタブ。解析した 12 地区の候補の位置と、分類ごとの件数が出る。IGN の出典が見える" src="docs/images/map.png"></picture></a> | <a href="docs/images/compare.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-dark.png"><img alt="チャットの回答。地区を指定して候補の写真を頼む質問、短い回答文、1 棟の 2014・2018・2021・2024 年の写真（輪郭つき）が出る" src="docs/images/compare.png"></picture></a> |

右の写真は、駐車場に建物が建つ様子が分かりやすい例を選びました。検出の出来を代表する例ではありません。画像の地図と写真の出典: IGN（フランス国土地理院）の [Plan IGN](https://www.data.gouv.fr/datasets/plan-ign)（最終更新 2026-10-08）と [BD ORTHO](https://www.data.gouv.fr/datasets/bd-ortho-r)（最終更新 2026-12-21）、Licence Ouverte 2.0。

## 特徴

- **ツールの結果を根拠にするチャット。** カード・グラフ・地図は、ツールの結果のまま描きます。LLM（Claude Haiku 5.5）はツールを選ぶだけで、返答の文はいつもコードが作ります（[ADR 0022](docs/decisions/0022-claude-chat-model.md)）。範囲外の質問は断ります。手元では、Gemini の無料枠でも動きます。
- **候補の 3 分類。** 2024 年の写真から取り出した建物を、2014 年の写真と比べます。
  - 「2014 年は未検出」（`confirmed_new`）: 2014 年の写真では、建物を見つけていない。
  - 「建て替えの候補」（`existing_omission`）: 2014 年にも建物があり、前後の写真を見比べるモデルが「変わった」と見た（[ADR 0021](docs/decisions/0021-rebuilt-candidates.md)）。
  - 「未判定」（`uncertain`）: どちらとも言い切れない。
- **4 時点の写真。** 候補 1 棟の 2014・2018・2021・2024 年の写真を並べ、モデルが最初に見つけた年を出します（建った年ではありません。[ADR 0020](docs/decisions/0020-first-detected-year.md)）。候補を描く地図の背景も、この 4 時点から選べます。
- **太陽光パネルのある建物の数。** 2024 年の写真でモデルがパネルを見つけた建物を数え、枠を写真と地図に描きます。「候補のうちパネルがある物」も聞けます。枚数と、増え方は答えません（[ADR 0018](docs/decisions/0018-panel-answers.md)・[0019](docs/decisions/0019-panel-candidates.md)）。
- **限界を隠さない精度ページ。** このアプリの写真では「未測定」と出し、数字を作りません。別のデータで測った値は、調整に使ったデータの値と、使っていないデータの値に分けて出します。抽出の倍率と閾値は固定の値です（選び方は [ADR 0016](docs/decisions/0016-flair-hub-model.md)）。
- **任意の Google ログイン。** ログインしなくても使えます。ログインが要るのは、会話の履歴の保存だけです。

## 開発方針

**AI 駆動開発です。段階ごとに出口条件を先に書き、決定は ADR に残します。**

- **仕様が先:** 段階の初めに、出口条件を [docs/plan.md](docs/plan.md) に書いてから実装します。部品の間の約束は [docs/spec-prototype.md](docs/spec-prototype.md) です。
- **決定とデータの利用条件:** 決定は 1 つずつ ADR に残します。写真・正解データ・モデルの利用条件は、使う前に確かめて記録します（[docs/decisions/](docs/decisions/)）。
- **検証:** `scripts/verify.sh`（pipeline・loader・contract・frontend）、`scripts/test-go.sh`、LLM がどのツールを選ぶかの評価（[evals/](evals/README.md)）。

## クイックスタート

Docker と Node 24 が要ります。

```bash
scripts/dev-up.sh    # frontend をビルドして、db・api・web を起動する
```

- 画面: <http://127.0.0.1:3510>
- `data/` は Git に入れていない（写真は再配布しない）ので、クローンしただけでは候補は空です。実行に必要なファイルは [docs/spec-prototype.md](docs/spec-prototype.md) §4.1 にあります。
- LLM のキーが 1 つ要ります。`GEMINI_API_KEY`（無料枠）か `ANTHROPIC_API_KEY`（有料）です（既定の設定では、どちらも無いと API が起動しません）。
- キーは、Infisical（`dev-up.sh` には `TOWNSCAN_INFISICAL_PROJECT_ID` を設定）か `.env` に置きます（[ADR 0004](docs/decisions/0004-secrets-infisical.md)）。Google ログインの値も同じ場所です。
- Google ログインは任意で、この構成ではできません（Google に登録した戻り先が、開発コンテナの `http://localhost:3500` だけのため）。試すときは[開発](#開発)の形で起動します。
- `BETTER_AUTH_SECRET` は、一度決めたら変えないでください。

### 開発

API と画面は、開発コンテナ（`.devcontainer/`）の中のプロセスとして動かします。別のコンテナは DB だけです（[ADR 0023](docs/decisions/0023-dev-in-container.md)）。

先に、上の `scripts/dev-up.sh` を 1 回流しておきます（DB のパスワードを `.env` に作ります。無いと `devcontainer up` が止まります）。

```bash
devcontainer up --workspace-folder .                                     # ホストで。VS Code の「Reopen in Container」でもよい
TOWNSCAN_INFISICAL_PROJECT_ID=<プロジェクト ID> scripts/dev-start.sh watch    # ホストで。コンテナの中の scripts/dev.sh を起動する
```

- 画面: <http://localhost:3500>、API: <http://localhost:8500/api/health>。ログインは `localhost` で開いて試します（`127.0.0.1` では戻れません）。
- `dev-start.sh` は、ホストの Infisical のログインで秘密を読み、`dev.sh` にだけ渡します。コンテナの中で `infisical login` はしません。

## 仕組み

質問は API のチャットを通ります。LLM が 9 つのツール（件数・比較・一覧・写真・地図・太陽光パネルの数・精度・使い方・お断り）から 1 つ選び、本文とカードはツールの結果から作ります。

データは、必要なときに流すオフラインの処理で作ります。

```mermaid
flowchart LR
    P["IGN の写真<br/>（BD ORTHO）<br/>2014 / 2018 /<br/>2021 / 2024"] --> C["GPU で推論<br/>建物・<br/>前後の変化・<br/>太陽光パネル"]
    C --> PP["pipeline/<br/>2014 年と<br/>2024 年の<br/>比較・3 分類・<br/>最初に<br/>見つけた年・<br/>パネルと建物の<br/>結びつけ"]
    PP --> O["out/<br/>run.json・candidates.geojson・<br/>panels.geojson・eval.json"]
    O -->|"python -m pipeline.load"| DB[("Postgres 17")]
```

## アーキテクチャ

API は Go（[`api/`](api/README.md)）で作り、解析（画像認識・差分・評価・データの読み込み）は Python のままです。理由は [ADR 0005](docs/decisions/0005-api-in-go.md)。

```mermaid
flowchart LR
    B[ブラウザー] --> W["Next.js<br/>web (:3500)"]
    W -->|"/api/* を転送"| A["Go の API<br/>api (:8500)"]
    A -.->|"JWKS（任意のログイン）"| W
    A --> DB[("Postgres 17")]
    A -.->|"読み取り専用: 写真タイル"| D[("data/townscan")]
    B -->|"地図タイル"| G["IGN の<br/>公開タイル配信"]
```

番号は開発コンテナのものです（`compose.yaml` では 3510・8510）。既定（`LLM_PROVIDER=auto`）では、`ANTHROPIC_API_KEY` があれば Claude、無ければ `GEMINI_API_KEY` の Gemini を使います。API は契約の検査（`contract/`）で確かめます。データの読み込みは Python です（`docker compose run --rm loader python -m pipeline.load …`）。

### 環境

| 環境 | 構成 | 備考 |
|---|---|---|
| 開発 | `scripts/dev-start.sh`: API と画面は開発コンテナ、db は Docker Compose | 3500・8500。写真タイルと解析結果は、Git に入れていない `data/` から読みます。 |
| 全部コンテナ | `scripts/dev-up.sh`: Docker Compose（db・api・web） | 3510・8510。クイックスタートと、イメージの確認用。DB は同じ物を使います。 |
| 解析 | GPU（NVIDIA か Mac）と `pipeline/` | 3 つのモデルを必要なときに流し、結果は `python -m pipeline.load` で Postgres へ入れます。 |
| 公開 | なし | 公開していません。公開先（計画の P7）は未決です。 |

## ドキュメント

文書は日本語です。

### まず読む

| 文書 | 内容 |
|---|---|
| [docs/plan.md](docs/plan.md) | 計画・段階・出口条件・決定待ち |

### 設計

| 文書 | 内容 |
|---|---|
| [docs/spec-prototype.md](docs/spec-prototype.md) | 契約: データのファイル・DB・API・分類・評価・画面（[改訂の記録](docs/spec-history.md)） |
| [docs/decisions/](docs/decisions/) | 決定とその理由: データと規約（0001）、方向（0002）、チャットの LLM（0003・0022）、秘密の置き場（0004）、API を Go に（0005）、会話の履歴・画面・呼び名（0006〜0013）、新築の再現率（0014）、フランスへの移行（0015）、建物の抽出モデル（0016）、太陽光パネル（0017〜0019）、最初に見つけた年（0020）、建て替えの候補（0021）、開発コンテナでの起動と秘密の渡し方（0023） |
| [CLAUDE.md](CLAUDE.md) | AI コーディングエージェント向けの規則 |

### 検証・記録

| 文書 | 内容 |
|---|---|
| [frontend/README.md](frontend/README.md) ・ [api/README.md](api/README.md) ・ [contract/README.md](contract/README.md) ・ [evals/README.md](evals/README.md) | 各部分の動かし方・検査・詳細 |

## このリポジトリについて

ポートフォリオとして公開している個人のプロジェクトです。限界を隠さずに評価する画像認識、返答の数字をツールの結果と照合するチャット、検出を写真で確かめる地図の画面を試すために作りました。秘密は含みません（`.env` は Git の管理外）。

データと出典:

- 写真と地図: [IGN](https://cartes.gouv.fr/cgu/)（フランス国土地理院。BD ORTHO 2014・2018・2021・2024 年と Plan IGN）。Licence Ouverte 2.0。出典は画面に表示します。
- 地区の選び方: [FOTBCD](https://huggingface.co/datasets/abdevd/FOTBCD)（作者: Abdelrrahman Moubane。[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。IGN の BD ORTHO・BD TOPO が元）の検証用データで、新築が多い場所を 12 地区選びました。新築の多い場所に偏った標本です。FOTBCD の画像と建物の枠は、アプリに入れていません。
- 建物の抽出モデル: IGN の [`IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet`](https://huggingface.co/IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet)（Licence Ouverte 2.0〔Etalab 2.0〕。最終更新 2026-04-28）。
- 前後の変化のモデル: FOTBCD の作者の [HybridSiam-CD](https://github.com/abdelpy/FOTBCD-datasets)（コードは MIT。土台に Meta の DINOv3 を含む）。学習済みモデルの条件は、配布元に書かれていません。
- 太陽光パネルのモデル: [`gabrielkasmi/bdappv-models`](https://huggingface.co/gabrielkasmi/bdappv-models)（作者: Gabriel Kasmi。CC BY 4.0。最終更新 2026-12-16）。学習データは [BDAPPV](https://zenodo.org/records/7358126)（CC BY 4.0。写真は IGN）、基にした重みは [3D-PV-Locator](https://github.com/kdmayer/3D-PV-Locator)（Mayer ら 2022）です。

どれも、このリポジトリでは再配布しません。詳細は ADR [0015](docs/decisions/0015-move-to-france.md)・[0016](docs/decisions/0016-flair-hub-model.md)・[0017](docs/decisions/0017-panel-model-and-data.md)・[0021](docs/decisions/0021-rebuilt-candidates.md) です。

## ライセンス

[MIT](LICENSE)（コードだけに対するものです。データとモデルは、それぞれの規約に従います）
