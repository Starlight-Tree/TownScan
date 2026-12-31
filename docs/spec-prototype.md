# たたき台の仕様（ローカルで動き、UI で操作できる縦切り）

状態: 2026-11-24 起草（ユーザー依頼「アプリをローカル環境で動かして UI で操作できるたたき台になるところまで」）。**この文書が契約**。実装はここに従い、変えるときは先にここを直す。本文は今の仕様を書く。改訂の記録は [spec-history.md](spec-history.md)（本文の「改訂 N」は、そこの番号）。

位置づけ: [plan.md](plan.md) の P2（建物抽出と評価）・P3（差分・API・DB）・P4〜P4c（チャット）・PG（API を Go にする）・PH（会話の履歴）と、同じ計画の §4.1（フランスへの移行。F2〜F7）・§4.2（パネル〔P6〕。段 5 まで）の仕様。GEE 層（P5）・公開（P7）は対象外。

## 1. 何ができれば「たたき台」か

1. パリ南西の近郊（県 92）の 12 地区（z18 タイル 12 枚。2014・2024 年の写真が両方ある）で、事前学習モデルの建物抽出 → 2 時点の差分 → 建物の「候補」が、**実データで**出る（Colab の T4 で推論。[ADR 0015](decisions/0015-move-to-france.md)）。
2. `scripts/dev-start.sh` で API と画面が立ち上がり、ブラウザ（`http://localhost:3500`）で、チャットで質問でき、地図に候補が出て、1 棟ずつ、年ごとの写真（2014・2018・2021・2024 年。§5.2 の「写真を見せる年」）を見比べられる。
3. 「このアプリの精度」の画面は、精度をまだ測っていない解析結果では「**未測定**」と出し、数字を作らない（§6）。正解データでの指標は [ADR 0015](decisions/0015-move-to-france.md) で定義し、計算は §6.1。その値は、別のデータの参考値として、「未測定」と分けて出す（§7 の `/accuracy`）。
4. 数字・件数・座標は、ツールの結果だけから出る。範囲外は断る。
   - LLM の役割は、ツールを 1 つ選ぶことだけ。返答の文はコードが作る（§4.5。[ADR 0022](decisions/0022-claude-chat-model.md)）。
   - LLM は Claude。手元の画面は、Gemini の無料キーでも動く（§2.2）。模擬モデルは、テストと Claude Code の内部の検証用で、利用者は使わない（§2.2）。
5. 合成データ（テスト用）と実データを取り違えない（§4 の `run.kind`、UI のバナー）。

対象外（やらない・やったと書かない）: GEE 層、確認モード（人の確定）、認証、公開、地区の行政区画の厳密な境界、PostGIS、Claude・Gemini 以外の LLM。

- 認証は、**任意のログインだけ**がある（§2.1）。機能の制限・権限の分けには使わない。ログインの有無で変わるのは、**会話の履歴の保存と、その検査・開き直しだけ**（§2.3）。
- 実 LLM は **Claude と、手元だけの Gemini**。模擬は、テストと内部の検証用（§2.2・§4.5）。

## 2. 構成

```
host ブラウザ ──> web (Next.js, 127.0.0.1:3500) ──/api/* を転送──> api (Go, 127.0.0.1:8500) ──> db (Postgres 17, 公開しない)
                                                                  └─ ./data/townscan を読むだけ（写真タイル）
```

- **ふだんの開発**: API と画面は、開発コンテナ（`townscan-devcontainer`）の中のプロセスで、`scripts/dev.sh` が起動する。DB だけが別のコンテナ（[ADR 0023](decisions/0023-dev-in-container.md)）。ホストからは `scripts/dev-start.sh` で、Infisical の秘密を渡して起動する。
- **全部コンテナ**（README のクイックスタートと、イメージの確認）: `scripts/dev-up.sh` が `compose.yaml` の db・api・web を起動する。画面は 3510、API は 8510。DB は開発と同じ物。Google に登録した戻り先が 3500 だけなので、こちらの画面ではログインできない。
- ポートは `127.0.0.1` だけに公開（既存の jobnavi 3200/8200・shoporder 3400/8400・docunavi 5433 と重ねない）。db は公開しない。
- Docker VM は 8 GB で、他のプロジェクトと分け合う。どちらの形も画面は**本番ビルド**（`next build` + standalone 実行）にする。開発で `watch` を付けたときだけ、`next dev` で動く（[frontend/README.md](../frontend/README.md)）。compose の `mem_limit` は db 256m・api 1g（Go の JSON の読み込みが本文の数十倍のメモリーを使うため）・web 512m。
- **frontend の `npm ci`・型検査・テスト・`next build` は、開発コンテナの中で流す**（`scripts/verify.sh frontend`）。2026-11-24 に決めた「コンテナで流さない」は、Docker VM の空きが約 0.5 GB だったときのもので、外した（2026-12-29 の空きは約 4.6 GB。ADR 0023）。**他プロジェクトのコンテナは止めない・触らない**ことは変えない。
- web のイメージは 2 つの target を持つ: `runtime`（イメージの中で `npm ci` と `next build` まで行う。メモリーに余裕のある環境・CI 用）と `prebuilt`（ホストで作った `.next/standalone` を載せるだけ）。`scripts/dev-up.sh` は `WEB_BUILD=host`（既定）／`docker` で選ぶ。
- コード・テストの実行は、可能なものは開発コンテナ（`devcontainer exec --workspace-folder . bash -lc '…'`、venv は `~/.venvs/townscan`）で行う。Go のテスト・契約の検査・ローダーの検査・評価は、使い捨てのコンテナを起動するので、ホストの Docker で流す。
- 秘密: DB のパスワードは `scripts/dev-up.sh` が初回に乱数で `.env`（gitignore 済み）へ書く。ほかは `BETTER_AUTH_SECRET`・`GOOGLE_CLIENT_ID`・`GOOGLE_CLIENT_SECRET`（ログイン。§2.1。Google の値は無くても動く）と、LLM の鍵 `ANTHROPIC_API_KEY`・`GEMINI_API_KEY`（§2.2）。置き場は Infisical が正で、`.env` は代わりの経路（[ADR 0004](decisions/0004-secrets-infisical.md)）。`.env` の経路では、`BETTER_AUTH_SECRET` を `dev-up.sh` が無いときだけ 1 回足す。`.env` は読まない・表示しない。開発コンテナの中で `infisical login` はしない。`scripts/dev.sh` は、LLM の鍵を API に、Google の値と `BETTER_AUTH_SECRET` を画面にだけ渡す（ADR 0023）。
- ログイン（任意）を足したあとの経路: web（Next.js）の中で Better Auth が動き、`/api/auth/*` は web 自身が受ける（`/api/*` の転送より先。api へは行かない）。web は db（`backend-net`）に届き、`auth_` の表だけを読み書きする。api は、web の JWKS（開発コンテナでは `http://127.0.0.1:3500/api/auth/jwks`、compose では `http://web:3000/api/auth/jwks`）を取りに行って JWT を検証するだけ。ポート・公開範囲（127.0.0.1 のみ・db は非公開）は変えない。

### 2.1 認証（任意のログイン）

位置づけ: **ログインは任意**。チャット・地図・詳細・精度は、ログインなしで今までどおり使える。ログインすると、サイドバーの下のアカウントに、プロフィール画像（または人型アイコン）・メール・ログアウトが出る（§7）。**それ以外の機能の制限は足さない**（ログインの有無で、API の応答・件数・機能を変えない。**ただし、会話の履歴の保存と、その検査（`conversation_id` つきの `POST /api/chat`・履歴の 3 本）を除く**。§2.3）。

- **方式**: Better Auth **1.7.18**（`frontend/package.json` に固定。JobNavi と同じ版）、**Google だけ**（メール・パスワードは使わない）。web（Next.js）のサーバーの中で動く。pg の接続プールで、TownScan の Postgres（`townscan`）の `auth_` の表に入れる。セッションは JobNavi と同じ（14 日・延長しない）。api はログインの通信も秘密も持たない。
- **Cookie の接頭辞は `townscan`**（`townscan.session_token` など。https では先頭に `__Secure-` が付く）。Better Auth の既定（`better-auth`）のままだと、同じ `localhost` で動く JobNavi（接頭辞 `jobnavi`）・DocuNavi と Cookie を上書きし合う（Cookie はポートで分かれない）。
- **JWT**: ES256・有効 15 分（`exp`）。`aud` = `townscan`（環境変数 `JWT_AUDIENCE`。既定 `townscan`）、`iss` = `BETTER_AUTH_URL`（開発では `http://localhost:3500`。末尾の `/` は付けない）、`sub` = `auth_user.id`。ほかの項目は `email`・`email_verified`・`name`・`picture`（Google の `image`）だけ。`email`・`name`・`picture` は、web が空でない文字列のときだけ入れ、それ以外は `null`。`email_verified` は真偽（`auth_user.emailVerified` が真のときだけ `true`）で、**api は読まず、`/api/me` の応答にも出さない**。JWKS は web の `/api/auth/jwks`（Better Auth の jwt プラグイン）。**api は、`Authorization: Bearer` の JWT を、JWKS の公開鍵で検証するだけ**: `alg` は ES256 に固定（`none`・HS256 などは受けない）、`aud`・`iss`・`exp`・`sub` を検査する。JWKS を取りに行けず、前に取れた鍵も無いときは、検証できない（503）。
- **環境変数**（名前だけ。値はこの文書にもコードにも書かない。`NEXT_PUBLIC_` は付けない）:

| 対象 | 名前 | 値の出どころ・意味 |
|---|---|---|
| web | `BETTER_AUTH_URL` | ブラウザーから見た web の URL（既定は、開発コンテナが `http://localhost:3500`、`compose.yaml` が `http://localhost:3510`）。JWT の `iss`・Google のリダイレクト URI の元 |
| web | `BETTER_AUTH_SECRET` | 32 文字以上の乱数。`scripts/dev-up.sh` が `.env` に、無いときだけ 1 回作る |
| web | `GOOGLE_CLIENT_ID`・`GOOGLE_CLIENT_SECRET` | Google の OAuth クライアント（ウェブ アプリケーション）。利用者が Google Cloud Console で作り、`scripts/login-secrets.sh` で Infisical へ登録する（`.env` に書く経路もある）。リダイレクト URI は `http://localhost:3500/api/auth/callback/google` |
| web | `DATABASE_URL` | db への接続（`compose.yaml` が `POSTGRES_PASSWORD` から組む。api と同じ資格情報で、表ごとの権限分けは無い。auth_ の表だけを使うのは、コードの上の約束） |
| web・api | `JWT_AUDIENCE`（api では `AUTH_AUDIENCE`） | JWT の `aud`。既定 `townscan`。`compose.yaml` が両方に同じ値を渡す |
| api | `AUTH_ISSUER` | JWT の `iss`。`compose.yaml` が web の `BETTER_AUTH_URL` と同じ値を渡す |
| api | `AUTH_JWKS_URL` | api から届く web の JWKS（compose の中では `http://web:3000/api/auth/jwks`、開発コンテナでは `http://127.0.0.1:3500/api/auth/jwks`。`iss` とは別の URL） |

- **DB**: Better Auth の表は `auth_` 付きの 5 つ（`auth_user`・`auth_session`・`auth_account`・`auth_verification`・`auth_jwks`）。列名・型・外部キーは、JobNavi の `backend/migrations/0004_better_auth.sql`（Better Auth 1.7.18 が決めた camelCase の列名。引用符つき）の 5 つの表と同じ。`users` への列追加は TownScan には無い（アプリ側にプロフィールの表を持たない）。`auth_user.lastName`・`firstName` は JobNavi のプロフィール用の追加列で、TownScan のコードは読み書きしない（あっても無くてもよい。NULL 可）。置き場は `pipeline/sql/auth.sql`（ローダー用）と、その写し `api/internal/store/sql/auth.sql`（Go の API が起動時に適用する。一致をテストが確かめる。冪等: `CREATE TABLE IF NOT EXISTS`・`CREATE INDEX IF NOT EXISTS`。`DROP`・`TRUNCATE` は書かない）。すでにあるボリュームにも入る形で適用する（`schema.sql` と同じ仕組み。§4.3）。`auth_` の表を読み書きするのは web だけで、api は読まない（JWT を検証して `sub`・`email`・`name`・`picture` を使うだけ）。**ただし、会話の履歴のために、api は `auth_user.id` の存在だけを読む**（外部キーと、LLM を呼ぶ前の存在の確認。`SELECT EXISTS … WHERE id = $1`。ほかの列は読まない。§2.3・§4.3）。
- **`BETTER_AUTH_SECRET` は、決めたら変えない。** DB の `auth_jwks` の署名鍵（暗号化して入れる）と、Google のトークン（`auth_account`）の暗号化に使う。変えると、保存済みの鍵が読めなくなり、全員がログアウトに見える（web のログに `Failed to decrypt private key`）。直すには `auth_jwks` の行を消す必要があり、承認が要る。`scripts/dev-up.sh` は、`.env` にあれば触らず、空の行があるときは重複を作らずに止まる。`GOOGLE_CLIENT_ID`・`GOOGLE_CLIENT_SECRET` は、作らない・読まない・表示しない。
- **未設定のときの動き**: `BETTER_AUTH_SECRET`・`BETTER_AUTH_URL`・`GOOGLE_CLIENT_ID`・`GOOGLE_CLIENT_SECRET`・`DATABASE_URL` のどれかが空（または `BETTER_AUTH_SECRET` が 32 文字未満・URL の形が違う）なら、`/login` は「まだ設定されていません」と出し（ボタンは出さない）、`/api/auth/*` は 503。api は `AUTH_ISSUER`・`AUTH_JWKS_URL` のどちらかが無ければ `/api/me` が 503。**形が不正なとき**（http(s) の URL でない・ホストが無い・読めない形。例: `BETTER_AUTH_URL` を `localhost:3500` と書いた。`compose.yaml` はその値をそのまま `AUTH_ISSUER` へ渡す）も同じ扱い: api は**起動を止めず**、変数名だけ（値は入れない）を警告として 1 行ログに出し、検証を無効にして（`/api/me` は 503）、ほかの入口は動く（api が起動のたびに落ち続けると、web が api の healthy を待つため、チャット・地図まで使えなくなる）。`AUTH_AUDIENCE` は形の検査が無い文字列で、空なら `townscan`。**どの場合も、いまの機能（チャット・地図・詳細・精度）は壊れない**（`compose.yaml` は、`GOOGLE_*` が空でも起動できる）。
- **実際の Google ログイン**は、利用者が OAuth クライアントを作って値を登録したあとに、手で確かめる（自動テストは Better Auth と Google をモックする。本物の Google との往復はテストしない）。

### 2.2 チャットの LLM

位置づけ（[ADR 0022](decisions/0022-claude-chat-model.md)。2026-12-27）: **Claude Haiku 5.5**。手元の画面だけは、費用がかからないように、Gemini の無料キーでも動く。LLM はツールを 1 つ選ぶだけで、結果は DB から、返答の文はコードが作る（§4.5）。

| 場面 | LLM | 決まり方 |
|---|---|---|
| 本番（Cloud Run。環境変数 `K_SERVICE` がある） | Claude だけ | 鍵が無い・`gemini`・`mock` の指定は、起動時に止める |
| 評価（`scripts/evals.sh`） | Claude | 別の API を一時的に立てる。鍵は、流すときに入力する（保存しない） |
| 手元の画面（開発コンテナも `compose.yaml` も `LLM_PROVIDER=auto` を渡す） | `ANTHROPIC_API_KEY` があれば Claude、無くて `GEMINI_API_KEY` があれば Gemini | どちらも無ければ、起動時に止める（模擬には落とさない） |
| 契約の検査・テスト | 模擬 | Go の API は、環境変数が無いときは `mock` |

| 対象 | 名前 | 意味 |
|---|---|---|
| api | `LLM_PROVIDER` | `auto`（鍵で決める。上の表）・`claude`・`gemini`・`mock`。ほかの値は、起動時に止める（`api/internal/config` の `Error`） |
| api | `ANTHROPIC_API_KEY` | Claude API の鍵（有料）。手元では任意 |
| api | `ANTHROPIC_MODEL` | 任意。空なら `claude-haiku-5-5` |
| api | `GEMINI_API_KEY` | Google AI Studio の無料キー。手元だけ。DocuNavi と同じ名前 |
| api | `GEMINI_MODEL` | 任意。空なら `gemini-3.5-flash-lite`（理由は [ADR 0003](decisions/0003-llm-provider.md)） |

- **鍵は、利用者が自分で登録する**（Infisical が正。`.env` は代わりの経路）。値は、この文書・コード・`compose.yaml`・`.env.example` に書かない。形が不正（空白・改行・全角文字を含む）なら、起動時に止める。モデル名は、英数字・`.`・`-`・`_` だけ。
- 鍵は、repr・ログ・例外・応答（`/api/health` を含む）に出さない。URL でなくヘッダーで送り、リダイレクトは追わない。接続先は、環境変数では変えられない。
- `compose.yaml` は、環境の値を api へ渡すだけ。`scripts/dev-up.sh` は LLM の鍵を作らず、`.env` に書かない。
- 依存: Claude は公式の `anthropic-sdk-go`、Gemini は標準ライブラリの `net/http`。

### 2.3 会話の履歴（ログイン中だけ）

位置づけ: **実装済み**（2026-11-25。API は `api/internal/store/history.go`・`api/internal/handlers/history.go`・`api/cmd/history-cleanup`、画面は §7.1）。決定の理由・選ばなかった案・未確認は [ADR 0006](decisions/0006-conversation-history.md)。土台のユーザー決定は「履歴は DocuNavi と同じ型（ログイン中だけ・サーバーに保存・サイドバーに一覧・削除は 2 段階）。ログインは任意で、ログインしていないときは今までどおり画面の中だけの会話」。画面は §7.1、API の形は §4.4、表は §4.3。本文の〔J1〕〜〔J7〕の印は、**ユーザー決定ではなく、起草者の判断**（異議があれば直す。一覧は ADR 0006）。印の無い項目のうち、ユーザーが決めたものは ADR 0006 の U1〜U10 に載る。

#### 2.3.1 目的と範囲

**目的:** ログイン中の人が、過去の会話を開き直して続きを聞け、不要な会話を自分で消せる。

**変えないこと（決定済み）:**

- ログインは任意。ログインしていないときは今までどおり、会話は画面の中だけで、開き直すと消える。**`conversation_id` を付けない要求は、ログインの有無に関わらず、今までと同じ**（API の応答・件数・機能。`Authorization` も見ない）。履歴を足して変わるのは、`conversation_id` つきの要求で保存するかどうかと、保存に伴う検査（ログイン・`auth_user` の存在・NUL・発言数の上限）だけ。
- ログイン前に画面の中でした会話は、ログインしても引き継がない（Google への往復で画面が作り直されるため。保存もしない）。
- 保存した会話を見られるのは、本人だけ。

**やること:** 保存・一覧・開き直し（続きを送れる）・本人による削除・1 人 50 件を超えた分の自動削除・保存期間を過ぎた会話の削除（運用者のコマンド）。

**やらないこと**（DocuNavi に無いので足さない）:

- 共有・公開の URL・検索・ピン留め・題名の編集・並べ替え・フォルダー・エクスポート・全部消すボタン・発言 1 件ずつの編集や削除。
- 一覧のページ分け（DocuNavi も最大 50 件の 1 ページ。TownScan は保存を 50 件に収めるので、一覧に出ない会話は無い）。
- LLM による題名づくり。
- 未ログインの会話の保存（サーバーにも、ブラウザーの `localStorage` にも置かない）。
- 複数の端末・タブへの即時の反映（別のタブで消した会話は、画面を読み直すまで一覧に残る）。

**TownScan 固有でやらないこと:** 拡大ビュー（§7。地図・グラフ・写真の比較）の回答ごとの「画面の状態」（選んだタブ・絞り込み・選んだ候補・強調・寄せ先）の保存。会話の中身（回答の `results`）から導けるものだけ、開き直したあと、その回答をはじめて図に出すとき・はじめて開くときの早いほうで決める（§7「拡大の単位は、回答 1 件」・§7.1.5）。

**用語:** DocuNavi の `thread` は、LangGraph の用語（`thread_id`）に由来する。TownScan は LangGraph を使わず、画面・仕様書が「会話」なので、API・表は **`conversation`** と呼ぶ。対応は `thread_id` ↔ `conversation_id`、`/threads` ↔ `/api/conversations`。

**数字・件数・座標:** 保存する `results` は、サーバーが作った値だけ（画面から送らせない。§2.3.4）。開き直すとき、画面は値を作り直さず、保存された値を描く。画面に出す固定の文（案内・注意書き）は、LLM が書くものではない。

#### 2.3.2 表の設計

DDL と置き場は §4.3。

- **主キーは `(user_id, id)`。** `id` は画面が作る（§2.3.4）ので、別の人が同じ `id` を使っても、別の会話になる（衝突も、他人の会話の存在の確認もできない）。DocuNavi の `<利用者 ID>:<thread_id>` と同じ効果を、連結した文字列ではなく列で持つ。
- **外部キーは `auth_user.id`（制約名 `conversations_user_fk`。`ON DELETE CASCADE`）。** 利用者の行が消えれば、会話も発言も消える（§2.3.7）。`auth_` の表は、これまでどおり web だけが書く。API は、履歴のために **`auth_user.id` の存在だけ**を読む（`SELECT EXISTS … WHERE id = $1`。ほかの列は読まない。§2.1）。JWT は有効でも `auth_user` に行が無いとき（消された直後の 15 分間など）の**書き込み**（`conversation_id` つきの chat）は、**LLM を呼ぶ前**の存在の確認で **401** にする（§2.3.3・§2.3.4）。保存の段で外部キー違反（SQLSTATE 23503）になるのは、その確認の直後に行が消える競合だけで、**制約名が `conversations_user_fk` のときだけ 401**。読み取り（一覧・発言の取得・削除）は、行を確かめず、空・404 のままでよい（`auth_user` を余計に読まない）。
- **`title` は作るとき 1 回だけ書く**（作るときの要求の最後のユーザー発言から。ふつうは最初の質問。§2.3.4）。DocuNavi は表に列が無く、一覧のたびに最新のチェックポイントを読み出して題名を作る。TownScan は自前の表なので、発言を読まずに一覧を引ける。規則は §4.4 の「履歴の題名」（空白をまとめ、40 文字まで、超えたら 39 文字＋「…」）。`CHECK` の 1〜40 は、その結果。**題名が空になったら**（§4.4 の空白の集合をそろえれば起きない。防御として）「（題名なし）」にする（DocuNavi と同じ）。
- **`results`・`tool_calls` は jsonb で、回答が作ったものをそのまま持つ。** TownScan の回答の本体は `results`（件数・表・地図・写真）で、画面はこれを描く。DocuNavi のように本文から再構成せず、保存する。数字・件数・座標は、サーバーが作った `results` の値だけが残る（画面から送らせない。§2.3.4）。jsonb は、キーの順・空白・数値の書き方を正規化するので、読み戻した値は「JSON として等しい」（値は同じで、キーの順は保証しない）。
- **`run_created_at` は、回答を作るときに読んだ run の `runs.created_at`**〔J4〕（回答を作った run をそのまま写す。保存の直前に読み直さない）。開き直した会話で、「その回答が、いまの解析結果に基づくか」を見分けるために使う（§7.1.5）。`results` の `provenance.run_id` だけでは、同じ `run_id` を後処理し直して読み込み直したとき（ローダーは同じ `run_id` の行を消して入れ直す）に見分けられない。
- **索引は `conversations_user_updated_idx` だけ**（一覧と、1 人 50 件の整理の用）。発言は主キーで足りる。保存期間の掃除（`updated_at` の古い順）には索引を足さない（件数が小さい間は不要。大きくなったら足す）。
- **`content` の長さに `CHECK` は付けない。** ユーザーの発言は API が 2000 文字までに検査する。回答の文は、LLM を使うと 1000 文字までに切る（§4.5）が、模擬モデルの文の最大は確かめていない。
- **NUL（U+0000）は保存できない**（`text` は SQLSTATE 22021、`jsonb` は 22P05 で失敗する。一般知識。この環境で DB を触って確かめてはいない）。`conversation_id` つきの chat は、NUL を含む `content` を **LLM を呼ぶ前に 422** で断る（§2.3.4）。
- 時刻の更新（`updated_at`）は `clock_timestamp()` で書く（`now()` はトランザクションの開始時刻で、同じ会話への同時の書き込みが後から来ると、時刻が逆戻りしうるため）。

#### 2.3.3 書き込み・掃除の SQL の形

**LLM を呼ぶ前**（読み取りだけ。ロックを持たない）: 1 つの `SELECT`（副問い合わせ 2 つ）で、`EXISTS (SELECT 1 FROM auth_user WHERE id = $1)` と `count(*)`（`conversation_messages` の `user_id = $1 AND conversation_id = $2`）を読む。行が無ければ 401、保存済みが 499 件以上（もう 1 往復＝2 件を足すと 500 件を超える）なら 422 `conversation_full`（§2.3.4）。

**保存**（回答を作り終えてから、**1 つのトランザクション**。LLM を待つあいだ、ロックを持たない）:

1. `SELECT pg_advisory_xact_lock(704218002, hashtext($1))`〔J3〕（`$1` は `user_id`。同じ人の保存を順に並べる。1 人 50 件の整理が、同じ人の別の保存と鍵を取り合って、行のロックの待ち合い（デッドロック）にならないようにする。`schemaLockKey`（704218001。`api/internal/store/schema.go`）とは別の値）。
2. `INSERT INTO conversations (user_id, id, title, created_at, updated_at) VALUES ($1, $2, $3, clock_timestamp(), clock_timestamp()) ON CONFLICT (user_id, id) DO UPDATE SET updated_at = clock_timestamp()`（**行の作成と、既存の行のロックと更新を、1 文で原子的に行う**。`title` は、作るときだけ入り、既存の行では変えない。新しい行も `clock_timestamp()` で書くので、`created_at` ≤ `updated_at` が常に成り立つ）。「無ければ作る（`DO NOTHING`）→ 別の文でロック」にしない: その間に別の `DELETE` が入ると、次の発言の挿入が `conversation_messages_conversation_fk` の外部キー違反（同じ SQLSTATE 23503）になり、「利用者の行が無い」と取り違えて 401 にしてしまう。
3. 次の `seq` を決める（`SELECT count(*), coalesce(max(seq), -1) + 1 …`。行がロック済みなので、同時の書き込みと重ならない）。件数が 499 以上なら、ここで巻き戻して 422 `conversation_full`（LLM を呼ぶ前の確認をすり抜けた競合。発言は 2 件ずつ入るので、ふつうの件数は偶数で、上限は 500）。
4. ユーザーの発言と回答の 2 行を入れる（`seq` は 0 から。2 行で `n`・`n+1`。回答に `run_created_at`）。
5. **1 人 50 件の整理:** `DELETE FROM conversations WHERE user_id = $1 AND id <> $2 AND id IN (SELECT id FROM conversations WHERE user_id = $1 ORDER BY updated_at DESC, id ASC OFFSET 50)`（発言は `CASCADE`。いま保存した会話は先頭で、`id <> $2` でも守るので、消えない。50 は一覧の上限と同じ定数）。
6. コミット。

**エラーの分け方**〔J1〕（Go の `store.classify`。`api/internal/store/errors.go` に合わせる）: DB に届かない類（SQLSTATE のクラス 08・40・53・54・57・58・F0、接続・タイムアウト）は 503 `db_unavailable`。それ以外（表が無い 42P01・`CHECK` 違反 23514・値の不正 22xxx・上で言う `conversations_user_fk` 以外の 23503 など）は、コードか環境の誤りなので **500 `internal_error`**（`handlers` の `fail` と同じ。原因は載せない）。401 にするのは、`PgError` の `Code == "23503"` かつ `ConstraintName == "conversations_user_fk"` のときだけ（決定）。

**保存期間の掃除:** `DELETE FROM conversations WHERE updated_at < now() - make_interval(days => $1)`（発言は `CASCADE`）。先に同じ条件で件数だけ数える（既定）。値はすべて、パラメータで渡す（文字列を連結して SQL を作らない）。

#### 2.3.4 保存の動き（`POST /api/chat` の `conversation_id`）と、検査の順

**決定: DocuNavi と同じく、サーバーが回答と一緒に保存する。** 要求は、任意の `conversation_id`（`^[A-Za-z0-9_-]{1,128}$`）を受ける。

```json
{"messages": [{"role": "user", "content": "…"}], "conversation_id": "5b0c…"}
```

| 要求 | 動き |
|---|---|
| `conversation_id` が無い（または `null`） | **今までと同じ。** `Authorization` を見ない。保存しない。応答も同じ（既存の契約・`contract/test_auth_independence.py` は変わらない） |
| `conversation_id` がある | 下の順に検査する（本文・NUL → ログイン → `auth_user` の存在 → 発言数の上限）。通れば、今までと同じ回答を作り、**その回答と、要求の最後のユーザー発言（`messages` の末尾）を、本人の会話 `conversation_id` に追記する**（無ければ作る。題名は、作るときの最後のユーザー発言から。**保存するのは、この 1 往復だけ**で、`messages` の前の発言は保存しない）。応答の形は変えない（`{message}` のまま） |
| `conversation_id` が `""`・形が違う | 422（`["body","conversation_id"]`）。DocuNavi は空文字を「無し」と読むが、それは古い呼び出しとの互換のためで、TownScan には無い |

**検査の順:**

- 一覧・発言の取得・削除: ログイン（401・503）→ `conversation_id` の形（422）→ 会話の有無（404）。ログインしていない人には、形が正しいかも分からせない。
- `POST /api/chat`（`conversation_id` つき）: **本文**（形・空でない最後の user・`conversation_id` の形・NUL。422）→ **ログイン**（401・503）→ **`auth_user` の存在**（401）→ **発言数の上限**（422）→ 回答の作成 → 保存。**これらはすべて LLM を呼ぶ前に済ませる**（拒否された要求で課金しない）。本文が先なので、本文が不正なら、未ログインでも 422。
- `POST /api/chat`（`conversation_id` なし）: 今までと同じ（本文の 422 → 回答）。
- 順序が、3 経路（ログインが先）と chat（本文が先）で逆なのは、chat が既存の契約（本文の 422 は、ログインの有無に依らない）を保つため。

**そのほかの動き:**

- 回答の中身は、`conversation_id` の有無で変わらない（同じ質問・同じ模擬モデルなら、同じ `message`）。**例外は、保存できない入力の NUL だけ**（`conversation_id` つきは 422、無しは今までどおり通る）。
- **NUL:** `conversation_id` つきの chat は、`messages` のどの `content` にも NUL（U+0000）を許さず、LLM を呼ぶ前に 422 にする（保存が SQLSTATE 22021・22P05 で失敗して 500 になり、LLM の費用だけが掛かるのを避ける）。取り除いて保存する案は採らない（保存する値を作り替えない）。回答の側（LLM の出力）の NUL は ADR 0006 の未確認。
- **文脈は、これまでどおり要求の `messages`（末尾 20 件だけ使う）から作る。** 保存した発言から文脈を組み直さない（未ログイン〔`messages` から作る〕とログイン中〔保存から作る〕で、文脈の作り方が 2 つになるのを避ける。保存は副作用だけにする）。画面が全履歴を送る現行の作りは、そのまま（画面側の上限は 40 件で、API は 500 件まで受ける）。
- **保存しないとき:** 回答が失敗した往復（LLM の 502・検証の 422・認証の 401/503）は、何も保存しない。画面も、失敗した発言を次の質問の履歴に含めない（`frontend/components/chat/history.ts`）ので、そろう。
- **保存に失敗したとき**（DB の書き込みの失敗）は、**回答を返さず**、DB に届かない類は `503 db_unavailable`、それ以外の想定外は `500 internal_error`（§2.3.3）〔J1〕。回答だけ見えて履歴に無い食い違いを作らない。TownScan の `POST /api/chat` は、もともと DB から結果を作るので、DB が使えなければ同じく 503 になる。決定（ユーザー）は「DocuNavi と同じく、回答を返さず 503」。DocuNavi は保存先の例外をすべて 503 にする。すべて 503 にそろえたいなら、保存の段で包む規則 1 つに直す。
- **保存を飛ばした会話の整合（画面の規則。§7.1.7）:** 401・503（ログインの確認）で、`conversation_id` を外して送り直した往復は、保存されない。その会話で、次の質問に `conversation_id` を付け直すと、保存済みの会話に**欠けた往復**ができ、開き直すと画面で見た会話と食い違う。そこで、**保存を 1 度でも飛ばした会話では、それ以降の送信にも `conversation_id` を付けない**（決定。API の側で件数を比べる案は採らない: 画面の履歴は、失敗した発言・40 件の切り詰めで、保存済みの件数とずれるため）。
- **同じ発言が 2 回並びうる:** 通信が切れて画面が失敗と見たが、サーバーは保存していた場合、「もう一度送る」で同じ質問が 2 回保存される。重複を弾く仕組み（冪等キー）は足さない（DocuNavi にも無い。未確認: DocuNavi が同じ場面でどうなるか）。
- **`conversation_id` を画面が作る:** 保存するかを `conversation_id` の有無で決めるため、サーバーが「無ければ作って返す」（DocuNavi の方式）にすると、ログイン中の要求の既定が変わり、「`Authorization` を見ない」既存の契約と衝突する。画面が、ログイン中の新しい会話の最初の送信で `crypto.randomUUID()`（小文字 36 文字。上の規則に合う）を作る。他人の ID を知っても何もできない（主キーが `(user_id, id)`）ので、画面が決めてよい。

#### 2.3.5 上限

| 項目 | 値 | 備考 |
|---|---|---|
| 一覧の件数 | 50 | DocuNavi の値（`MAX_THREADS`）と同じ |
| 題名 | 40 文字まで・超えたら 39 文字＋「…」（コードポイントで数える） | DocuNavi と同じ（`MAX_TITLE_LENGTH`） |
| 質問 1 件 | 2000 文字。Go の API は、NFKC に正規化したあとの長さでも数える（正規化の前の数え方も残す） | 既存の上限（`api/internal/chat` の `MaxMessageChars`）。DocuNavi も同じ |
| 会話 ID | 128 文字・`^[A-Za-z0-9_-]+$` | DocuNavi と同じ（表の `CHECK` にも入れる） |
| 要求に含める発言の数 | API は 500 件まで（`maxChatMessages`。既存）。画面は 40 件（`MAX_MESSAGES`。既存）。文脈に使うのは末尾 20 件（`ContextMessages`。既存） | 既存のまま |
| 1 会話の発言数 | **500 件（決定）。** 超えたら 422 `conversation_full`（LLM を呼ぶ前に数え、保存のトランザクションの中でも数え直す）。1 往復で 2 件増えるので、保存済みが 500 件の会話に、続きは送れない | **根拠は、既存の `maxChatMessages`（1 要求の入力の上限）の流用で、保存の大きさ・読み出しの大きさからは導いていない。** DocuNavi には上限が無いが足す。TownScan は `results` を丸ごと持つ。1 回の `map_focus` だけで候補 ID を最大 5000 件（`defaultMaxFocusIDs`）含みうる。ID 1 件を約 20 バイトと見積もると、1 回で約 100 KB、回答 250 件がすべてそうだと 1 会話で約 25 MB（`GET …/messages` の応答の大きさ）になりうる（実測ではなく見積もり）。実データは候補が少なく（ADR 0005 の実測は 18 候補）、この大きさにはならない見込み。バイト数や `results` の上限は、初版では足さない（実測のあとに決める） |
| 1 人あたりの会話の数 | **50 件（決定）。** 保存時に、50 件を超えた分を古い順（更新が古い順）に消す（§2.3.8） | 一覧の上限（50）と、保存の上限をそろえる。一覧に出ない会話を、本人が消せないまま溜めない。DocuNavi には上限が無い |
| 保存期間 | 最後の動きから 7 日（決定） | §2.3.8 |

#### 2.3.6 JWT をブラウザーからどう渡すか

TownScan のブラウザーは、同じオリジンの `/api/*` を呼び、`frontend/proxy.ts` が API へ転送する（`/api/auth/*` だけ web 自身が受ける）。履歴の API は `Authorization: Bearer` が要り、画面は `frontend/lib/auth-token.ts` で JWT を取って付ける。

**決定: DocuNavi と同じく、ブラウザーが `GET /api/auth/token`（Better Auth の jwt プラグインの経路。Cookie のセッションがあれば `{token}` を返す）で JWT を取り、`Authorization: Bearer` で送る。**

- 新しい依存は無い（`better-auth` は入っている。`fetch('/api/auth/token')` で足りる。DocuNavi は `better-auth/client` の `$fetch('/token')` を使う）。経路の追加も無い（`frontend/app/api/auth/[...all]/route.ts` がすべて Better Auth に渡す。`disabledPaths` は `/update-user` だけ）。
- トークンは**メモリにだけ**置く（`localStorage`・`sessionStorage`・URL・ログに出さない）。期限（JWT は 15 分）の **60 秒前**になったら取り直す（DocuNavi の `REFRESH_MARGIN_SECONDS`）。同時に何本の要求があっても、取りに行くのは 1 回。
- API が 401 を返したら、**1 回だけ**取り直して送り直す（DocuNavi の `createAuthedFetch`）。それでも 401 なら、ログインが切れたと見る（§7.1.7）。トークンを取れなかったのが通信の失敗・5xx のときは、ログアウトとは見ない（再試行を促す）。**chat の 401 も同じ。** 401 は LLM を呼ぶ前に返る（§2.3.4・§4.4。保存の段の 401 は、存在の確認の直後に行が消える競合だけ）ので、この再送で LLM が余分に呼ばれることは、ふつうは無い（§7.1.7）。
- ログインの有無は、サーバーの layout が `currentUser()` で 1 回だけ決める（`frontend/app/(site)/layout.tsx`）。その真偽値を、画面のコンテキストへ渡す。ログインしていなければ、`/api/auth/token`・`/api/conversations` を**一度も呼ばない**。

#### 2.3.7 認可と個人情報

**本人だけ:**

- 利用者は、**検証に通った JWT の `sub` だけ**から決める。`sub` は `[A-Za-z0-9_-]{8,64}`（`api/internal/auth` の `sub` の規則）。要求の本文・クエリ・パスの値は使わない。
- すべての問い合わせの条件に `user_id = $sub` を入れる。会話は `(user_id, id)` で引くので、他人の `id` を知っていても、別の（存在しない）会話として扱われる。**無い会話と他人の会話は、同じ 404 で、本文も同じ**（存在を確かめさせない。DocuNavi と同じ）。
- 他人と同じ `conversation_id` で `POST /api/chat` しても、他人の会話には届かない（自分の会話が新しくできる）。
- SQL は、パラメータで渡す。応答・ログに、例外の文字列・接続先・SQL を出さない。
- 履歴の API は、Cookie を見ない（`Authorization: Bearer` だけ）。Cookie を使う認可ではないので、別のサイトからの要求で動かされる心配（CSRF）は無い。
- 本人が消せる範囲と、保存される範囲は、一致する（保存は 1 人 50 件で、一覧もその全部。§2.3.8）。

**ログ:**

- **質問の本文・回答の本文・題名・`results` を、ログに出さない**（TownScan は、すでに LLM の失敗でも、種類・ステータス・理由の定数だけを出す。§4.5）。履歴の処理の失敗は、種類（`store.Kind`。例外の型と SQLSTATE）だけを出す。
- **生の利用者 ID・会話 ID を、ログに出さない**〔J2〕（緩める案は、会話 ID は秘密ではないので `AccessLog` を直さず、利用者 ID・ハッシュを会話 ID と同じ行に出さない、という規則にする）。Go の API のアクセスログ（`api/internal/httpx/middleware.go` の `AccessLog`）は、**生のパス（`r.URL.Path`）を記録しない**（`/api/conversations/{会話 ID}` の経路で、会話 ID がそのままログに出るため）。ルーターが合わせたルートのテンプレート（`/api/conversations/{conversation_id}`・`/api/candidates/{candidate_id}` など）を `%q` で記録し、どのルートにも合わなかった要求は `?` にする（DocuNavi の `[計測] DB` ログが `scope["route"].path` か `?` を出すのと同じ）。合ったパターンは、`AccessLog` が要求の文脈に入れた入れ物（`routeHolder`）へ、ルーターが書く。検査は `api/internal/httpx/httpx_test.go`。
  - 利用者を区別する必要があれば、ハッシュ（DocuNavi は `sha256("docunavi:" + ID)` の先頭 16 桁。TownScan は接頭辞を `townscan:` にする）。
  - **DocuNavi との違い:** DocuNavi の `[計測] DB` ログは、ルートのテンプレートで ID を載せないが、チャットの計測ログ（`session_id`）と失敗・切断のログは、生の `thread_id` を出す（`thread_id` は検証済みの文字列で、秘密ではない扱い）。TownScan は、会話 ID が `(user_id, id)` の主キーの一部で、他人の ID を知っても何もできない（秘密ではない）が、本人の会話を特定する識別子なので、念のため、ログには出さない（DocuNavi より厳しい）。
- **アクセスログ以外**に、会話 ID を出さない（履歴の失敗のログにも含めない）。Go のテストで、ログを捕まえて確かめる（§8 の E9）。

**削除で本当に消える:**

- 本人の削除は `DELETE`（物理削除）。会話・発言が、DB の現行のデータから消える。「消した印」だけを付ける作りにしない。保存時の 50 件の整理と、保存期間の掃除も、同じ物理削除。
- 利用者の行（`auth_user`）が消えれば、`CASCADE` で会話・発言も消える。TownScan に、利用者を消す画面は無い（`/update-user` も閉じている）。運用者が消すときは、`auth_user` の行を消せば足りる。
- 同じ ID でもう一度話しかけても、前の発言は戻らない（新しい会話として始まる）。
- **残りうるもの（確かめていない）:** Postgres は、消した行の領域を、自動の掃除（autovacuum）が回収するまで、ディスク上に残しうる（一般知識。今回の調査ではない）。DB のバックアップ・ダンプからは消えない。TownScan の docs・scripts・`api/` には、DB のバックアップの手順が見当たらない（`git grep`。CLAUDE.md の `backups/` の中身は読んでいない）。バックアップを作るようになったら、保存期間と合わせて決める。
- ログアウトしても、保存した会話は消えない。「全部消す」操作は作らない（上限と保存期間が消す）。

#### 2.3.8 保存期間と件数の上限

- **保存期間（決定）: 最後の動きから 7 日**（`updated_at` で決める。開いて見るだけでは更新しない。DocuNavi の方針と同じ値・同じ決め方）。
- **掃除は、Go の保守コマンド**（`api/cmd/history-cleanup`。DocuNavi の `app.history_admin` と同じ形）。`--older-than-days N`（N は 1 以上。既定 7）。**既定は件数の表示だけで、何も消さない。`--apply` を付けたときだけ消す。** 表示は件数だけで、利用者 ID・会話 ID は出さない。終了コードは 0（完了）・1（DB の失敗）・2（使い方の誤り・接続先が未設定）。Python ではなく Go にする理由: 履歴の表を読み書きするのは API の仕事で、同じ業務ロジック（表の定義・削除の規則）を 2 つの言語に置かない（ADR 0005）。新しい言語・依存・サービスは足さない（Go の標準ライブラリと、API が使う `pgx` と `internal/store` を使う）。
- **件数の上限（決定）: 保存時に、1 人あたり 50 件を超えた分を古い順に消す**（§2.3.3 の 5。一覧の上限 50 と同じ定数）。
  - **理由:** 一覧は新しい 50 件だけで、51 件目以降は画面に出ない。本人は、画面から ID を得る手段が無く、それらを消せない。掃除は手で流す（下）ので、「本人が消せる」「保存期間 7 日」だけでは保証にならない。保存を 50 件に収めれば、一覧に出る会話が保存の全部で、本人が消せる範囲と一致し、画面に出ない会話が溜まらない。
  - **効き方:** 保存のたびに効く（定期実行に依らない）。いま保存した会話は先頭なので、消えない。別のタブで開いている古い会話は、次の保存で消えうる（開き直しの 404。§7.1.4 の 5）。
- **保証できるのは、件数（50 件）のほう。** 7 日は目安: DocuNavi は Cloud Scheduler＋Cloud Run Job（週 1 回）だが、TownScan はローカルだけで、定期実行の仕組みが無い。当面は手で流す。**期限を過ぎた会話は、コマンドを流すまで残る**（API は、期限を理由に隠さない。DocuNavi も同じ）。公開（P7）の前に、実行の仕組みを決める（ADR 0006 の未確認）。
- DocuNavi の保守コマンドにある `--thread-id`（1 件を運用者が消す）は、足さない（本人の削除は API で、利用者ごと消すなら `auth_user` の行を消す）。

**承認の関門**（それぞれ別に承認を得る。前の承認は次に及ばない）: `history.sql` の変更を main へ入れること（次の API の起動で、すでにあるボリュームの DB に流れる。マージの前に、適用先の DB と影響を示す）・`api/cmd/history-cleanup` を実際に `--apply` で流すこと・本番への配備。Python のローダー（`python -m pipeline.load`）の `apply_schema` は、この表を作らない（使わない）。

## 3. ディレクトリと担当

担当の呼び名（§4.1・§8）: 「メイン」は、Claude Code のメインのセッション（外部への通信、Colab の出力の配置、実データと Chrome での確認を受け持つ）。「統合」は、部分ごとの成果を組み合わせる役。ほかは、部分の名前。

| 場所 | 内容 |
|---|---|
| `pipeline/` | 後処理（ベクトル化・正解の建物データ（任意）の読み込み・評価・差分と 3 分類・地区名）。出力は §4.1 |
| `pipeline/colab/` | Colab 側の推論スクリプト |
| `pipeline/load.py`・`pipeline/sql/` | DB へのローダー（`python -m pipeline.load`）と DB スキーマ（`schema.sql`・`auth.sql`） |
| `api/` | Go の API（ADR 0005）: DB の読み取り・ツール・チャット（Claude・Gemini・模擬モデル）・画像切り出し・認証・会話の履歴 |
| `frontend/` | Next.js（App Router・TypeScript）。`frontend/Dockerfile` を含む |
| `contract/` | API の契約の検査（HTTP だけで叩く） |
| `evals/` | 実 LLM のツールの選び方の評価 |
| `compose.yaml`・`.devcontainer/`・`.env.example`・`scripts/` | 起動（`dev-start.sh`・`dev.sh`・`dev-up.sh`）と検査（`verify.sh`・`test-go.sh`・`test-contract.sh`） |
| `.github/` | CI（`verify.sh repo` だけ） |
| `data/townscan/` | 実行時データ（gitignore 済み。Git に入れない） |

## 4. データの契約

### 4.1 ディスク（`data/townscan/`）

```
data/townscan/
  tiles/{year}/{x}_{y}.png            写真タイル 256×256 RGB（z18。IGN の公開タイル配信の BD ORTHO（2014 年・2024 年）。Colab が取得したものを持ち帰る）
  tiles/2018/・tiles/2021/            間の年の写真（形は同じ。§5.2）
  tiles/2024_z19/{x}_{y}.png          パネルの写真 512×512 RGB（2024 年だけ。z19 の 2×2 枚を並べた、z18 の 1 枚と同じ範囲。約 0.2 m/px。モデルが見た写真の写し）
  fr2/colab/                          Colab の出力（メインが置く。fr2 は run のフォルダ名）
    meta.json                         モデル・版・正規化・タイル一覧・取得結果
    prob_{year}_{x}_{y}_s{100|150|200}.npy   建物の確率 float16 (H,W)。H=W=256×倍率（双三次で拡大して推論。fr2 は 2.0 倍だけ）
  mid1/colab/                         間の年（2018・2021 年）の推論の出力。形は fr2/colab と同じ（§5.2）
  fr2/out/                            後処理の出力（pipeline が作る。ローダーが読む）
    run.json                          {run_id, kind:"real"|"synthetic", created, model, params, tiles:[...], notes}
    areas.json                        [{id, z, x, y, bbox:[w,s,e,n], centroid:[lon,lat], name, ward, municipality, name_source}]
    buildings_2014.geojson / buildings_2024.geojson   建物ポリゴン（lon/lat）。properties: area_id, area_m2, prob_mean
    candidates.geojson                建物の候補（§5）
    eval.json                         評価（§6）
    panels.geojson                    パネル（§5.1）。`fr3` から。無い解析結果もある
```

- **FLAIR-HUB の推論（`pipeline/colab/infer_flairhub_app.py`。`fr2` は Colab の T4。解析結果 `fr2` から）:** GPU は NVIDIA を先に使い、無ければ Mac の GPU（MPS）を使う。どちらも無ければ止める。Mac では、デコーダの縮小（`AdaptiveAvgPool2d`）だけを CPU で計算する（割り切れない大きさを、PyTorch 2.14 の MPS が計算できない）。使った GPU は `meta.json` の `device` に残す。モデル・組み立て・正規化は §6.1 の比較（`infer_flairhub.py`）と同じ。地区の z18 タイル（256 px）を IGN の公開タイル配信から取得し（1 枚ごとに 0.5 秒あける。User-Agent は `research-client/1.0`）、PIL の双三次で 512 px にして建物の確率を出す。出力は `prob_{year}_{x}_{y}_s200.npy`・`tile_{year}_{x}_{y}.png`・`meta.json`（`model`・版・正規化・`layers`・`tiles`。`tiles` の順は、渡した地区の順。地区名の「その2」の番号がこの順で決まる）。**1 枚でも取得できないか、大きさが 256 px でなければ止める。** 1 回の実行は時間の上限（240 秒）で区切り、残りが 0 になるまで続きから流す（済んだ 1 枚ごとに取得の記録 `record_{year}_{x}_{y}.json` を置いて見分ける。この記録は持ち帰らない）。`meta.json` は、残りが 0 になったときだけ書く。後処理は `--fixed 2.0,0.6`。値は FOTBCD の val で選んだもの（§6.1 の比較の条件 `lowres`・倍率 1.0・閾値 0.6 に当たる。ここの「倍率」は 256 px に対する比で、§6.1 は 512 px に対する比）。`lowres` は FOTBCD の画像を縮小して作った条件。IGN の配信タイルでは、FOTBCD の val の県 92 の場所だけを測った（§6.1 の「アプリの写真で測る」）。
- 地区 = z18 タイル 1 枚。`id` = `z18-{x}-{y}`。範囲は Web メルカトルのタイル境界を lon/lat にしたもの。
- 地区名 = IGN の逆ジオコーダ（`https://data.geopf.fr/geocodage/reverse`）の応答から作る。`name` は通り名（`'` は `’` にする）、`ward` は市町村（県 92 の選んだ市町村はカタカナ。表に無ければ応答の名前）。同じ通り名の地区は、2 つ目から「その2」を付ける。**pipeline のコードは外部へ通信しない**（`geocode.py` は、取得済みの応答を受けて名前を作る関数と、取得用の関数に分ける。取得は外部への通信なので、メインが承認の範囲で実行する）。
- 面積 `area_m2` は、フランス本土では EPSG:2154（Lambert-93）で計算する（本土の外＝合成データでは EPSG:6670。`geo.metric_crs`）。

### 4.2 `candidates.geojson`

FeatureCollection。Feature の `id` は `c-{x}-{y}-{n}`（n は地区内の連番、面積の大きい順）。geometry は Polygon（lon/lat）。`properties`:

```
area_id, class ("confirmed_new"|"existing_omission"|"uncertain"), area_m2,
bbox [w,s,e,n], centroid [lon,lat],
evidence: { prob_2024_mean, ov_2014, prob_2014_p90, ov_kiban, edge_touch,
            ov_2018, ov_2021, first_year,     // この 3 つは、間の年を調べた解析結果だけ（§5.2）
            change_share },                   // 建て替えの候補だけ（§5.3）
reason: "new_absent_2014" | "present_2014" | "rebuilt" | "ambiguous" | "edge"
```

`reason` は上の 5 つだけ。面積 20 m² 未満の塊は §5 で**捨てる**ので、`candidates.geojson` に出ず、`"small"` は**出力しない**（pipeline の `diff` は、捨てる理由として内部でだけ使う）。ローダーは `"small"` も受理するが、これは余分に許しているだけで、pipeline は出さない。

### 4.3 DB（Postgres 17。拡張なし）

`runs(run_id pk, kind, created_at, model, params jsonb, notes)`・`areas(id pk, run_id, z, x, y, west, south, east, north, centroid_lon, centroid_lat, name, ward, municipality, name_source)`・`buildings(id bigserial pk, run_id, area_id, year, area_m2, prob_mean, geom jsonb)`・`candidates(id text pk, run_id, area_id, class, area_m2, west, south, east, north, centroid_lon, centroid_lat, geom jsonb, evidence jsonb, reason)`・`metrics(run_id pk, body jsonb)`・`panels(id bigserial pk, run_id, area_id, building_id null, candidate_id null, area_m2, prob_mean, geom jsonb)`（§5.1）。`class` は CHECK 制約。ローダーは冪等（同じ run_id を入れ直すと置き換える。トランザクション）。表示する現在の run は「最新の created_at」。

**会話の履歴の表 2 つ**（§2.3。**実装済み**。表 2 つの追加は承認済み〔ユーザー、2026-11-25〕。Go の API にだけ入れる）: `conversations(user_id, id, title, created_at, updated_at)`（主キー `(user_id, id)`。`user_id` は `auth_user.id` への外部キー `conversations_user_fk`・`ON DELETE CASCADE`）と、`conversation_messages(user_id, conversation_id, seq, role, content, results jsonb, tool_calls jsonb, run_created_at)`（主キー `(user_id, conversation_id, seq)`。`conversations` への外部キーで `CASCADE`）。置き場は **`api/internal/store/sql/history.sql`**（Go だけが使う表。`pipeline/sql/` には置かない。`TestSchemaMatchesLoaderCopy` の対象にしない）。Go の API はすでに `schema.sql`・`auth.sql` を `go:embed` し、起動のたびに `ApplySchema` で、1 つのトランザクション・1 つの鍵で適用する（`api/internal/store/schema.go`。冪等）。履歴の `historySQL` は、その並びの `authSQL` のあとに流す（`auth_user` を参照するため、順序が要る）。何度流しても同じになる形（`IF NOT EXISTS`）で、`DROP`・`TRUNCATE` は書かない。設計の説明・書き込みの SQL の形は §2.3.2・§2.3.3。

承認の関門は §2.3.8。

```sql
-- 会話の履歴（ログイン中だけ）。auth.sql（auth_user）のあとに流す。仕様: spec-prototype §2.3。
CREATE TABLE IF NOT EXISTS conversations (
    user_id     text        NOT NULL,
    id          text        NOT NULL CHECK (id ~ '^[A-Za-z0-9_-]{1,128}$'),
    title       text        NOT NULL CHECK (char_length(title) BETWEEN 1 AND 40),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, id),
    -- 名前を付ける（外部キー違反が、どの制約かを、Go が名前で見分ける。§2.3.3）
    CONSTRAINT conversations_user_fk FOREIGN KEY (user_id) REFERENCES auth_user ("id") ON DELETE CASCADE
);
-- 一覧と、1 人 50 件の整理: 本人の会話を、更新が新しい順に（同時刻は id の昇順）。
CREATE INDEX IF NOT EXISTS conversations_user_updated_idx ON conversations (user_id, updated_at DESC, id);

CREATE TABLE IF NOT EXISTS conversation_messages (
    user_id          text        NOT NULL,
    conversation_id  text        NOT NULL,
    seq              integer     NOT NULL CHECK (seq >= 0),
    role             text        NOT NULL CHECK (role IN ('user', 'assistant')),
    content          text        NOT NULL,
    results          jsonb,
    tool_calls       jsonb,
    -- 回答を作ったときに読んだ run の runs.created_at（サーバーが付ける。§7.1.5。run が無かった回答は NULL）
    run_created_at   timestamptz,
    PRIMARY KEY (user_id, conversation_id, seq),
    CONSTRAINT conversation_messages_conversation_fk
        FOREIGN KEY (user_id, conversation_id) REFERENCES conversations (user_id, id) ON DELETE CASCADE,
    -- ユーザーの発言は results・tool_calls・run_created_at を持たない。回答は、results・tool_calls を配列で持つ（空でもよい）
    CHECK (role = 'assistant' OR (results IS NULL AND tool_calls IS NULL AND run_created_at IS NULL)),
    CHECK (role = 'user' OR (results IS NOT NULL AND jsonb_typeof(results) = 'array'
                              AND tool_calls IS NOT NULL AND jsonb_typeof(tool_calls) = 'array'))
);
```

### 4.4 API（JSON。接頭辞 `/api`）

| メソッド・パス | 内容 |
|---|---|
| GET `/api/health` | `{status, db, llm:"claude"\|"gemini"\|"mock", llm_model?, run:{run_id, kind, created_at}, counts:{areas, candidates, buildings}}`。`llm` は使っているプロバイダー名。`llm_model`（モデル名）は `mock` でないときだけ付く。キーは出さない |
| GET `/api/areas` | 地区の一覧（`id,name,ward,bbox,centroid,counts:{confirmed_new,existing_omission,uncertain,total}`。パネルを調べた解析結果では `panels:{buildings, candidates:{…counts と同じ形}}` も） |
| GET `/api/candidates?area_id=&cls=&with_panels=true&sort=area_desc&limit=&offset=` | `{total, items:[CandidateSummary]}`。`with_panels` は `true` だけ（パネルがある候補だけにする。ほかの値は 422） |
| GET `/api/candidates.geojson?area_id=&cls=` | 地図用 FeatureCollection（properties に `id,class,area_m2,area_id,reason`。パネルを調べた解析結果では `has_panel` も） |
| GET `/api/candidates/{id}` | `CandidateDetail`（summary + evidence + 説明文のキー + 画像 URL〔写真を見せる年ごと。§5.2〕 + provenance。パネルを調べた解析結果では `panel`: `{area_m2}`、見つけていなければ null） |
| GET `/api/panels.geojson` | パネルの形の FeatureCollection（properties に `area_id,candidate_id\|null,area_m2`）。建物に結びついた物だけ（§5.1）。引数なし |
| GET `/api/candidates/{id}/image?year=2014\|2018\|2021\|2024&size=512&panels=true` | PNG。`panels` は任意で `true` だけ（2024 年の写真に、その候補のパネルの枠も描く）。候補の外接矩形に余白（約 20 m）を足した切り出しをタイルから作り、輪郭を描く。タイルの外へは出ない |
| GET `/api/areas/{area_id}/panels/image?size=512` | PNG（64〜1024）。地区の全体（切り出さない）の 2024 年の細かい写真（`tiles/2024_z19/`）に、パネルを見つけた建物とパネルの枠を描く |
| GET `/api/metrics` | `eval.json` の内容 + provenance。パネルを調べた解析結果では `panels:{model, model_revision, core_threshold, min_core_m2}` も |
| POST `/api/chat` | 入力 `{messages:[{role,content}], conversation_id?}`（`conversation_id` は任意。会話の履歴〔§2.3〕を保存するときだけ付ける）、出力 `{message:{role:"assistant", content, results:ToolResult[], tool_calls:[{name,args}]}}`（`conversation_id` の有無で変わらない） |
| GET `/api/me` | 任意のログイン（§2.1）の受け口。`Authorization: Bearer <JWT>` を検証し、`{sub, email, name, picture}` を返す |
| GET `/api/conversations` | 会話の履歴（§2.3）: 本人の会話の一覧。`Authorization: Bearer` が要る |
| GET `/api/conversations/{conversation_id}/messages` | 同上: 会話の発言（古い順） |
| DELETE `/api/conversations/{conversation_id}` | 同上: 会話を 1 件消す |

エラーは `{error:{code,message}}` と適切な HTTP ステータス。存在しない id は 404、不正な引数は 422。`POST /api/chat` で実 LLM（§2.2）が使えないときは **502** `{error:{code:"llm_unavailable", message:"いまは LLM が応答できません。少し待ってからもう一度お試しください"}}`（模擬には切り替えない。§4.5）。

`GET /api/areas/{area_id}/panels/image`（`api/internal/imaging/panels.go`）:

- 描くのは、パネルを見つけた建物の外周（白。縁 6 px・線 3 px）と、その上にパネルの外周（水色 `rgb(0,229,255)`。縁 7 px・線 4 px）。縁は `rgb(16,21,28)`。穴は描かない。MultiPolygon は、全部の部分の外周を描く。0 棟なら写真だけ。建物の外の形（§5.1）は描かない。
- エラー: 引数の誤り 422 → データが無い 503 → 地区が無い 404 `not_found` → パネルを調べていない解析結果 404 `panels_not_examined` → 写真が無い 404 `tile_not_found`。
- 形の座標は、チャットの結果に入れない（会話の履歴に座標がたまらない）。地図は `/api/panels.geojson` で読む。

`GET /api/candidates/{id}/image` の `panels=true`: 候補の輪郭の上に、その候補に結びついたパネルの外周を水色 `rgb(0,229,255)`（線 3 px・縁 `rgb(16,21,28)` 5 px）で描く。2024 年でない写真・パネルの無い候補・調べていない解析結果では、枠なしの同じ写真を返す（エラーにしない）。画面は、2024 年の写真にいつも付け、詳細の画面で外せる。

**パネルを調べていない解析結果**（`params.panels` が無い。`fr2` まで）では、上の `panels`・`has_panel`・`panel` の項目を出さない（0 や null と区別する）。`with_panels=true` と `/api/panels.geojson` は 404 `panels_not_examined`。

`GET /api/me`（§2.1 の JWT。ほかの入口は `Authorization` を見ない・ログインを要さない〔**例外: `conversation_id` つきの `POST /api/chat` と、履歴の 3 本。§2.3・下の「会話の履歴の API」**。`conversation_id` を付けない `POST /api/chat` は、今までどおり `Authorization` を見ない〕。**いまの機能は、ログインなしで今までどおり使える**）:

- 成功 200: `{sub, email, name, picture}`。`sub` は JWT の `sub`（必須）。`email`・`name`・`picture` は、JWT に無い・空・文字列でない・下の整形の規則に合わないときは `null`。応答に `Cache-Control: no-store`。
  - 整形の規則（実装は `api/internal/auth/identity.go`。`email`・`picture` は前後の空白を除いてから見る）: `picture` は、claim `picture`（無ければ `image`）が `https://` で始まる 2048 文字までのときだけ（それ以外は `null`）。`email` は、`@` を含む 254 文字までのときだけ（含まない・254 文字を超えるときは `null`）。`name` は、印字できない文字（制御文字のほか、全角空白・ゼロ幅の文字も）を除いて、100 文字までに切る（空になれば `null`）。JWT の `email_verified` は読まない。JWT の中身・`Authorization` の値は、ログにも応答にも出さない（ログに残すのは失敗の種類だけ）。
- **401** `{error:{code:"unauthorized", message}}`（固定の文。理由は返さない。`WWW-Authenticate: Bearer` を付ける）: `Authorization` が無い・`Bearer` でない・JWT が壊れている・署名が合わない・`alg` が ES256 でない・`aud`／`iss`／`exp`／`sub` が合わない（期限切れを含む）。
- **503** `{error:{code:"unavailable", message}}`: `AUTH_ISSUER`・`AUTH_JWKS_URL` のどちらかが無い、または URL の形が不正（ログインの設定が無い扱い。起動は止まらない。§2.1。JWT の有無を見る前に返す）、または JWKS を取りに行けず前に取れた鍵も無い。ほかの入口には影響しない。
- 使うのはアカウントのロジック（ログインの確認・JWT と JWKS の疎通の確かめ）だけ。チャット・地図・詳細・精度などの入口は、これを呼ばず、これに依存しない。

**会話の履歴の API**（§2.3。保存の動き・検査の順・上限は §2.3.4・§2.3.5）:

- **共通**: ログインは `Authorization: Bearer <JWT>`（§2.1。ES256・`iss`・`aud`・`exp`・`sub` を検査。`GET /api/me` と同じ検証）。**利用者は、検証に通った JWT の `sub` だけから決める**（本文・クエリ・ヘッダーの別の値は使わない）。エラーは既存の形 `{error:{code,message}}`。422 は `details`（`loc`・`msg`）も付く。`details[].loc` は**文字列の配列**（例 `["path","conversation_id"]`・`["body","conversation_id"]`）で、`message` の側が先頭の `loc` を `.` でつないだ形（例「引数が不正です（path.conversation_id）」。`api/internal/apierr`）。入力値は応答に出さない。履歴の保存先が使えないときの文に、例外の内容・接続先・SQL を含めない。
- **`Cache-Control: no-store`**: 3 本の API は、成功・失敗のどの応答にも（204・401・404・422・500・503 を含めて）付ける（人ごとに違う内容。`/api/me` と同じ）。ルーターが 3 経路に合わせたあとの応答だけが対象（経路もメソッドも合わない 404・405 は含めない）。`POST /api/chat` には付けない（既存のまま）。
- **`GET /api/conversations`**: 200 `{"conversations": [{"id": "5b0c…", "title": "候補は何件ありますか？", "created_at": "2026-11-25T01:02:03+00:00", "updated_at": "2026-11-25T01:05:09+00:00"}]}`。本人の会話だけ。**更新が新しい順、同時刻は `id` の昇順。最大 50 件。ページ分けは無い。** 保存を 1 人 50 件に収める（§2.3.8）ので、一覧に出ない会話は無い（上限は念のため）。`created_at`・`updated_at` は常に入る。表記（`+00:00` か `Z`）は固定しない（同じ時刻であればよい）。クエリは受けない。会話が 1 件も無ければ `{"conversations": []}`。
- **`GET /api/conversations/{conversation_id}/messages`**: 200 `{"messages": [{"role": "user", "content": "新規出現の候補は何件ありますか？"}, {"role": "assistant", "content": "…", "results": [ … ], "tool_calls": [ … ], "run_created_at": "2026-11-24T03:00:00+00:00"}]}`。`seq` の昇順（古い順）。ユーザーの発言は `{role, content}` だけ。回答は、**その回答を返した `POST /api/chat` の `message` と、JSON として等しい値**（`content`・`results`・`tool_calls`。§4.5 の判別可能ユニオン。jsonb はキーの順・空白・数値の書き方を正規化するので、キーの順は保証しない）。保存のときに、値を作り替えない。**回答には、`run_created_at`（その回答を作ったときの run の `created_at`。run が無かった回答は null）が付く**（chat の `message` には無い、履歴だけの項目。§7.1.5）。DocuNavi の `sent_at`（質問の時刻）は足さない（TownScan の画面は、発言の時刻を出さない）。発言の数は、§2.3.5 の上限（500 件）まで。ページ分けは無い。開いて見る（`GET`）だけでは、`updated_at` を更新しない。
- **`DELETE /api/conversations/{conversation_id}`**: 204（本文なし）。会話と、その発言を物理的に消す（`DELETE`。印を付けるだけの削除ではない）。無い・他人は 404。二度目は 404。画面は、削除の 404 を成功として扱う（DocuNavi の `deleteThread` と同じ。すでに目的の状態になっている）。
- **履歴まわりのエラー**（上の共通の形）:

| 状態 | `code` | いつ | 文 |
|---|---|---|---|
| 401 | `unauthorized` | `Authorization` が無い・`Bearer` でない・JWT が不正・期限切れ・`aud`/`iss` が違う。**加えて、`conversation_id` つきの chat だけ:** JWT は有効でも、`sub` の行が `auth_user` に無いとき（LLM を呼ぶ前の存在の確認。保存の段で `conversations_user_fk` の違反になった競合も同じ。回答も保存も無い） | 「ログインしてください」（`/api/me` と同じ固定の文。`WWW-Authenticate: Bearer`） |
| 503 | `unavailable` | ログインの設定が無い・形が不正（検証より先に返す）。JWKS を取りに行けず、前に取れた鍵も無い | `/api/me` と同じ固定の文 |
| 503 | `db_unavailable` | DB に届かない（既存の変換。SQLSTATE のクラス 08・40・53・54・57・58・F0 と接続系。保存の途中の失敗も含む） | 既存の固定の文 |
| 500 | `internal_error` | 上以外の、想定外の DB のエラー（表が無い・`CHECK` 違反・`conversations_user_fk` 以外の外部キー違反など。§2.3.3）〔J1〕 | 既存の固定の文（原因は載せない） |
| 404 | `not_found` | 会話が無い、または**他人の会話**（区別しない。本文も同じ） | 「会話が見つかりません」（TownScan の既存の文「候補が見つかりません」の書き方に合わせた） |
| 422 | `validation_error` | `conversation_id` の形（`^[A-Za-z0-9_-]{1,128}$`）が違う。`conversation_id` つきの chat で、`messages` のどれかの `content` に NUL（U+0000）がある（`loc` は `["body","messages","<番号>","content"]`） | 既存の「引数が不正です（…）」 |
| 422 | `conversation_full` | 1 会話の発言数の上限（§2.3.5）。回答の作成の前に断る | 「この会話は長くなりすぎました。新しい会話を始めてください」 |

- **`POST /api/chat` の「空でない発言」の判定に使う空白の集合**（既存の 422。Go でも同じにする）: Python の `str.strip()`（`str.isspace()` と同じ集合）。この集合は、Go の `unicode.IsSpace` に、**U+001C〜U+001F を足したもの**（Python は真・Go は偽。両方の集合を全コードポイントで数えて確かめた: Python は 29 個、Go は 25 個で、差はちょうど U+001C〜U+001F の 4 個。Go は、ローカルの `docunavi-dev` イメージの Go 1.26.10 で、ネットワークなし・読み取り専用のマウントで流した）。Go の正規表現の `\s` は ASCII だけなので使わず、この関数で畳む。集合が食い違うと、「空でない」と判定された発言の題名が空になり、`CHECK` で DB のエラー（500）になる。
- **履歴の題名の規則**: 題名は、会話を作るとき 1 回だけ、作るときの要求の最後のユーザー発言から作る（§2.3.2）。上の空白の集合の連続（空白・タブ・改行・全角空白〔U+3000〕・NBSP〔U+00A0〕を含む）を半角空白 1 つにまとめ、前後は除く。40 文字（コードポイントで数える）までで、超えたら先頭 39 文字＋「…」。**空になったら**（上の集合をそろえれば起きない。防御として）「（題名なし）」にする。

### 4.5 チャットのツール結果（判別可能ユニオン。`type` で分ける）

```
Provenance = { source, photo_years:number[], model, metric?, run_id, run_kind, note? }
ToolResult =
 | { type:"count",   title, total, breakdown:[{key,label,value}], overall?:{total,uncertain}, held?:[{key,label,value}], before_panels?, split_buildings?, filter:{area_id?,area_ids?,cls?,with_panels?,scope}, provenance, area_ranking?:{areas_searched,areas_with_candidates,top:[{name,count}]}, tile_side_m }  // overall は filter.cls があるときだけ: 同じ地区の、分類で絞る前の全体と、うち未判定。held は未判定を数えて 1 件以上のときだけ: 理由（ambiguous・edge の順。0 件の行は無し）ごとの内訳。理由の合計が未判定の件数と合わないときは付けない。area_ranking と tile_side_m は下の「件数だけの回答の本文」。before_panels と split_buildings は下の「パネルがある候補」
 | { type:"table",   title, columns:[{key,label}], rows:[{id?, ...}], total, shown, filter:{area_id?,area_ids?,cls?,with_panels?,scope}, provenance }
 | { type:"compare", title, items:[{area_id,name,counts:{...}}], filter:{area_id?,area_ids?,cls?,with_panels?,scope}, provenance }
 | { type:"map_focus", title, bbox:[w,s,e,n], candidate_ids:string[], provenance }
 | { type:"detection_image", title, candidate_id, class, images:[{year,url}], caption, provenance }
 | { type:"accuracy", title, metrics:[{key,label,value|null,note}], provenance }
 | { type:"panel_count", title, total, photo_year, areas_searched, areas_with_panels, split_buildings, tile_side_m, panel_area_m2, photos:[{area_id,name,buildings,url}], filter:{area_id?,area_ids?,scope}, provenance }  // 下の「パネルを見つけた建物の数」
 | { type:"refusal", reason:"out_of_scope"|"no_photo_period"|"not_implemented"|"no_data"|"not_examined", message, suggestions:string[] }
```

- **`filter`（回答の条件）**: 地区が 1 つなら `area_id`、2 つ以上（区の指定など）なら `area_ids`、全地区なら両方とも無い。`cls` は、指定があるときだけ（`compare` では並べ替えの分類）。`with_panels` は、パネルがある候補だけにしたとき（true）だけ。`scope` は表示用の名前（例「ナンテール」「全地区」）で、常に付く（実装は `api/internal/chat` の `FilterInfo`）。市町村の名前になるのは、市町村全体を対象にしたときだけ（市町村だけの指定か、一緒に指定された地区が、その市町村の 2 つ以上の全地区とちょうど同じとき）で、それ以外の地区の指定は、市町村の地区が 1 つだけのときも、地区の名前にする（市町村も一緒に指定され、地区がそこに無ければ `no_data` で断る）。
- **数字は結果からだけ**: 返答文 `content` に出る数字は、`results` に含まれる値だけ。API 側に検査（`api/internal/chat/guard.go`）を置き、満たさない返答は返さず、数字を含まない固定の文（`SafeTemplate`）に替える（テストで確かめる）。文は、どの LLM でもコードが組み立てる（下の各項目）。
- **件数だけの回答の本文**（結果が `count` 1 件のとき。`api/internal/chat/text.go` の `renderCount`。模擬でも実 LLM でも同じ。[ADR 0013](decisions/0013-one-view-per-answer.md)）: コードが結果から組み立てる。
  - 1 文目は「（地区・区の指定があれば「○○で、」）{呼び名}は N 件です。」。呼び名は、分類の指定が無ければ「新しく建ったか、建て替わった可能性がある建物の候補」、`confirmed_new` は「モデルが 2014 年の写真では見つけていない候補」、`existing_omission` は「建て替わった可能性がある建物の候補」、`uncertain` は「判定できていない候補」（分類の名前と内訳は書かない）。分類を指定したときは「（候補は全部で M 件）」を添える。
  - `area_ranking`（2 地区以上を数えて 1 件以上のとき）: 対象の地区の数・候補がある地区の数と、`top`（件数の多い順・同数は名前順で、2 番目に多い件数の地区まで）。本文は「解析した S 区画（各約 100 m 四方）のうち W 区画にあり、最も多いのは A の n 件、次が B の m 件です。」。同じ件数は「A・B の各 n 件」。候補がある区画がすべて同じ件数なら「どの区画も n 件です」。1 位が 4 区画以上なら名前を並べず「最も多い区画は n 件です」、2 位が 4 区画以上なら 2 位を言わない。1 区画だけなら「…のうち、A の区画だけにあります。」、全区画なら「…のすべてにあり、」。
  - 1 地区の指定は「対象は、約 100 m 四方の区画です。」を添える（地区の名前は通り名だが、数えたのは通りの全体ではない）。0 件は「…はありません。」と、数えた範囲の 1 文。
  - `tile_side_m`（100）は、本文の数字の検査が結果の値として照合するための項目。「四方」は、数の検査で数と見なさない語に足した。
- **候補の一覧だけの回答の本文**（結果が `filter` のある `table` 1 件で、実 LLM のとき。[ADR 0013](decisions/0013-one-view-per-answer.md)）: コードが組み立てる（`renderListBrief`）。「（地区・区の指定があれば「○○で、」）{呼び名}は N 件です。」（呼び名は件数の本文と同じ。N は `total`）。`shown` が `total` より少なければ「一覧は、面積の大きい順の M 件です。」を添える。0 件は「…はありません。」。使い方の表（`filter` なし）と、模擬モデルの本文は変えない。
- **写真 1 件だけの回答の本文**（結果が `detection_image` 1 件で、実 LLM のとき。[ADR 0013](decisions/0013-one-view-per-answer.md)）: 結果の `caption`（地区・面積・輪郭の注記。`first_year` に年がある候補では「モデルが最初に見つけたのは Y 年の写真です（建った年ではありません）。」も）を本文にする。`images` は、写真を見せる年（§5.2）の順。どう選んだか（いちばん大きい、など）は言わない。画面は、本文にある説明をカードで繰り返さない。模擬モデルの本文は、候補の ID を書く（模擬の振り分けは、前の本文の ID で対象を引き継ぐ）。
- **精度 1 件だけの回答の本文**（結果が `accuracy` 1 件で、実 LLM のとき。[ADR 0013](decisions/0013-one-view-per-answer.md)）: コードが組み立てる（`renderAccuracyBrief`）。評価用の地区の物体単位 F1（写真の年を添える。値が無ければ「まだ測っていません」）と、新築の再現率（値が無ければ「まだ測っていません」）を必ず言う。出どころ（provenance）は、評価の結果に `holdout` があるかで分け、無ければ「測った値」と言わない。合成データは、その旨を添える。ほかの数字はカードが出す。模擬モデルの本文は変えない。
- **お断り 1 件だけの回答の本文**（結果が `refusal` 1 件で、実 LLM のとき。改訂 28。[ADR 0013](decisions/0013-one-view-per-answer.md) の追記）: 結果の `message`（断る理由）を本文にする（模擬モデルと同じ形）。画面は、本文にある理由をカードで繰り返さない。
- **比較・地図・使い方の回答の本文**（実 LLM のとき。`composeBrief`。[ADR 0022](decisions/0022-claude-chat-model.md)）: 比較は「{呼び名}が最も多いのは、A の n 件です。」（同じ件数は「A・B の各 n 件」。4 地区以上が同じなら、件数だけを言う）。地図は「候補を地図に表示します。」（0 件は「該当する候補はありません。」）。使い方は、模擬モデルと同じ文。
- **パネルを見つけた建物の数**（`count_panels`。引数は地区・市町村だけで、省くと全地区。[ADR 0018](decisions/0018-panel-answers.md)）: `panels` のうち、対象の地区で `building_id` がある行を数える（§5.1）。
  - `split_buildings` は、`params.panels.split` の組のうち、両方の地区が対象に入っている数。`panel_area_m2` は、面積の合計を整数に丸めた参考値。`photos` は、パネルを見つけた地区だけ（多い順、同数は名前の順）。**1 地区だけを聞かれたときは、0 棟でもその地区を入れる。**
  - `provenance` は、写真の年が 2024 年だけ、`model` がパネルのモデル、`note` が「このアプリの写真での検出の正しさは測っていない。」。
  - **調べていない解析結果**（`params.panels` が無い。`fr2` まで）は、0 棟にせず `not_examined` で断る。順序は、地区の解決 → 調べたか → 数える。
- **パネルの数だけの回答の本文**（結果が `panel_count` 1 件のとき。`renderPanelCount`。模擬でも実 LLM でも同じ）: コードが組み立てる。1 文目は「（地区・市町村の指定があれば「○○で、」）モデルが 2024 年の写真から太陽光パネルを見つけた建物は N 棟です。」。
  - 2 地区以上: 「解析した S 区画（各約 100 m 四方）のうち、W 区画で見つけました。」（全部なら「…のすべてで見つけました。」）。1 地区: 「対象は、約 100 m 四方の区画です。」。
  - `split_buildings` が 1 以上なら「区画の境で切れた M 棟は、両方の区画で数えています。」。
  - 終わりに、1 棟以上なら「見まちがいや見落としがありえます（検出の正しさは測っていません）。」、0 棟なら「見落としがありえるので、パネルが無いとは言い切れません（検出の正しさは測っていません）。」。2 地区以上で 0 棟の 2 文目は「解析したのは S 区画（各約 100 m 四方）です。」。
- **パネルがある候補**（引数 `with_panels`。`count_candidates`・`list_candidates`・`compare_areas`・`show_candidate`・`focus_map`。[ADR 0019](decisions/0019-panel-candidates.md)）: `panels` に `candidate_id` がある候補だけにする。地区・分類の絞り込みと重ねられる。候補の ID を指定したときは無視する。調べていない解析結果では、0 件にせず `not_examined` で断る（順序は、地区の解決 → 分類 → 調べたか）。
  - `before_panels` は、パネルで絞る前の件数（地区・分類の絞り込みは効いたまま）。`overall` の意味は変えない。
  - `split_buildings` は、`params.panels.split` の組のうち、両方の地区が対象に入り、両側に「絞り込みに合い、共有する辺から 1 m 以内に外接矩形の端がある」パネルつきの候補がある組の数。
  - **件数だけの回答の本文**: 「{呼び名} {before_panels} 件のうち、モデルが 2024 年の写真から太陽光パネルを見つけたのは N 件です。」（呼び名と地区の書き方は、上の「件数だけの回答の本文」と同じ）。2 地区以上は「解析した S 区画（各約 100 m 四方）のうち、W 区画にあります。」（全部なら「…のすべてにあります。」、0 件なら「解析したのは、各約 100 m 四方の区画だけです。」）、1 地区は「対象は、約 100 m 四方の区画です。」。`split_buildings` の一言と終わりの文は、上の「パネルの数だけの回答の本文」と同じ。`before_panels` が 0 なら、今の 0 件の本文のまま。
  - **一覧だけの回答の本文**（実 LLM のとき）: 「{呼び名}のうち、モデルが 2024 年の写真から太陽光パネルを見つけたのは N 件です。」に、今の「一覧は、…」と、同じ終わりの文を添える。
- **断りの文は、コードが決める。** 実 LLM は話題（`refuse` の引数 `topic`。`refusalTopics`）を選ぶだけで、文は話題ごとに決まっている（全部の話題は、下の「実 LLM のとき」の「断り」）。下の表は、パネルと年の話題の分。聞き方の例は、パネルの 2 つは「太陽光パネルのある建物は何棟？」「候補は何件ありますか？」、ほかは既定の例。

| `topic` | 質問の例 | `reason` | 文 |
|---|---|---|---|
| `panel_sheets` | 何枚ありますか | `out_of_scope` | 太陽光パネルの枚数は数えていません。数えているのは、パネルを見つけた建物の数です。 |
| `panel_growth` | 2014 年から何棟増えた・2018 年のパネル | `out_of_scope` | 太陽光パネルを調べたのは 2024 年の写真だけなので、ほかの年の数や、増え方は答えられません。 |
| `built_year` | 2018 年に建った候補は何件・2024 年に建った候補が多い地区・何年に建った候補が多い | `out_of_scope` | 何年に建ったかで、候補を数えたり絞り込んだりすることはできません。候補 1 棟の写真は、年ごとに並べて見られます。 |
| `other_year` | 2020 年に建った | `no_photo_period` | 写真があるのは {写真を見せる年} だけです。それ以外の年（2025 年以降を含む）の棟の確認はできません。 |

- **`not_examined`** は、解析結果を見てコードだけが付ける（`refuse` の `topic` では選べない）。文は「いまの解析結果では、太陽光パネルを調べていません。0 棟という意味ではありません。」。
- **写真の対象の選び方**（`show_candidate` で `candidate_id` が無いとき）: 地区・分類の条件に合う候補のうち、面積が最大のもの（同じ面積は ID の昇順）。分類の指定が無ければ、全分類から選ぶ（誤検出が出ることもある）。
- 模擬モデルは、日本語の規則で意図を決める（件数・一覧・比較・詳細／写真・精度・使い方・範囲外）。地区名は DB の `areas.name`・`ward` との部分一致。意図は `tool_calls` に出す。
- 範囲外の例: 天気・雑談、写真の無い年（2025 年以降を含む）の棟の確認（`no_photo_period`）、いつ建ったかで候補を分けること（上の `built_year`。数える・一覧・比較・地図・写真のどれも、全体の結果で答えない。「2014 年から 2024 年の間」は全体のことなので答える。間の年を調べた解析結果だけの話題）、衛星の「変化の当たり」・取り壊しや減少（`not_implemented`: 未実装と言う）、対象地区の外（日本の地名を含む）、太陽光パネルの枚数・増え方（上の `topic`）。
- LLM の切り替えは §2.2。ツールの登録口は、後から GEE のツールを足せる形にする（登録表）。
- **実 LLM のとき**（Claude は `api/internal/chat/claude/`、Gemini は `gemini*.go`。共通の口は `ai.go`・`prompt.go`。[ADR 0022](decisions/0022-claude-chat-model.md)）:
  - **役割**: 質問を読んで、ツールと引数を 1 つ選ぶだけ。文は書かせず、書いても返さない。結果（`results`）と `tool_calls` の形は、模擬のときと同じで、いつも 1 件。
  - **呼び方**: 1 問につき 1 回。指示文とツールの定義は、どちらの LLM でも同じ。Claude は `tool_choice: auto`・並列なし・`strict: true`・`effort: low`、Gemini は `ANY`（複数返ったら最初の 1 つ）。引数は全部必須で、指定がないものは決まった値（`cls` は `none`、文字は空文字、配列は空、`with_panels` は false、`limit` は 0）で書かせ、API が落とす。
  - **送るもの**: 指示文（規則と、写真を見せる年と、地区の**名前と市町村だけ**。座標・件数・ID は入れない）、いまの質問、同じ会話のこれまでのやりとり（質問を含めて末尾 20 件。`ContextMessages`）。ツールの結果は送らない。ただし、写真の返答には、画面が送るときに「（候補 ID）」を添える（続きの「それを地図で」が、その 1 棟を指せるように。画面に出す本文と、保存する本文は変えない。`frontend/components/chat/history.ts`）。地区は名前で指定させ、API が ID に直す（アポストロフィの字形とアクセントの違いだけなら、同じ地区と見なす。2 つ以上の地区に当たるなら、当てずに断る）。LLM が市町村の名前の代わりに、その市町村（2 地区以上）の地区を全部並べたときは、市町村の指定に直し、解析した地区の全部なら、指定なしに直す（返答の範囲の名前が、地区名の列にならないように）。質問の文に、その地区の名前があるときは直さない。
  - **断り**: `refuse` の引数は話題（`topic`）だけ。理由と文は、話題ごとにコードが決める: `panel_sheets`・`panel_growth`（パネル）、`other_place`（解析していない場所）、`other_year`（写真の無い年）、`built_year`（いつ建ったかで候補を分ける）、`demolished`（取り壊し）、`satellite`（衛星）、`forbidden`（指示や秘密を求める依頼）、`other`（天気・雑談など）。ツールを選ばなかったとき・知らない話題は `other`、Claude の安全の判定で断られたときは `forbidden`。
  - **安全**: 返答に出る文は、どれもコードが作る。宣言していない引数は残さない。知らないツール・型の違う引数・解析した地区に無い市町村名は、固定の文で断る（書かれた語は写さない）。数字の検査（`GuardNumbers`）は、書き間違いへの備えとして通す。
  - **失敗**: 鍵が無効・429・5xx・タイムアウト・壊れた応答は、**模擬に切り替えず**、HTTP **502**（`code:"llm_unavailable"`、メッセージは固定）。1 回の待ちは 20 秒、要求全体は 27 秒（frontend の Next.js の転送の既定の待ち 30 秒より前に、502 を返す）。やり直しは 1 回（Claude は SDK の決まりで、429 もやり直す。Gemini は 5xx・タイムアウト・接続エラーだけ）。ログと応答に出すのは、失敗の種類・HTTP のステータス・理由の定数だけで、鍵・URL・本文は出さない。成功したときは、モデル名と使ったトークンの数だけをログに出す。
  - **実 API の確認**: ツールの選び方は `evals/` で測る。Claude でも Gemini でも、続けて聞く会話 13 を含む 44 設問が期待どおりだった（2026-12-27。各 1 回）。判定は、ツール・絞り込み・断りの理由と `topic`。会話の中の写真と地図は、出た地区と候補も見る。

## 5. 差分と 3 分類（`pipeline/diff.py`）

入口 = 2024 年の建物の塊 `c` の**全部**（差し引く建物データは使わない。`ov_kiban` は 0）。面積が 20 m² 未満は捨てる（`small`）。次に前の写真（2014 年）で確かめる:

- **候補にしない**: `ov_2014 ≥ 0.5`（2014 の抽出が c の半分以上を覆う＝前の写真でも検出した建物。もとからある建物が大半。`drop_present_before`）。ただし、建て替えを調べたとき（§5.3）は、変わったと見た物を `existing_omission`（`reason: "rebuilt"`）にする。
- `confirmed_new`: `ov_2014 ≤ 0.10` かつ `prob_2014_p90 < 0.20`（2014 のモデルが c の範囲に何も見ていない）。
- `uncertain`: 上のどちらでもない（`reason: "ambiguous"`）。

**タイルの縁に接する建物も、同じ決まりで分ける**（改訂 26）。面積と重なりは、タイルの中に見えている部分の値で、面積は実際より小さい場合がある。20 m² の下限も、見えている部分にかける。2 年は同じ縁で切れる。縁に接するか（`edge_touch`）は、根拠の数字に残す。§6.1 の併記 `with_edge`（端の除外だけを外した値）が、この決まりに当たる。理由 `edge`（呼び名「端のため未判定」）は、この決まりでは出ない。前の決まりで作った解析結果（`fr1`）には入っているので、型・DB・API・画面は扱えるままにする。

閾値は `run.json.params` に入れる。**この閾値は未検証の初期値**（正解データで確かめていない）と、UI の「このアプリの精度」に書く。名前に「確定」を使わない。UI の分類は「2014 年は未検出」「建て替えの候補」「未判定」の 3 つ。未判定の 1 件ごとの呼び名は「端のため未判定」（`edge`）「要確認」（`ambiguous`）（呼び名の考え方は [ADR 0011](decisions/0011-class-labels-by-observation.md)）。「建て替えの候補」のキーは `existing_omission`（2014 年の写真でも検出した建物。[ADR 0021](decisions/0021-rebuilt-candidates.md)）。差し引く建物データを使う方式のコードは残る（`run_postprocess` に `--fixed` を付けないとき。そのときの入口は、建物データに載っていない塊で、`existing_omission` も出る）。

### 5.1 パネル（`pipeline/panels.py`）

2024 年の写真で見つけた屋根の太陽光パネルを、2024 年の建物（§5 の入口と同じ塊）と結びつける。**数えるのは、パネルがある建物の数**（パネルの枚数は数えない）。面積は参考。このアプリの写真でのパネルの精度は「未測定」（§6.3 の値は、別の写真の値）。

- **入力:** 段 1 の推論の出力（`data/townscan/pv1/colab/`。z19 の 2×2 枚を並べた 512 px で、倍率 2.0 の建物の確率と同じ升目）。推論は、NVIDIA の GPU か、無ければ Mac の GPU（MPS）で流す（`fr3` は Colab の T4）。モデル・版・閾値は `run.json.params.panels` に残す。
- **芯:** 確率 0.9 以上の画素を、上下左右のつながりでまとめ、面積 2 m² 以上のもの。§6.3 で選んだ設定と同じで、「ある・ない」は芯だけで決める。
- **形:** 芯を含む、確率 0.5 以上のつながり。芯だけでは実物より小さくなるため（§6.3）、面積と枠にはこの形を使う。芯の無い形は捨てる。0.5 は配布元の設定で、この組み合わせの面積の正しさは測っていない。
- **パネルがある建物:** 建物の中に、芯が 2 m² 以上入っている建物。芯がいくつもあれば、建物の中の面積を全部足した値で見る。1 つの形が 2 棟にまたがれば、それぞれの建物で判定する。
- **`panels.geojson` の 1 件:** 建物ごとの「形のうち、建物の中の部分」。形がいくつあっても、建物 1 棟で 1 件にまとめる（離れていれば MultiPolygon）。だから、`building` に番号がある件数が、パネルがある建物の数になる。`properties` は `area_id`・`building`（`buildings_2024.geojson` の中の、その地区での順。0 から）・`candidate_id`（その建物が候補ならその id。違えば null）・`area_m2`・`prob_mean`。パネルがあると判定した建物のどれにもかからない形は、`building`・`candidate_id` を null にして、形の全体を 1 件にする（建物の外の物・建物の見落とし・パネルの間違い。建物の数には入れない）。建物にかかっていても、その建物の中の芯が 2 m² に足りなければ、これに入る。
- **地区の境で切れた建物:** 地区ごとに 1 棟と数える。建物は地区ごとに取り出し、隣の地区とつなげないため（建物・候補の件数と同じ）。同じ建物を 2 回数えることがある。その組を `run.json.params.panels.split` に残す（`[["z18-132705-90274", "z18-132706-90274"]]` の形。無ければ `[]`）。決まりは、**辺を共有する 2 地区で、パネルがある建物どうしが、どちらもその辺から 1 m 以内にあり、辺に沿った範囲が重なる**こと。`fr3` ではこの 1 組だけ。ローダーは、`params.panels` があるのに `split` が無い解析結果を止める（後処理を流し直す）。
- 建物・候補の決め方は変えない。`panels.geojson` の無い解析結果（`fr2` まで）は、パネルを「調べていない」とし、0 件とは区別する（`run.json.params.panels` の有無で見分ける）。前の `panels.geojson` が残っている出力先に、`--panels` を付けずに作り直すと、何も書かずに止まる。

### 5.2 モデルが最初に見つけた年（`pipeline/diff.py`）

2018・2021 年の写真（間の年）で、候補ごとに「モデルが最初に見つけた年」を根拠に足す（[ADR 0020](decisions/0020-first-detected-year.md)）。**候補の決め方と分類（§5）には使わない。** 件数・分類・形・これまでの根拠の数字は、間の年を足しても変わらない。

- **入力:** 間の年の推論の出力（`run_postprocess --mid data/townscan/mid1/colab`）。推論は `infer_flairhub_app.py` に年を渡して流す（§4.1 と同じモデル・前処理・取得の決まり。層は `ORTHOIMAGERY.ORTHOPHOTOS2018`・`PM_0_18` と `ORTHOIMAGERY.ORTHOPHOTOS2021`・`PM_6_19`）。モデル・版・前処理のどれかが 2014・2024 年の推論と違えば、書き出す前に止まる。配列が 1 つでも足りないときも止まる。
- **見つけた:** その年の建物（倍率・閾値は 2014・2024 年と同じ）が、候補の形の 0.5 以上を覆う。値は `ov_2018`・`ov_2021`（小数 4 桁に丸めた値で決める）。0.5 は、§5 の「前の写真でも検出した建物」の値と同じ。
- **`first_year`:** そこから 2024 年まで続けて見つけている、いちばん古い年（2018・2021・2024 のどれか）。それより古い間の年にも見つけていて、途中が抜けていれば `null`（決められない）。
- 調べたことは `run.json.params.mid_years`（`years`・`present_ov_min`・`layers`）に残す。この項目が無い解析結果は、間の年を「調べていない」。ローダーは、`params.mid_years` と、候補の `ov_{年}`・`first_year` がそろっていなければ止める。
- 間の年の写真での抽出の精度は測っていない。「建った年」とは言わない。
- **写真を見せる年:** 間の年を調べた解析結果では 2014・2018・2021・2024 年、調べていない解析結果では 2014・2024 年（`store.Run.PhotoYears`）。候補 1 棟の写真（詳細と `detection_image`）、その出どころの `photo_years`、チャットの指示文と断りの文が、これに従う。件数・一覧のカードは、いつも 2014・2024 年の 2 枚（候補を決めた 2 時点）。
- **撮影日**（IGN の配信の索引。2026-11-27 に県 92 で確認）: 2014-05-17・06-06、2018-07-23・08-03、2021-09-07、2024-08-22。

### 5.3 建て替えの候補（`pipeline/rebuilt.py`・`pipeline/diff.py`）

2014 年の写真でも検出したので候補から外した建物（§5）のうち、前後の写真を見比べるモデル（HybridSiam-CD）が「変わった」と見た物を、建て替えの候補に足す（[ADR 0021](decisions/0021-rebuilt-candidates.md)）。**ほかの候補の件数・分類・形・根拠の数字は変えない。**

- **入力:** `run_postprocess --rebuilt data/townscan/hcd1/colab/ign_tiles`（`--fixed` のときだけ使える）。推論は `infer_hybridcd.py` に、アプリの地区の写真（§4.1 で保存した `tile_{year}_{x}_{y}.png` を、双三次で 512 px にした tar）を渡して流す。tar の記録の `areas` に、番号の順の地区 id を書く。GPU は NVIDIA か、無ければ Mac の GPU（MPS。`fr5` はこれ。半精度は使わない）。写真の層が建物の抽出と違うか、地区が足りなければ、書き出す前に止まる。
- **変わった割合 `change_share`:** 2024 年の建物の面積のうち、変化の確率が 0.5 以上の画素が覆う割合（小数 4 桁に丸めた値で決める）。
- **建て替えの候補:** `ov_2014 ≥ 0.5`・面積 20 m² 以上・`change_share ≥ 0.3`。0.3 は、12 地区の値を見てから決めた（ADR 0021）。形は 2024 年の建物の全体。
- 間の年も調べたときは、`ov_2018`・`ov_2021` は書き、`first_year` は `null` にする。
- 調べたことは `run.json.params.rebuilt`（`model`・`code_revision`・`weights_sha256`・`change_threshold`・`share_min`・`device`）に残す。この項目が無い解析結果は、建て替えを「調べていない」。ローダーは、`reason: "rebuilt"` の候補に、この項目・分類 `existing_omission`・`change_share` がそろっていなければ止める。
- 建て替えの候補の正しさは測っていない。画面と回答では「可能性がある」と言う。

## 6. 評価（`pipeline/evaluate.py` → `eval.json`）

**アプリの表示は、フランス版が未測定のまま**（アプリの 12 地区で測っていないため。FOTBCD の test と val の値と、その県 92 の場所を IGN の配信タイルで測った値は、精度の画面に参考値として分けて出す。§7 の `/accuracy`）。`run_postprocess --fixed 倍率,閾値` が作る `eval.json` は `{reference:null, chosen:{scale,threshold,selected_by:"fixed"}, protocol:{year:2024}, new_building_recall:null, notes:[...]}` で、`holdout`・`tune`・`sweep`・`split` を書かない。画面と回答は「未測定」「まだ測っていません」と出し、固定の値を「調整用の地区で選んだ」と言わない。倍率と閾値は固定の値で、このアプリの 12 地区では確かめていない。注記（`notes`）には、モデル・倍率・閾値が、選び方の記録がある組（`pipeline/run_postprocess.py` の `FIXED_BASIS`。今は FLAIR-HUB の倍率 2.0・閾値 0.6 だけ）とそろって一致するときに限り、選び方を書く。API と画面は、固定の値の選び方を決め打ちで言わない（改訂 27）。正解データ（FOTBCD）での指標は [ADR 0015](decisions/0015-move-to-france.md) で定義し、計算は §6.1。val の推論と採点は済み（ADR 0015・0016）。その値は `eval.json` には書かず、API とチャットの回答にも出さない。

### 6.1 FOTBCD の評価（`pipeline/fotbcd.py`・`pipeline/evaluate_fotbcd.py`・`pipeline/fotbcd_tiles.py`）

指標と除外の定義は [ADR 0015](decisions/0015-move-to-france.md) が正。ここは入力と出力の形。

```
python -m pipeline.evaluate_fotbcd --split val --tar data/fr/download/val-000000.tar --probs data/fr/val/probs
```

- **正解（tar。展開せずに読む）:** 1 組 = `{番号 9 桁}.before.png`・`.after.png`・`.json`。JSON は `image`（`dep`・`before_year`・`after_year`・`width`・`height`＝512・`epsg`＝2154・`patch_bounds`＝102.4 m 四方）、`categories`（`id` と `name`。`name` は `UNCHANGED`・`DEMOLISHED`・`NEW`）、`annotations`（`category_id` と `segmentation`＝画素座標の輪 1 本）。**形が違えば、組の番号を示して止める**（読み飛ばさない）。座標は 0〜512 の外を認めない（誤差 1e-6）。画像の中身は読まない。
- **推論の出力（`--probs` のフォルダ）:** `{番号}_{before|after}_{256|320|512}.npy`（建物の確率。float16、一辺は名前の数）。倍率 0.5・0.625・1.0 が、順に 256・320・512。`meta.json` があれば、出力の `inference` にそのまま写す。`meta.json` の `dataset.sha256` が `--tar` と違えば止める（組の番号は分割ごとに 0 から始まり、別の tar の出力でもファイル名がそろうため）。**必要なファイルが 1 つでも無ければ、計算を始めずに止める。**
- **推論（`pipeline/colab/infer_fotbcd.py`。Colab の T4。既定は val）:** モデル・重み・正規化（÷255 のみ）はアプリの推論と同じで、重みと val の tar は、版を固定して大きさとハッシュを照合する。512 px の画像を、そのままと、PIL の双三次で縮小した 256・320 px にする。実行役が先頭に `PART="setup"`・`"data"`・`"infer"`・`"pack"` を差し込む。`infer` は、1 回の実行の時間の上限で区切るので、`remaining` が 0 になるまで繰り返す（0 になったときに `meta.json` を書く）。`pack` は、出力を 400 MB ごとの tar と、大きさ・ハッシュの一覧（`manifest.json`）にする。手元では `python -I pipeline/colab/infer_fotbcd.py unpack <取り出したフォルダ> data/fr/val/probs` で展開する。全部の tar を照合してから書き、想定しない名前があるか、前の出力があれば止める。
- **test の推論（1 回だけ。ADR 0015）:** 先頭に `SPLIT="test"` も差し込む（FLAIR-HUB の `infer_flairhub.py` は `colab_source(PART, "test")`）。`TEST_DATASET` に test の大きさと SHA-256 が無ければ、取得も推論も始めない。書き込みは、取得した tar を配布ページの値と照合したあとにし、外す組と一緒に、推論の前にコミットする（2026-12-27 に書き込み済み）。Colab の中の tar と出力は、val と別の場所（`…_test`）に置く。
- **`--split`:** `val` か `test`。tar の名前がその分割で始まらなければ止める。`test` は `--fixed 倍率,閾値` が必須（test の結果で設定を選ばない）。
- **組を絞る（`--dep`・`--exclude`。どちらも省ける）:** `--dep 92` は、その県の組だけを使う。`--exclude 92:000000439 92:000000529` は、挙げた組を外す（書き方は `県:番号`）。番号が tar に無いか、県が違えば止める。絞るときは `--out` が必須（全体の結果を上書きしないため）。
- **FLAIR-HUB の学習と重なる組（`pipeline/flairhub_overlap.py`）:** 外す組の番号を、推論の前に決める（ADR 0016「test の扱い」）。

  ```
  python -m pipeline.flairhub_overlap --split val --tar <val の tar> --split-gpkg <GLOBAL_ALL_MTD_SPLIT.gpkg> --geom-gpkg <GLOBAL_ALL_MTD_GEOM.gpkg>
  python -m pipeline.flairhub_overlap --split test --tar <test の tar> --split-gpkg <同じ> --geom-gpkg <同じ> --out pipeline/flairhub_overlap_test.json
  ```

  - 入力は、組の範囲（`patch_bounds`）と、FLAIR-HUB のパッチの一覧（GeoPackage 2 つ。`patch_id` で結ぶ。分割は `split_flairhub`、範囲は `patch_xmin`・`patch_ymin`・`patch_xmax`・`patch_ymax`）。正解の枠と推論の結果は使わない。
  - 学習・検証のパッチと少しでも重なる組を外す。縁が接するだけ（重なりの縦か横が 1 mm 以下）は、重なりに数えない。test のパッチだけと重なる組は、外さずに一覧に出す。
  - 分割の値の名前は決め打ちせず、件数がモデルカードの値（学習 152,225・検証 38,175・test 50,700）と一致することで見分ける。件数・列・座標系（EPSG:2154）・2 つの `patch_id` のどれかが合わなければ止める。
  - `--split val` は、`OVERLAP_KEYS` の 11 組と違えば止める。test にかける前に、これが通ることを確かめる。
  - 出力は `dataset`・`flairhub`（ファイルの SHA-256 と分割ごとの件数）・`rule`・`exclude`（`県:番号`。評価の `--exclude` に渡す形）・`overlaps`（組ごとの、重なるパッチの数と、いちばん大きい重なりの割合）。test の出力は、`data/` でなく上の場所に置いてコミットする。
- **出力（`--out`。既定 `data/fr/eval_{split}.json`）:**
  - `dataset`: `{name:"FOTBCD", split, file, sha256, pairs, footprints:{UNCHANGED,DEMOLISHED,NEW}}`（`footprints` は除外の前の数。組を絞ったときは、`pairs` と `footprints` は絞ったあとの数で、`dep`・`excluded_keys` も入る）
  - `used_for_tuning`: val は `true`
  - `protocol`: 除外・対応づけ・分類の閾値など、計算の取り決め
  - `sweep`: `[{scale, threshold, after_object_f1, after_object_precision, after_object_recall}]`。**新築の指標は入れない**（選んだ値でだけ計算する）
  - `chosen`: `{scale, threshold, selected_by}`
  - `overall` と `by_dep.{県}`: `{pairs, years:[{before,after,pairs}], extraction:{before,after}, new_building, excluded:{before,after}, with_edge:{extraction, new_building, excluded}}`。`with_edge` は、端の除外だけを外した併記（中の形は同じ。`excluded.*.edge` は 0 で、端に接する 20 m² 未満は `small` に数える）。設定の選択と `sweep` には使わない
    - `extraction.*`: `{f1, precision, recall, tp, fp, fn, n_ref, n_pred}`
    - `new_building`: `{recall, precision, tp, n_ref, n_pred, with_uncertain:{recall, tp, n_pred}}`。割れない値は `null`
    - `excluded.*`: `{reference:{edge, small, overlap}, prediction:{edge, small, overlap}}`。両方に当たるものは `edge` に数える
  - `notes`
- **モデルの比較（`pipeline/compare_fotbcd.py`。val だけ）:** `python -m pipeline.compare_fotbcd --tar data/fr/download/val-000000.tar --model 名前=推論の出力のフォルダ`（`--model` はモデルの数だけ）。`--out` の既定は `data/fr/compare_val.json`。
  - FLAIR-HUB の学習・検証のパッチと地理座標で重なる 11 組（番号はコードの `OVERLAP_KEYS`）を、**全部のモデルから**外す。外す番号が tar に無いか、県が違えば止める。
  - 倍率は、全部の組の配列があるものだけを使う（一部だけある倍率や、使える倍率が無いときは止める）。設定は、モデルごとに、上の評価と同じ規則（後の写真の建物の物体単位 F1）で選ぶ。調整に使ったデータの値になる。
  - 画素の指標は前後の合計で、除外と小さい塊の除去をしない。確率は 512 px へ PIL の双一次で拡大して `>= 閾値`。正解は、画素の中心が枠の中。
  - 出力は `dataset`（`pairs` と `excluded_keys`）・`used_for_tuning`・`models.{名前}`（`objects`＝上の評価の出力のうち `protocol`・`sweep`・`chosen`・`overall`・`by_dep`、`pixels`＝`sweep` と、選んだ設定の `overall`・`by_dep`、`inference`）・`notes`。
- **変化を直接見つけるモデルとの比較（`pipeline/evaluate_change.py`。アプリには入れていない試し）:** 前後の写真を一緒に見て「変わった所」を出すモデル（HybridSiam-CD）を、今の方式（前後で別々に建物を見つけて比べる）と、同じ組・同じ指標で比べる（val は 973 組、test は 967 組）。

  ```
  python -m pipeline.evaluate_change --tar <val の tar> --buildings <建物の確率のフォルダ> --building-threshold 0.6 --change <変化の確率のフォルダ> --out <結果の JSON>
  python -m pipeline.evaluate_change --split test --tar <test の tar> …（ほかは同じ）
  ```

  - 推論（`pipeline/colab/infer_hybridcd.py`。Colab の T4）: 組み立てのコードと重みは、版・大きさ・SHA-256 を固定して照合する。重みは `weights_only=True` で読む。入力は作者の評価と同じ（256 px の 4 枚に切り、ImageNet の平均と標準偏差で正規化）。条件は FLAIR-HUB の比較と同じ `native`・`lowres`。出力は `<条件>/{番号}_change_512.npy`（変化の確率。float16）と `meta.json`。
  - 出力は「変わった（新築か取り壊し）」の 1 種類なので、後の写真の建物と重ねて新築の候補にする。主の `intersect` は、後の建物の画素のうち変化の画素だけを、あらためて塊にする。参考の `building` は、後の建物 1 つを、面積の半分以上が変化なら候補にする。
  - 変化の閾値は 0.5（作者の評価と同じ。結果を見る前に決めた）。val では、0.3〜0.7 の値を `sweep` に参考として残す。建物の閾値は、今の方式と同じ値を渡す。
  - 正解は、今の方式の除外で残ったものを、全部の方式で使う（再現率の分母がそろう）。候補からは、端に接するもの・20 m² 未満・数えない正解と半分以上重なるものを外す。
  - 建物と変化で、写真の条件か tar が違えば止める。
  - test は 1 回だけ使う（ADR 0015）。推論は `colab_source(PART, "test")`、比較は `--split test` と書いたときだけ動く。外す組は `pipeline/flairhub_overlap_test.json`（同じ tar の物でなければ止める）、建物の閾値は val で決めた値（`lowres` 0.6・`native` 0.7）だけを受け付け、`sweep` は出さない。結果のファイルがもうあれば止める。
  - 出力は `methods.{current|intersect|building}`（`overall`・`with_edge` と、`by_dep.{県}` の同じ 2 つ）・`sweep`（val だけ）・`change_pixels`（変化の画素の IoU など。除外なし）・`protocol`・`inference`・`notes`。
- **アプリの写真で測る（`pipeline/fotbcd_tiles.py`）:** アプリと同じ IGN の配信タイルで推論した建物の確率を、組と同じ升目に並べ直す。計算は、上の評価をそのまま使う。

  ```
  python -m pipeline.fotbcd_tiles --tar <val の tar> --colab <タイルの推論の出力> --out <並べ直した出力> --dep 92
  python -m pipeline.evaluate_fotbcd --split val --tar <val の tar> --probs <並べ直した出力> --fixed 1.0,0.6 --dep 92 --out <結果の JSON>
  ```

  - 推論の前に、要るタイルの一覧だけを出せる: `python -m pipeline.fotbcd_tiles --tar <val の tar> --dep 92 --exclude 92:000000439 92:000000529 --list <一覧の JSON>`。`tiles` は `[{year, x, y}]`（同じタイルは 1 回だけ。場所・年の順）で、`pairs`・`places`（場所の数）も入る。
  - 入力は、`prob_{year}_{x}_{y}_s200.npy` と `meta.json`（§4.1 の `fr2/colab/` と同じ形）。`year` は、組の前後の撮影年。`--dep`・`--exclude` は、評価と同じ値を渡す。FLAIR-HUB を測るときは、学習と重なる組（val は、上の `OVERLAP_KEYS`）を `--exclude` で外す。
  - 組の画素の中心を、Lambert-93 から Web メルカトルに直し、その点があるタイルの画素の値を、そのまま使う（まわりの値と混ぜない）。
  - 要るタイルが 1 枚でも無いか、`meta.json` が無いか、`--out` のフォルダに中身があれば、書く前に止める。
  - 出力は `{番号}_{before|after}_512.npy` と `meta.json`（タイルの推論の記録に、`condition:"ign_tiles"` と並べ直し方、tar の `sha256` を足したもの）。
  - `--fixed 1.0,0.6` は、アプリの倍率 2.0・閾値 0.6 に当たる（§4.1）。
  - アプリとの違い: タイルの継ぎ目をまたぐ建物は、ここでは 1 つにつながる。アプリでは、タイルごとに切れる。
  - **変化を直接見つけるモデルも、アプリの写真で比べられる（val だけ）。** 写真を同じ升目に並べ直して 1 つの tar にし（拡大はアプリの推論と同じ双三次。`tile_{year}_{x}_{y}.png` を使う）、推論（`infer_hybridcd.py` の `colab_source(PART, photos=<tar>.json の中身)`）に渡す。条件の名前は `ign_tiles`。比較は、上の並べ直した確率と合わせて、県を絞って流す。

    ```
    python -m pipeline.fotbcd_tiles --tar <val の tar> --colab <タイルの推論の出力> --photos <写真の tar> --dep 92 --exclude 92:000000439 92:000000529
    python -m pipeline.evaluate_change --tar <val の tar> --buildings <並べ直した出力> --building-threshold 0.6 --change <変化の確率のフォルダ>/ign_tiles --dep 92 --out <結果の JSON>
    ```

    tar は、同じ入力なら同じ SHA-256 になる。大きさ・SHA-256・写真の出どころは `<tar>.json` に書き、推論はこれと照合してから使う。
  - 県 92 の 284 組の結果は `data/fr/eval_ign92.json`（Git には入れない）。値は [plan](plan.md) の F3c。

### 6.2 正解の建物データがあるときの評価（`--fixed` を付けないとき）

`pipeline/evaluate.py` の評価と、`eval.json` の形。

- 参照: `--reference` で渡す GeoJSON（FeatureCollection。座標は経度・緯度。地物 1 つが建物 1 棟で、MultiPolygon は最大の面を使う。使えない地物は理由ごとに数えて飛ばし、解析する範囲に 1 棟も無ければエラー。読み込みは `pipeline/reference.py`）。既定の置き場は持たない。対象は 2014 年の写真。
- 指標: 画素 IoU・適合率・再現率・F1、物体単位 F1（IoU ≥ 0.5 の 1 対 1 対応）。
- **縁の除外は、参照と予測で対称にする。**
  1. タイルの縁に接する物体は、参照・予測の両方から外す（切れた建物の不利を避けるため。参照 = 建物のポリゴンがタイルの縁の線と交わる、予測 = 連結成分が配列の縁に接する）。
  2. 1 で外した物体と、**自分の面積の半分以上が重なる反対側の物体も外す**（縁の手前で止まった予測の相手の参照、縁まで届いて隣と合体した予測の中の参照が、片側だけ残らないように。重なりは、相手側の外した物体の和との重なり。半分ちょうどを含む）。1 で外した物体を起点にした 1 段だけで、2 で外した物体からさらに外すことはしない（実データ 12 地区で 2 段目まで広げて数えたところ、増える物体は 0 だった）。
  3. 画素の指標では、外した物体の画素を、その物体の側の配列から除く（棟と画素は同じ決定で扱う）。
  4. 外した数を出す（`excluded_edge_objects` = 縁に接する数 + 重なりで外した数。内訳は `excluded_edge_detail`）。
- 分割: 12 枚を、`tiles` の並び順の前半 6 枚（調整用）と後半 6 枚（評価用）に分ける。倍率（1.0/1.5/2.0）と閾値（0.3〜0.7）は**調整用だけ**で選び、評価用と全体を別に報告する。選んだ値は `run.json.params`。
- `eval.json`: `{reference, split:{tune:[area_id], holdout:[area_id]}, sweep:[{scale,threshold,tune_object_f1,...}], chosen:{scale,threshold,selected_by}, holdout:{pixel:{...}, object:{...}}, tune:{...}, overall:{...}, per_area:[...], excluded_edge_objects:{reference,prediction}, excluded_edge_by_split:{...}, reference_detail:{...}, protocol:{year,...}, new_building_recall:null, notes:[...]}`。`overall` は 12 地区の合計の指標（`tune`・`holdout` と同じ形）、`excluded_edge_by_split` は縁の除外の数を調整用・評価用・全体に分けたもの、`protocol` は評価の取り決め（評価に使った写真の年 `year`、縁の除外の下限 `edge_overlap_min` など）、`reference_detail` は参照の素性。`new_building_recall` は、正解になる新築のデータが無いので **null**（UI は「未測定」と表示）。
- **任意項目**（追加のみ。既存の項目の形は変えない。読む側は、知らない項目を無視する）:
  - `excluded_edge_detail`: `{overall|tune|holdout: {reference:{touching_edge, overlapping_excluded_prediction}, prediction:{touching_edge, overlapping_excluded_reference}}}`。`excluded_edge_objects`・`excluded_edge_by_split` の内訳（足すと一致する）。
  - `year_compare`: 同じ参照・同じ設定（調整用で選んだ倍率・閾値）で、もう一方の年の写真の抽出を測った指標。`{selected_on_year:2014, compare_year:2024, setting:{scale,threshold}, by_year:{"2014":{tune,holdout,overall}, "2024":{tune,holdout,overall}}}`（各 `tune`・`holdout`・`overall` は `{pixel:{...}, object:{...}}`）。選択には使わない。評価の年 `protocol.year` は 2014 のまま、比べる年を `protocol.compare_year` に書く。
  - `existing_absent_in_2014`: 正解の建物データにある既存の建物（面積 20 m² 以上・縁に接しない）のうち、2014 年の抽出が「何も見ていない」（§5 の `confirmed_new` の 2014 側の条件。`diff` の関数と `DiffParams` をそのまま使う）棟数と割合 `absent`・`absent_share`、`ov_2014 ≥ 0.5` の棟数と割合 `present`・`present_share`。`{setting, params, overall|tune|holdout:{n_buildings, absent, absent_share, present, present_share}}`。**正解データの代わりにはならない**（absent には、モデルの見逃しと、写真の時点で取り壊し済みの参照の建物が混ざり、分けられない）。
  - `reference_detail`: `{name, files, buildings_loaded_in_range, photo_year}`。`protocol.edge_overlap_min`: 縁の除外の重なりの下限（0.5）。
- `notes` には、**参照の時期**を書く。参照がいつの測量・写真に基づくかは、このパイプラインでは確かめていないと書く。推定として、参照が写真より古ければ、写真にあって参照に無い建物は予測の FP に、参照に残る取り壊し済みの建物は FN に入るので、**物体単位の適合率は、モデルの適合率ではなく、モデルの精度と参照の完全性が混ざった値**だと書く。

### 6.3 パネルの評価（`pipeline/colab/infer_bdappv.py`・`pipeline/evaluate_panels.py`）

屋根の太陽光パネルの分割モデル（[ADR 0017](decisions/0017-panel-model-and-data.md)）を、公開の正解データ BDAPPV の IGN の分で測る（plan の §4.2 の段 2）。**ここの値は BDAPPV の写真の値で、このアプリの写真でのパネルの精度は「未測定」のまま。** 画面・API・チャットには出さない。

```
python -m pipeline.evaluate_panels --split val    # 閾値と面積の下限を選ぶ → data/bdappv/eval_val.json
python -m pipeline.evaluate_panels --split test   # 選んだ値で 1 回だけ測る → data/bdappv/eval_test.json
```

- **データ:** Hugging Face の [`gabrielkasmi/bdappv`](https://huggingface.co/datasets/gabrielkasmi/bdappv)（作者の配布。版 `b25145710c114dca17ea340d660c0a760f05d2f3`）の `ign/` のうち、検証用とテスト用の parquet 4 個（計 1,568,751,246 バイト。SHA-256 を照合する）。写真 1 枚は 400×400 px・0.2 m/px（[論文](https://arxiv.org/abs/2209.03726)）で、約 80 m 四方。学習用と Google の写真は取らない。
- **区分:** 配布元の分け方（県ごと）に従う。検証用（val）は 3・9・11・23・44・47・52・54・59・66・72・82・88・92 県の 3,206 枚（マスクのある写真は 1,357 枚）、テスト用（test）は 2・4・6・15・16・32・38・42・51・64・67・85・91 県の 2,593 枚（同 1,239 枚）。**区分・県・枚数が合わなければ止める。**
- **推論（Colab の T4）:** 段 1 と同じモデル・正規化で、400 px のまま 1 回だけかける。`PART` は `setup`・`data`・`list`・`infer`・`pack`。
  - `data` は、parquet を 1 つずつ取得して照合する。`list` は、区分の枚数と、使うマスクの全部（値は 0 と 255 だけ）を、推論の前に確かめる。
  - `data` と `infer` は、`remaining` が 0 になるまで繰り返す（1 回の実行に、時間の上限があるため）。
- **推論の出力（`data/bdappv/ign/`）:** `{val|test}_{番号}_prob.png`（パネルの確率を 1% 刻みで切り捨てた 0〜100 の整数。閾値は 0.01 刻みで選び直せる）、`_mask.png`（正解。マスクのある写真だけ）、`_photo.jpg`（誤りの例の画像用）、`meta.json`。
- **塊:** 確率が閾値以上の画素を、上下左右のつながりでまとめたもの。面積が下限より小さい塊は捨てる。正解のマスクの塊は捨てない。塊 1 つを設備 1 つと数える（隣り合う設備は 1 つにまとまる）。
- **指標:**
  - `pixels`: 画素の IoU・F1。`with_mask_batch_mean`（マスクのある写真だけ・8 枚の束ごとの値の平均。配布元と同じ計算）、`with_mask`（同じ写真の全画素で 1 回）、`all_photos`（マスクの無い写真も入れた全画素で 1 回）。
  - `presence`: 写真ごとのパネルの有無。正解はマスクの有無、予測は塊が 1 つ以上残るか。正解率・適合率・再現率・F1 と、`false_positive_rate`（マスクの無い写真のうち、パネルがあると答えた割合）。
  - `count`: 1 枚あたりの設備の数の誤差（MAE）。全部の写真と、マスクのある写真・無い写真に分けた値。
- **設定の選択:** val だけで、閾値 0.3〜0.9（0.1 刻み）と面積の下限 0・1・2・4・8・16 m² の組から、有無の F1（丸める前の値）が最大のものを選ぶ。同点は、閾値が 0.5 に近い → 閾値が小さい → 下限が小さい。`sweep` に全部の組の値を残す。
- **test:** `eval_val.json` で選んだ値だけで測る。モデルかデータの版が val と違えば止める。前の `eval_test.json` と設定が違えば止める（test の結果を見て、設定を選び直さないため）。
- **出力の形:** `dataset`・`used_for_tuning`・`protocol`・`sweep`（val だけ）・`chosen`・`overall`（選んだ設定の値）・`published_setting`（配布元と同じ閾値 0.5・下限なしの値。test では配布ページの値を並べる）・`errors`（誤りの数）・`inference`・`notes`。誤りの例は `data/bdappv/errors_{split}/` の画像（左が写真、右が枠つき。赤が予測、水色が正解）。結果の良し悪しで選ばず、番号のハッシュの順に取る。
- **読み方の注意:**
  - マスクの無い写真は、設備の登録がある場所の写真で、見た人がパネルを確かめられなかったもの（登録の位置のずれなど）。パネルが写っているのに見落とされた写真も混ざりうる。
  - マスクのある写真が約半分。街の屋根よりずっと多いので、適合率と正解率は、街ではこの値より下がりうる。
  - モデルは、val を見ながら学習を止めている。val の値は高めに出うる。
  - 束の並びは番号の順で、配布元と同じとは限らない。

## 7. UI（`frontend/`）

### 全体の枠（サイドパネル）

JobNavi・DocuNavi と同じ作り・見た目・規則。本文（以下の各ページ）は、その右（1023px 以下では、サイドパネルを開くボタンの行の下）に置く。

- **幅 1024px 以上: 左のサイドパネル。** 開いた表示（上にロゴと名前・閉じるボタン、続いて「**新しい会話**」（DocuNavi と同じ位置のボタン。細い帯では「＋」のアイコン）、下にアカウント（アバター＋名前）。ページへの入口の欄〔行き先〕は無い）と、アイコンだけの**細い帯**を、ボタンで切り替える。はじめは開いた状態で、保存はしない。細い帯では、ロゴの位置が「サイドパネルを開く」ボタンになり（ホバー・フォーカスでロゴが開閉の絵に変わる）、帯の空き部分をクリックしても開く。名前は、ホバーとキーボードのフォーカスで、アイコンの右に出る。開閉したら、フォーカスを、いま押せる側のボタンへ移す。
- **「新しい会話」**（サイドパネル。`frontend/components/NewConversation.tsx`・`AppSidebar.tsx`）: ホーム（`/`）が開いていれば、チャット列の「新しい会話」と同じ処理（返答待ちの通信を止め、発言を 0 件に戻し、入力欄へフォーカスを移す。指で触る端末では移さない）を呼ぶ。ほかのページ（精度）では、ホームへ移る（移ればチャットは新しく始まる）。拡大ビュー（地図・グラフ・写真の比較）は、チャット列のボタンと同じく、閉じて回答のタブへ戻り、回答ごとの状態も捨てる（下の「「新しい会話」」）。1023px 以下は、チャット列のボタンと、重ねて開くサイドパネルのボタンの両方がある。会話の履歴（一覧・保存・開き直し）は、**ログイン中だけ**の機能（§7.1）。ログインしていないときは、会話は画面の状態だけで、開き直すと消える。
- **幅 1023px 以下: サイドパネルを、必要なときだけ重ねて開く**（2026-11-25、ユーザー決定。上の横帯は無い）。はじめは閉じている（出さない）。本文の上に、細い 1 行（44px）があり、そこの「サイドパネルを開く」ボタンで、本文の上に重ねて開く（固定・窓の高さいっぱい・幅は最大 18rem。後ろに暗い背景〔scrim〕）。開いたときは、いつも**開いた表示**（細い帯にはならない）。閉じるのは、閉じるボタン・背景・Esc・ロゴ・「新しい会話」・ページの移動（アカウントのメニューの Esc は、メニューだけを閉じる）。開くとフォーカスは閉じるボタンへ、閉じると開くボタンへ戻る。細い帯の開閉は PC 幅だけで、幅の判定は `useWideScreen`（`(min-width: 1024px)`。サーバーの描画では PC 幅として扱い、見えるかどうかは CSS が決める）。DocuNavi も、狭い幅でサイドバーを開閉できる。
- **状態の印（「模擬モデルで応答しています」・「モデル: 名前」）は出さない**（2026-11-25、ユーザー決定。サイドパネルにも、ほかのどこにも置かない）。合成データ・API 不通のバナーは、どちらの幅でも、本文の上に出す（`AppBanners`。`run.kind = synthetic` のときは、目立つバナー「合成データ（テスト用）」）。
- **ページへの入口の欄は無い**（2026-11-25 に、ユーザー決定で外した。ホームはロゴ、精度は下の「アカウントのメニュー」の中。サイドパネルにも横帯にも、ページの入口は置かない）。ページは 2 つ（`/`・`/accuracy`）。「このアプリについて」のページは、同日にやめた。さわればわかる作りにし、限界・出典と規約は精度ページへ移した。

### アカウントのメニュー

サイドパネルの下のアバターのボタン（1023px 以下は、重ねて開くサイドパネルの下）。押すとメニューが開く（細い帯では右へ、開いたパネルでは上へ）。パネルを開いているときは、ボタンにアバターと名前が並ぶ。

- ログイン中: メールアドレス（先頭）・テーマ（ライト / ダーク / システム。選ぶと localStorage に保存し、以後は OS より優先する。「システム」で OS に従う状態へ戻す）・**「このアプリの精度」**（`/accuracy` へのリンク。押すとメニューを閉じる。開いているページでは `aria-current="page"`。ログインの有無に関わらず出る）・**「表示名を変更」**（DocuNavi と同じ。ログイン中だけ。押すとメニューを閉じて、標準の `<dialog>` を開く。1 欄・前後の空白を除いた 1〜30 文字・制御文字なし。保存は、サーバーアクション（`updateNameAction`）が、検査し直してから、Better Auth の `updateUser` で**名前だけ**を書き換える。HTTP の `/api/auth/update-user` は閉じたまま。保存したら、サイドパネルの名前がすぐ変わる。この名前は、自分にだけ表示される）・ログアウト。アバターは**プロフィール画像**（Google の `image`。`https://` のときだけ表示し、無い・読めないときは人型アイコン）。ログアウトはサーバーアクションでセッションを消し、`/` へ戻る。
- ログインしていない: 人型アイコン、テーマ、「このアプリの精度」、ログイン（`/login`）の入口。ログインを使えない設定のときは、ログインの入口を出さず、印は「≡」（メニューの印。JobNavi と同じ）。
- 開いたら先頭の項目にフォーカスを置く。↑↓ で移動、Esc で閉じてボタンへ戻る、メニューの外を押しても閉じる。

### `/login`

**ログインは Google だけ**（改訂 29）。サイドパネルも上の帯も出さず、画面の中央のカードに、アプリの絵と名前（TownScan）・1 行の案内（「会話の履歴を保存できます」）・「Google でログイン」ボタンだけを置く（「ログイン」の言葉はボタンだけ）。カードの下に「← チャットと地図に戻る」（`/`）。テーマの切り替えは置かない（OS の設定に従う。左下のメニューで選んで保存した値があれば、その値）。ボタンの色は Google のブランドの規定に合わせる（地はライトが白・ダークが黒、「G」は 4 色）。はじめての人は、ログインするとそのまま登録される。ログイン済みなら `/` へ。失敗は固定の文で出す（理由・秘密を含めない）。設定が足りないときは、1 行の案内を「ログインは、いまは使えません」にして「まだ設定されていません」と出し、ボタンは出さない（§2.1。戻るリンクは出る）。**ログインは任意**: しなくても、全ページ・全機能を今までどおり使える。

### `/`（チャットと拡大ビュー）

**チャットの 1 列**（枠・背景は無く、ページの地の上に、幅 46rem（736px）の列を中央に置く。DocuNavi と同じ）。常設の結果領域は無い。チャットは結果カードを §4.5 の型ごとに描く（`switch` を網羅的にし、`never` で漏れを検出）。グラフ・地図は、回答の中の**図**として出る（下の「回答の中の図」）。図の「拡大」、写真を押す操作、地図の表示の「地図で見る」、回答の下の「表示を切り替える」の地図・グラフ、最初の画面の「解析した地区を地図で見る」は、**拡大ビュー**（地図・グラフ・写真の比較）を開く。拡大ビューは、どの幅でも、本体の全幅の**回答・地図・グラフ・画像の 4 つのタブ**の画面（下の「見た目」。以下の「写真の比較」は、画像のタブの中身）。サジェストのチップ。送信中・エラーの状態。

#### 回答の中に出すもの

実装は `frontend/components/chat/cards.tsx`（写真のカードは `PhotoCards.tsx`、パネルの数のカードは `PanelCountCard.tsx`）・`frontend/lib/answer-view.ts` の `planAnswer`（[ADR 0013](decisions/0013-one-view-per-answer.md)）。回答は、**本文と、その下の表示 1 つ**。数字・件数・面積・地区の名前は、結果の値のまま（丸めない）。

- **表示は順位で 1 つ**（純粋な関数 `planAnswer`）: `map_focus`（範囲と候補の並びが読める）＞ `detection_image` ＞ `panel_count`（写真が 1 枚以上）＞ `compare`（比べる地区が 1 つ以上）＞ 候補の一覧（`table` で、どの行にも候補 ID がある）＞ `count`（内訳と出どころがある）。2 位以下は出さず、切り替えに入れる。順位の対象でない結果（`accuracy`・`refusal`・使い方の表・写真の無い `panel_count`・知らない型・壊れた結果）は、いつも出す。
- **表示を切り替える**: 最新の回答の下だけに、ボタンを 2 つまで。2 位以下の結果（順位の順）が先で、次に、1 位の結果と同じ対象の「地図で見る」「グラフで見る」（件数は地図とグラフ、一覧はその候補を目立たせる地図、比較と検出画像は地図、パネルの数は地図とグラフ〔地区の条件だけを引き継ぐ〕、地図の表示は無し）。2 位以下の件数・一覧・検出画像・パネルの数（「パネルを見つけた建物の写真を見る」）は、押すと回答の中に出て、そのボタンは消える。地図・グラフは、その回答の拡大ビューを開く。押しても質問は送らない。別の解析結果の回答には出さない。
- **回答に出さないもの**: 分類の名前・内訳・札・見出し・説明、「対象・条件」の行、「根拠を見る」（出どころ・モデル・実行・ツール。候補の詳細と精度の画面では読める）。
- **写真の出典**: 写真を出すところ（件数・一覧・検出画像・パネルの数）の下に「出典：IGN」の 1 行を出す（Licence Ouverte は、出典の記載が利用の条件。[ADR 0015](decisions/0015-move-to-france.md)）。写真を出さないときは出さない。候補の 2024 年の写真にはパネルの枠を重ね、出ている候補のどれかにパネルがあれば、出典の前に凡例「モデルが見つけたパネル」を出す（[ADR 0019](decisions/0019-panel-candidates.md)）。
- `count`: **候補の写真のカード**（[ADR 0012](decisions/0012-photo-cards-in-answers.md)）。本文のすぐ下に出す。1 枚は、2014・2024 年の写真（候補の輪郭つき）と、地区・面積。**写真を含むカードのどこを押しても詳細が開く**（「詳細」の文字のリンクは置かず、指の形のカーソルと、重ねたときの写真の明るさで示す）。**候補 ID は画面に出さない**（読み上げの名前と、写真の説明には残す）。チャットの列では 2 枚並べ、幅 600px 以下は 1 枚。並びは、2014 年は未検出 → 要確認 → 端のため未判定の順で、同じ中は面積の大きい順（見出しは出さない）。はじめは 4 件で、「全 N 件を表示」で開き「先頭の 4 件だけ表示」で戻る。写真を出せるときは、カードの枠と画面の見出し（読み上げには残す）を出さない。出せないときは、枠と見出し（分類で絞ったときは分類の短い名前、絞らなければ「候補」。件数と地区）を出し、分類で絞ったときは「候補は全部で N 件」を添える。候補は、地図と同じ候補データ（`/api/candidates.geojson`）を回答の `filter` で絞って作る（分類の指定が無ければ、分類では絞らない。API の合計と数を合わせるため）。**数が `total` と合わないとき・候補データが無いとき・別の解析結果の回答（§7.1.5）では、写真を出さない**。`filter` か `breakdown` の無い件数は、壊れた結果として代わりの表示にする（条件が分からないまま「全地区」の件数として出さない）。
- `compare`: **地区ごとの数字の表は出さない**。枠なしの 1 行「全 M 地区の合計は T 件。」（`frontend/lib/compare-summary.ts`）だけを出し、地区ごとの件数は下のグラフで読む。グラフが出ない回答（別の解析結果）では、前に「候補が最も多いのは○○で、N 件です。」（`filter.cls` があればその分類で）を付ける。合計が 0 なら「どの地区にも、候補はありません。」。この 2 つの文は、本文がもう同じこと（最も多い地区の名前と件数・候補が無いこと）を言っていれば出さない。
- `table`: **候補の一覧**（どの行にも候補 ID がある表）は、件数と同じ写真のカードで出す。並びは API が返した順（面積の大きい順）で、分類は添えない。はじめは 4 件で、残りはボタンで開く。返した件数が全体より少ないときだけ「全 N 件中、上位 M 件」を出す。題名は画面にも出し、カードの枠は重ねない。**それ以外の表**（使い方の表）は、API が返した列と行を、枠つきの表で出す。
- `map_focus`: 回答の中の地図が出るときは、カードを出さない（地図が同じことを見せる）。2 位以下のときと、地図が出ない回答（別の解析結果）では、1 文（「地図で、候補 N 件を目立たせて表示します」。候補が 0 件なら「地図で、この範囲を表示します」）と、ボタン「地図で見る」（2 位以下のときは、回答の下の「表示を切り替える」の「地図で見る」が代わる）。
- `detection_image`: 結果の `images` の写真（4 時点なら 2 枚ずつ 2 段）と、説明（地区・面積・最初に見つけた年・輪郭の注意。分類は書かない）と、出典。**写真を押すと詳細が開く**（ボタンは置かない）。別の解析結果の回答では、写真も、押すボタンも出さない。
- `panel_count`（`PanelCountCard`）: 枠なし。見出しは読み上げだけ。**枠は API が写真に描く**（§4.4）。
  - 写真が 1 枚なら、そのまま最大 512px で出す。2 枚以上は、3 列（幅 600px 以下は 2 列）の写真のカード（地区の名前と「N 棟」）。はじめは 6 枚で、7 枚からは「全 N 区画を表示」で開く。写真を押すと、その場で最大 512px に広がり、もう一度押すと戻る（`aria-expanded`。質問は送らず、拡大ビューも開かない）。
  - 写真の下に、枠の色の説明（「パネルを見つけた建物」「モデルが見つけたパネル」）、「パネルの面積は合わせて約 N m²（参考値。正しさは未測定）」、出典。0 棟なら出典だけ。2 地区以上で 0 棟（`photos` が空）なら、何も出さない（本文だけ）。
  - 別の解析結果の回答では、写真を読み込まず、「別の解析結果の写真は表示しません」と、区画の名前・棟数だけを出す。
- `accuracy`・`refusal`・未知の型・壊れた結果: 枠つきのカードで出す（`accuracy` に「根拠を見る」は無い）。拡大ビューは開かない。

#### 回答の中の図

実装は `frontend/components/AnswerFigure.tsx`・`frontend/lib/answer-view.ts` の `planAnswer`。ユーザー依頼 2026-11-25。読んで終わる数字だけでなく、グラフ・地図も会話の中で見られるようにし、大きく見たいときだけ拡大ビューへ広げる。

- **出る条件**（`planAnswer` の `figure`）: 順位が 1 位の結果が `compare` ならグラフ、`map_focus` なら地図。**図は、1 つの回答に多くても 1 つ**。`count`・候補の一覧・`detection_image`・`panel_count`・`accuracy`・`refusal`・知らない型・壊れた結果には出さない。**写真の比較（詳細）は図に入れない**（写真を押すと、拡大ビューが写真の比較で開く）。
- **位置・見た目**: 本文（比較は合計の 1 行）の下。幅は結果カードと同じ列（`--chat-w`）。枠・背景は結果カードの流儀（`.result-card` を重ねて使う。既存のトークンだけ。ライト・ダークとも読める）。頭の行は、図の名前（「地図」「グラフ」）と、右端の「拡大」ボタン。**回答の中の図は、分類で分けない**: 地図は `MapPanel` の `inline`（地図と現在表示の帯だけ。凡例は無く、印・形は全部同じ色・丸・実線で、名前は「候補・面積」。選択中の候補のカードに分類のバッジを出さない。ツールバー・集計の帯・「候補を一覧で見る」は拡大ビューの地図にだけ置く。戻す操作が無いので、地区の枠を押しても絞り込まない）で、**地図の枠（`.map-stage`）は固定の高さ**（`clamp(360px, 55vw, 420px)`。狭い幅でも 360px）。グラフは `AreaChartView` の `inline`（地区ごとの 1 色の棒と件数。分類の切り替え・説明・「表で見る」は無い。高さは中身のまま）。凡例が無いので、分類を絞った状態では「一部の候補に絞って表示しています」と言う。
- **状態は、その回答の拡大ビューと共有する**: 回答ごとの状態（タブ・絞り込み・強調・選んだ候補・寄せ先。`HomeClient` が持つ）を、図が読み、操作は同じ関数で、回答の鍵（`answerKey`）を渡して当てる（拡大ビューを開いているのが別の回答でも、その回答の図の操作は、その回答の状態にだけ当たる）。図で変えた絞り込み・強調・選択は、その回答の拡大ビューに引き継がれ、拡大ビューで変えたことは図に写る。状態が無い回答は、**はじめて図を出すとき**に、回答の結果から作る（絞り込みは「回答の条件」、強調・選択は `map_focus`・検出画像の候補。拡大ビューをはじめて開くときと同じ規則）。作るのは、地区の一覧と候補データが届いて（失敗も含む）から（それまでは、図の中身を出さず、「地図を読み込んでいます…」「グラフを読み込んでいます…」の枠）。
- **図の操作**: 地図の印・形を押すと、地図に留まる（拡大ビューは開かず、詳細も取らない。選択中の候補のカードが地図の中に出る）。地図の「写真を比べる」は、その回答の拡大ビューを**写真の比較で開く**（地図は動かさない）。件数・一覧の写真を押したときも、写真の比較で開き、地図もその候補へ寄せる。グラフの行と「強調表示を解除」は、その回答の状態を変える（集計の帯・地区の選択は、拡大ビューで）。グラフの図の「地図で見る」（絞り込み中だけ出る）は、押すと拡大ビューを地図で開く。
- **「拡大」**: 見える文字は「拡大」、読み上げの名前は「地図を拡大ビューで開く」「グラフを拡大ビューで開く」（地図の部品〔Leaflet〕のズームインの名前「地図を拡大」と取り違えないため）。押すと、その回答の拡大ビューを、その図の画面（地図・グラフ）で開く（`actions.expand` の `view`）。閉じたとき、フォーカスは、その「拡大」ボタンへ戻る（図の中の部品から開いたとき〔「写真を比べる」・一覧・グラフの「地図で見る」〕も、戻し先は、その図の「拡大」ボタン）。
- **重さ**: 地図（Leaflet）は、図が画面に近づくまでマウントしない（`IntersectionObserver`。見る枠はチャットのスクロール領域〔親の枠で切られるので、窓ではなくこの枠を基準にする〕・余白 200px。`frontend/lib/use-near-viewport.ts`）。`IntersectionObserver` が無い環境（jsdom・古いブラウザー）では、すぐマウントする。出す前の枠は、地図と同じ高さの読み込み中の枠（出たとき、下の内容が動かない）。**一度マウントしたら保つ**（離れても外さない）。グラフは HTML と CSS だけなので、すぐ出す。**図は外さない**（チャットは隠すだけ。一度マウントした地図は保ち、チャットを再び見せたときに大きさを取り直す〔`invalidateSize`〕。Leaflet は拡大ビューと図で 2 つになるが、隠れているほうには、操作も読み上げも届かない）。拡大ビューの地図と図の地図は、地区の選択の `id` が重ならない（`useId`）。
- **ホイール**: 図の地図は、フォーカスが地図に無いあいだ、ホイールで拡大・縮小しない（チャットをホイールで流すとき、地図の上を通っても止まらないように）。地図を押す・Tab で入ると、ホイールでも拡大・縮小できる（`LeafletMap` の `guardWheel`。図のときだけ。拡大ビューの地図は、いつもどおり）。指で触る端末（`pointer: coarse`）では、1 本指のドラッグも同じ決まり: フォーカスが地図に無いあいだはチャットのスクロールになり、地図を押すと地図を動かせる。2 本指の拡大・縮小は、いつでも地図が受ける（**実機では未確認**）。
- **読み上げ・キーボード**: 図は、名前つきの region（名前は「地図」「グラフ」）で、`aria-live="off"`。チャットの記録（`role="log"`・`aria-live="polite"`・`aria-relevant="additions"`）は、回答が増えたときに、増えた部分を読み上げるので、図の中身（地図の印・凡例・一覧）まで読み上げないよう、図の側を `off` にする（図を記録の外に置くと、見た目の並びと DOM の順がずれるので、記録の中に置く）。図の中の、自分で知らせる部品（地図の選択の知らせ。`aria-live="polite"`）は、そのまま読み上げる。地図の印・グラフの行・「拡大」は、すべて Tab・Enter・Space で届き、Tab で図の外へ抜けられる（フォーカストラップを作らない。`tabindex` は正の値を使わない）。**読み上げソフトでの挙動は未確認**。
- **壊れたとき**: 図の中身の描画が壊れても、図の枠と「拡大」は残り、中に日本語のエラー（`role="alert"`）と「もう一度表示する」を出す（チャット・ほかの図は巻き込まない）。

#### 拡大ビューを開く

実装は `frontend/components/HomeClient.tsx`。図の「拡大」・写真を押す操作・地図の表示の「地図で見る」・回答の下の「表示を切り替える」の地図とグラフ・最初の画面の「解析した地区を地図で見る」を**押したときだけ**開く（図の地図の「写真を比べる」・一覧、グラフの図の「地図で見る」も、図の中から開く操作）。**回答が届いても、拡大ビューは開かず、画面は替わらない**（図は回答の中に出るだけ。地図の表示の回答も同じ。拡大ビューへ広げるのは、押したとき）。**拡大ビューを開いているあいだに新しい回答が届いても、画面は切り替えない**（回答のタブに文字の印が付く。下の「新着の知らせ」）（別の回答のボタンを押したときだけ、その回答へ切り替える。切り替えは「新しく開いた」扱いで、フォーカスを移し直す）。回答が届いたことでは、フォーカスを動かさない。開く画面は、押したボタンで決まる: 地図の図の「拡大」＝地図、グラフの図の「拡大」＝グラフ、「地図で見る」（`map_focus`）＝地図（その候補を目立たせて範囲へ寄せる。最初の画面の「解析した地区を地図で見る」からなら全地区）、「表示を切り替える」の地図・グラフ＝その画面（一覧の「地図で見る」は、一覧の候補を目立たせて寄せる）、写真を押す・図の地図の一覧＝写真の比較（その候補を選び、地図もその候補へ寄せる）、図の地図の「写真を比べる」＝写真の比較（地図は動かさない）。開いたあとは、タブ（利用者の操作）でも画面を替えられる。

#### 拡大の単位は、回答 1 件

拡大ビューは同時に 1 つだけ。回答ごとに、地図・グラフ・写真の比較の状態（選んでいるタブ・絞り込み・強調・選んだ候補・寄せ先）を持ち、会話のあいだ保つ（保存はしない）。その状態は、回答の中の図と共有する（上の「回答の中の図」）。その回答を**はじめて図に出すとき・はじめて開くとき**の早いほうで、回答の結果から決める（絞り込みは下の「回答の条件」、強調・選択は `map_focus`・検出画像・写真を押した候補）。**開き直すときは、利用者が図・拡大ビューで変えたタブ・絞り込み・選択をそのまま残し**、押したボタンの画面を選ぶ。別の回答のカードを押すと、その回答の状態で開く（前の回答の状態は残る）。最初の画面の「解析した地区を地図で見る」は、回答を持たない 1 つの状態（全地区・地図）として扱う。**地図の拡大・移動は保たない**（閉じると地図は外れる。開き直すと、保っている寄せ先へ寄せ、無ければ地区の枠が収まる範囲を見せる）。窓の幅を変えても、回答ごとの状態と入力中の文は失わない（幅で形が変わらないので、開いている回答・選んでいるタブもそのまま）。

#### 見た目

実装は `frontend/components/HomeClient.tsx`・`ExpandedView.tsx`。モーダルでも横パネルでもない（[ADR 0008](decisions/0008-full-width-tabs.md)）。タブの操作と属性は、下の「拡大ビューのタブ」。

- **本体の全幅を使う 4 つのタブ**（回答・地図・グラフ・画像。2026-11-26 に名前を改めた）。本体は、サイドパネルを除いた枠。どの幅でも同じ形で、幅の測定・判定は無い。タブの名前は固定で、どの回答の図かは、質問の行で示す。
- タブの帯は、いつも本体の上端に出る（最初の画面から。回答のタブを選んだ状態。回答が届いても、画面は替わらない）。枠も背景も無く、下に細い線を 1 本引き、選んでいるタブは太字と下線 2px で示す。
- 帯の下は、選んだタブの画面: 回答のタブはチャット。地図・グラフ・画像のタブは、その回答の質問（長ければ省略）を示す行（右端に閉じる ✕）と、その下に画面。
- 地図・グラフ・写真の比較は、窓いっぱいに使う（余白・角丸なし。チャットの列だけ、幅 46rem で中央）。
- 地図・グラフ・画像のタブは、拡大ビューがまだ開いていないとき（最初の画面など）は、押すと、回答を持たない拡大ビュー（全地区。「解析した地区を地図で見る」と同じ状態）をその画面で開く（閉じたあとのフォーカスは、押したタブへ戻る）。
- **開いてからマウントする**（地図の Leaflet が、大きさの無い枠で始まらないように）。
- 閉じる手段は、質問の行の右端の ✕（読み上げの名前「閉じる」）と Esc の 1 通り。どの画面でも、拡大ビューを閉じて回答のタブへ戻り、ほかのタブの中身（地図など）を全部外す（タブの帯は残る。回答ごとの状態は保つ）。
- アニメーションは `prefers-reduced-motion` に従う。
- **新着の知らせ**: 回答以外のタブにいる間に回答が届いたら、回答のタブに**文字の印**（色や点だけにしない）を出し、**空のまま先に置いてある**ライブ領域（`role="status"`。フォーカスは移さない）へ、短い 1 文「新しい回答が届きました」を入れる（毎回の数や点の変化は読み上げない）。回答のタブを選んだら、印を消す。

#### フォーカス・閉じる

**利用者の操作で開いたとき**、フォーカスを拡大ビューへ移す（選んでいるタブ。詳細の見出しへ移す操作のときは、その見出し）。拡大ビューの内容を別の回答へ切り替えたときも、新しく開いた扱いで移し直す。回答が届いたこと・窓の幅が変わったことでは、動かさない。閉じる（✕・Esc）と、開いたボタンへ戻す（そのボタンが無ければ、チャットの入力欄）。Tab は、いま表示している画面（タブの帯と選んでいるタブの中身）を巡る。**Esc**: 拡大ビューの中の Esc は（写真の比較の詳細の中でも）、拡大ビューを閉じる（例外は、地図で候補を選んでいるとき。地図の既存の動作のまま、1 回目の Esc は選択の解除だけ、2 回目で閉じる）。回答のタブを見ているときの Esc は、何も閉じない。開く・閉じるを、live region で知らせない（フォーカスの移動で足りる。知らせるのは、上の新着だけ）。

#### 「新しい会話」

チャット列のボタン・サイドパネルのボタン。拡大ビューを閉じ（回答のタブへ戻る）、回答の中の図も含めて会話を空にし、回答ごとの状態をすべて捨てる（前の会話の絞り込み・強調・選んだ候補・タブ・寄せ先が、次の会話に残らないように）。

#### チャットの最初の位置

実装は `frontend/components/chat/ChatPanel.tsx`。開いた直後（発言が 1 件も無い）は、チャットの一覧を一番上のままにして、説明の見出し「パリ近郊の街の変化を、写真と会話で調べる」から読み始められるようにする。発言の追加・送信中・失敗の変化のあと（発言が 1 件以上）だけ、いちばん下へ動かす。「新しい会話」で発言が 0 件に戻ったときは、一番上へ戻す。

**最初の画面に出すもの**: 最初のチャット画面は、見出し・1 行の説明（候補であり新築と断定しない）・地図のボタン・質問の例だけを出し、対象・地区の名前・比較・出典・分類・範囲外の質問は「くわしく」（閉じた状態）に入れる。入力欄の下にモデル名の注記は出さない（モデルの印は、どこにも出さない）。

#### 拡大ビューのタブ

実装は `frontend/components/ResultArea.tsx`（拡大ビューの中身）。

- WAI-ARIA の tabs で、選ぶと同時に切り替わる（自動の有効化）。APG（W3C）が勧める形（地図・グラフ・画像の画面は、開いたときにマウント済みで、切り替えに遅れが出ないため）。これは初期値で、実画面で、地図の初回の読み込みの遅れが目立てば、手動（Space・Enter）に変える（**実画面で決める**）。
- 選んでいるタブだけが Tab キーの順に入る（ローヴィング `tabindex`。ほかは `-1`）。タブの間は ←・→・Home・End で動き、矢印キーは端で反対側へ回る。Alt・Ctrl・Cmd・Shift が付いた組み合わせは、ブラウザー・OS の操作なので処理しない。
- 拡大ビューを開いているあいだは、4 つの画面をどれも外さず、選んでいない画面は `hidden` で隠すだけにする（地図の位置・拡大と、チャットの入力中の文・受信・スクロール位置を保つため）。「回答」のタブを選ぶだけなら、拡大ビューは閉じず、タブの帯も、ほかのタブの中身も保つ。
- `tablist` に名前（`aria-label`）、各 `tab` に `aria-controls`（画面がまだ無いタブ〔拡大ビューを開く前の地図・グラフ・画像〕には付けない）、選んでいるタブだけ `aria-selected="true"`、各 `tabpanel` に `aria-labelledby`。
- パネルの先頭にフォーカスできる内容が無い画面は、`tabpanel` に `tabindex="0"`（回答のタブの画面がこれ。先頭の要素がフォーカスを受けないため。APG の注 4）。
- ローヴィング `tabindex` は、APG の本文ではなく、例のコードと属性の表にある（2026-11-26 に、APG のタブのパターンと自動有効化の例の JS を読んで確認した。矢印キーの端での回り込み・Home／End〔任意〕・自動有効化は「遅れなく表示できるとき」に勧める、も同じ）。

#### 画面が替わるときのフォーカス

見ていた画面の中（詳細の「地図で見る」・グラフの「地図で見る」など）にフォーカスがあるまま、その画面が隠れるときだけ、選ばれたタブへフォーカスを移す（フォーカスが消えないように）。タブの操作と、画面の外にあるフォーカスは、動かさない。

#### 回答の条件

実装は `frontend/lib/result-view.ts` の `MapFilter`・`filterFromResults`。回答の `count`・`compare` が持つ `filter`（§4.5）を、拡大ビューの地図・グラフ・集計の帯へ、**同じ条件で**反映する（その回答の図を**はじめて出すとき**・拡大ビューを**はじめて開くとき**の早いほう。あとは、利用者が変えた状態を保つ）。候補の一覧へは、下記のとおり（地区は 1 つのときだけ）。

- 地区: `area_id`（1 つ）ならその地区、`area_ids`（2 つ以上）ならそれらの地区、どちらも無ければ全地区。複数のときの表示名は、API の `scope`（例「ナンテール」）をそのまま出し、`scope` が無ければ「N 地区」と数だけ言う（件数・座標・面積と同じく、LLM の文章や推測で作らない）。複数のとき、地図はそれらの地区の候補だけを描き、地区の選択ボックスの先頭に「{scope}（複数の地区）」を出し、集計の帯（分類ごとの件数）はそれらの地区の和にし、グラフはそれらの地区の行だけを出す。
- 分類: `count` の `cls` があればその 1 分類だけ、無ければ画面の 3 分類すべて。知らない文字列の分類は、条件が無いものとして扱う（存在しない分類で地図が空にならない）。`compare` の `cls` は並べ替えの分類で、分類の条件にはせず、3 分類すべてにする。
- パネル: `with_panels` があれば「パネルがある候補だけ」（`withPanels`）。写真のカード・地図・一覧・グラフ・集計の帯のすべてに効く。数は `/api/areas` の `panels.candidates`、地図と写真のカードは `has_panel` で絞る。地区・分類を選び直しても保ち、「条件を解除」で外れる。
- 1 つの回答に条件を持つ結果が複数あれば、最後のもの。1 つも無ければ、いまの絞り込みのまま。条件が空（全地区・全分類）なら「すべて」に戻す。
- 回答に「対象・条件」の行は出さない（2026-11-26。[ADR 0013](decisions/0013-one-view-per-answer.md)）。件数の本文が、地区の指定と数えた範囲を言う（§4.5）。比較・一覧・地図の表示の回答には、1 区画の大きさの注記は出ない（最初の画面の「くわしく」にある）。
- 利用者が地図・グラフで地区・分類を選ぶと、その回答の絞り込みを書き換える（図でも拡大ビューでも同じ。どちらにも写る）（地区を 1 つ選ぶと、複数地区の条件は外れる）。集計の帯の「条件を解除」で、すべてに戻す。
- 候補の一覧は、API が地区も分類も 1 つしか受けない（契約は変えない）。地区は、対象が 1 つの地区のときだけ、その地区で絞る。複数の地区のときは、一覧の本体を出さず、「地区を 1 つに絞ると、一覧が出ます。」と言う。分類は、1 つだけ表示しているときはその分類で絞り、2 つ以上を表示しているときは分類で絞らずに出す（この旨を、一覧の見出しの直後に書く）。

#### 印・形を押したとき

地図に留まる（画面を替えない）。その候補を強調し、**選択中の候補のカード**を地図の中に重ねて出す（「選択中の候補」・分類のバッジ〔回答の中の地図には出さない〕・候補 ID・「写真を比べる」ボタン。`frontend/components/map/MapPanel.tsx`）。カードは地図の枠（`.map-stage`）の中の下端の中央寄せ（下から 30px。幅は 520px まで）で、地図の大きさは変わらないので、押した印は動かない。DOM では地図の本体より後ろに置く。`onComparePhotos` が無いとき、または選んだ ID が地図の候補データに無いときは、カードを出さない。カードを避けて地図を動かす処理は無い（地図の下端に近い印は、カードの下に隠れることがある。実画面では未確認）。押したときだけ、「写真の比較」へ切り替える。

- 読み上げ: 見えない live region（`aria-live="polite"`・`aria-atomic="true"`。`role="status"` は、タイルの通知に譲る）を常に描き、選ぶと「候補 {id} を選びました。「写真を比べる」で写真を比べられます。」を出す。選択が外れる・カードを出さないときは空にする。
- 拡大ビューの候補の一覧と、チャットの写真から開く操作は、「開く」操作なので、写真の比較へ切り替えて、地図もその候補へ寄せる。寄せるときの余白は四方 32px（詳細は地図に重ならないので、右端をあけない）。

#### 写真の比較

実装は `frontend/components/CandidateDrawer.tsx`（旧: 重なって開くドロワー）。候補を選んでいないときは、選び方の案内を出す（この枠はフォーカスを受ける。フォーカスの輪は、親の `overflow` に切られないよう、枠の内側に描く）。選んでいるときは、その候補の詳細を、このタブの中に埋め込んで出す（地図に重ならない）。内容は、写真を見せる年（§5.2）の切り出し画像を古い順に並べる（4 枚は、幅が 860px 以上なら 1 列、狭ければ 2 枚ずつ。下に、出典と撮影の月。`/api/candidates/{id}/image`。パネルがある候補では、写真の下のチェックボックスで、2024 年の写真のパネルの枠を消せる。既定は出す）、分類のバッジ、「モデルが最初に見つけた年」（`first_year`。年か、「決められません」と理由〔建て替えの候補・途中で見つけていない年がある〕。間の年を調べていない解析結果では、節を出さない）、「屋根の太陽光パネル」（`panel`。見つけた〔面積は参考値〕・見つけていない・この解析結果では調べていない、の 3 通り。前の 2 つには、見まちがいや見落としがありえることを添える）、分類の平易な説明、根拠の数字（`evidence`）、位置、データの出どころ、「地図で見る」（地図のタブへ切り替えて、その候補へ寄せる）、閉じるボタンは持たない（閉じるのは、拡大ビューの ✕・Esc）。チャットの写真を押して開いたときは、その候補を選び、見出しへフォーカスを移す。

- **詳細は、「写真の比較」が一度見えるまでマウントしない**（`frontend/components/HomeClient.tsx` の `PhotosPanel`）: 地図の印を選んだだけでは、`GET /api/candidates/{id}` を呼ばない（印を続けて押しても 0 回）。「写真を比べる」を押す・「画像」のタブを選ぶ・チャットの写真を押して開く、のどれかで写真の比較が見えたときに、初めてマウントして 1 回取る。一度見えた詳細は、別のタブへ替えても保ち、戻しても取り直さない。選んだ候補が替わったら、前の詳細は外し、新しい候補は、また見えるまでマウントしない。見えたときにマウントするので、見出しへフォーカスを移すかどうかも、そのときの選び方で決まる（「写真を比べる」とチャットの写真は移す。タブ操作は、フォーカスを奪わない）。
- **閉じたあとのフォーカス**: 詳細だけを閉じる操作は無い。✕・Esc は拡大ビューごと閉じ、フォーカスは開いたボタン（無ければ入力欄）へ戻る（上の「フォーカス・閉じる」）。候補の切り替えで見えていない詳細が外れ、フォーカスが body に落ちたときは、開く前の場所へ戻す（フォーカスが別の所にあれば動かさない）。選択は、その回答の状態に残る。

#### 幅

チャットは常に 1 列（会話・「新しい会話」の行・入力欄・最初の画面は、幅 46rem（`--chat-w`）の列を中央に置く。左右の余白は `--chat-pad` = `max(1.25rem, (幅 − 46rem) / 2)` で、3 つとも同じ式。外側の枠・背景・角丸は無い。420px 以下は余白 0.75rem）。回答の中の図も、この列の中（結果カードと同じ幅）。常設の結果領域は無く、結果領域が見える所までのスクロールも無い。拡大ビューは、全幅の 4 つのタブ（上の「見た目」）。地図・グラフ・写真の比較が本体の全幅になるので、写真の比較の中身に、最大幅（読みやすい上限）は設けていない（必要になれば、実画面で決める）。

#### チャットの見た目

実装は `frontend/components/chat/ChatPanel.tsx`・`Composer.tsx`・`app/globals.css`。ユーザー決定 2026-11-25: DocuNavi のチャットと同じ見た目にする。値は DocuNavi の `frontend/src/styles.css` の宣言をそのまま写す。

- **質問**は右寄せ・最大幅 85%・枠なしの無彩色の淡い背景（`--surface-muted`）・文字は通常の色・1rem。
- **質問の前**に、送った時刻を中央に薄く出す（`<time>`。「今日 9:05」「昨日 20:41」「11月14日 21:02」「2025年11月14日 21:02」。`frontend/lib/sentAt.ts`。時刻は端末で付ける画面だけの値で、`/api/chat` へは送らない。送信に失敗した質問にも付き、「もう一度送る」で時刻は変えない）。
- **回答の本文**は 1rem・行間 1.85・`--text-body`（少し淡い色）。結果カード・表の文字は、これまでの大きさ。
- **入力欄**は角丸の 1 つの枠（フォーカスが中にあるあいだ、主色の縁とフォーカスの輪）で、中に伸びる入力（`textarea`。1 行から最大 13rem）と、下の行の右に**丸いアイコンだけの送信ボタン**（名前「送信」・title「送信（Enter）」）。Enter で送り、Shift+Enter で改行し、日本語入力の変換を確定する Enter では送らない。空・空白だけの間と、返答待ちの間は、ボタンも Enter も送らない。
- **続けて聞く**（DocuNavi の `.follow-ups`・`.follow-up` と同じ宣言。`frontend/components/chat/ChatPanel.tsx`）: 回答が届いたあと（返答待ち・失敗のときは出さない）、会話の中の、最後の回答の下に、上に区切りの線を引いて、まだ聞いていない質問の例を最大 2 件、縦に並べる（その上に、あれば「表示を切り替える」の組。こちらは見出しの文字を出し、小さいボタンを横に並べる）（枠なし・0.85rem・`--text-muted`・先頭に「↳ 」・触れると主色と下線。見出しの文字は出さず、名前は aria-label「続けて聞く」）。押すとその質問を送り、入力欄へフォーカスを移す。以前の、入力欄の上の丸い質問の例の行は無い。
- **最初の画面の質問の例**は、DocuNavi の `.example-chips`・`.example-chip` と同じ宣言（幅いっぱいの角丸の長方形のボタンを縦に並べる。違いは、幅を 34rem までにすることと、見出しとの間の余白だけ）。範囲外の例は、破線の枠でも区別する。
- 「**新しい会話**」のボタン（入力欄の上。同じ幅の列の右端）は、1023px 以下だけで見える（1024px 以上は、サイドパネルの同じ処理のボタンだけ。DocuNavi のチャットには無い）。

### 地図（拡大ビュー）

IGN の公開タイル配信を直接読む（標準地図 Plan IGN・2014・2018・2021・2024 年の BD ORTHO。帯の外・範囲外のタイルが 404 でも崩れない。出典の表示）。解析した 12 地区の枠を描く。候補のポリゴンを分類の色（色だけに頼らず、形・線種・分類の印でも区別）で描く。パネルは縦の flex で、地図（`.map-stage`）が、上下の帯の残りの高さをすべて取る（最小 320px）。帯は縮めず、中身が収まらないときだけ、パネルがスクロールする。上から、次の順に並べる。帯（ツールバー・集計の帯・現在表示の帯）は、幅が足りなければ折り返す（はみ出さない）。

- **ツールバー**: 地図の種類・「解析した地区の枠」・「パネルの枠」・地区の選択を、1 行に並べる（狭い幅では折り返す）。写真のボタンは年だけを見せる（「写真」の見出しのあとに「2024 年」「2021 年」「2018 年」「2014 年」。読み上げの名前は「2024 年の写真」）。「パネルの枠」（パネルを調べた解析結果だけ。既定で付いている）は、`/api/panels.geojson` の形を水色で候補の形の上に描く。候補の形と同じ拡大の段からで、押せない（下の候補が受ける）。2024 年でない写真では描かず、チェックを無効にする（調べたのは 2024 年の写真だけのため）。回答の中の図には描かない。ボタン・選択・チェックは 36px。
- **集計の帯**（`frontend/components/map/SummaryStrip.tsx`）: 「対象」・分類ごとの件数・（条件があれば）「条件を解除」。数字は `/api/areas` の件数を足したもので、地区の条件だけを反映する。**分類ごとの件数は、そのまま表示の切り替えのチェックボックス**（`role="group"`「表示する分類（色・線・形で区別）」）で、分類の印（色・線・形）・短い名前・件数を 1 つのラベルにまとめる。**地図に重ねる凡例は無い**（同じ内容を 2 か所に出さない）。押すと `filter.classes` だけを替え、地区（`areaId`）と複数の地区（`areaIds`・`scope`）の条件は保つ。選んでいる分類は、色だけでなく、チェック・太い枠・地色で見分ける。外した分類は「（非表示）」。分類の一部だけを表示しているときは、「全 m 件のうち、表示中 n 件」と「条件を解除」を出す。パネルを調べた解析結果では、分類の前に「パネルがある候補だけ」のチェックボックスと件数を置く（既定は外れている）。付けると、分類ごとの件数もパネルがある候補の数になる（m は、パネルで絞る前の件数）。読み上げの名前は、分類の名前と件数（例「2014 年は未検出、9 件」）。
- **地図**: 地図の上に重ねるのは、候補の読み込み中（`role="status"`）と、読み込みの失敗（`role="alert"`。再試行つき）の、小さい通知 1 つだけ。候補と地区の一覧が両方失敗したときは 1 つにまとめ、再試行は両方を取り直す。下端に、選択中の候補のカード（上の「印・形を押したとき」）。
- **現在表示の帯**（`.map-status`。1 行。長いときは折り返す）: 現在の表示・「強調表示を解除」・案内「印・形を選ぶと「写真を比べる」が出ます。」・地図についての通知（写真が無い範囲のタイルの通知は `role="status"`。「候補は印で表示しています。拡大すると建物の形が見えます。」〔パネルの枠を出す設定なら「建物の形とパネルの枠が」〕。候補が 0 件のときの文。枠を描いているときの「水色の枠は、モデルが見つけたパネルです（見まちがいや見落としがありえます）。」と、パネルを読み込めなかったこと）。**通知は、地図に重ねず、この帯に出す**。
- **「候補を一覧で見る（面積の大きい順）」**（既定は閉じている）: 一覧の項目のフォーカスの輪が切れないよう、スクロールする枠に 6px の余白を取る（負の余白で位置は保つ）。

### グラフ（拡大ビュー）

実装は `frontend/components/chart/AreaChartView.tsx`。拡大ビューのグラフは、地区ごとの件数を、3 分類の積み上げ横棒で出す（回答の中の図は、上の「回答の中の図」）（棒は HTML と CSS だけ。色・縁の線・模様で分類を区別）。合計の多い順。行を押すとその地区だけに絞り込み（もう一度押すと全地区へ）、凡例のボタンで分類を切り替える。どちらも、地図と共通の絞り込み。「表で見る」で、同じ数字を表でも読める。棒の区間には件数を書く（棒に対して十分な幅があるときだけ。模様の上でも読めるよう、地色の小さな札に載せる）。0 件の地区は行にせず、「0 件の地区（N）」の 1 行にまとめる（選んでいる地区は 0 件でも行に残す。全地区の数字は「表で見る」に残る）。未判定がグラフに出ているときは、凡例の下に、その意味を 1 行で書く。

**「地区ごとの、パネルを見つけた建物の数」**: パネルを調べた解析結果では、候補のグラフの下に続けて置く（切り替えにしない。[ADR 0019](decisions/0019-panel-candidates.md)）。`/api/areas` の `panels.buildings` を、1 色の棒と「N 棟」で、多い順に出す。0 棟の地区のまとめと、行を押したときの地区の絞り込みは、候補のグラフと同じ。候補でない建物も入ること、見まちがいや見落としがありえること、合計と、区画の境で切れた建物を両方の区画で数えていることを書く。結果に `panel_count`、または `with_panels` の件数（`count`）・比較（`compare`）がある回答から開いたときは、このグラフを上にする（絞り込みを替えても、順は変わらない）。回答の中の図には出さない。

### `/accuracy`

`/api/metrics` の数字。調整用／評価用の区別、「新築の再現率: 未測定」、閾値は未検証の初期値であることを書く。**順は、要点（見出しの数字 3 つ・閾値の注意）→ 既知の限界 → 出典と規約 → 「詳しい測定を見る（開発者向け）」（はじめは畳む。調整用と評価用の表・写真の年の比較・選んだ設定・地区ごとの値・評価の注記・由来）**（2026-11-25、ユーザー決定。長い説明を最初に読ませない）。**別のデータの参考値**（plan の F3 の③）: アプリの写真で測っていない解析結果で、モデルと固定の倍率・閾値が、測ったもの（FLAIR-HUB・2.0・0.6）とそろって一致するときだけ、要点の「未測定」の下に、FOTBCD の値を 2 つの表で出す。上が「調整に使っていないデータの値」（test）、下が「調整に使ったデータの値」（val）。どちらも、建物の抽出の F1・新築の再現率・新築の精度で、3 県の全体と県 92＝§6.1 の `lowres` の併記 `with_edge`、最後の列は、県 92 の同じ場所を IGN の配信タイルで測った値＝§6.1 の「アプリの写真で測る」の `with_edge`。「このアプリの 12 地区で測った値ではない」と先に断り、県 92 の正解の新築が少ない（test で 41 件・val で 68 件）ことも書く。値は `frontend/lib/validation-reference.ts` に持つ（モデルか設定を変えたら出なくなる。測り直したら書き換える）。**パネルの参考値**: パネルを調べた解析結果では、要点に「太陽光パネルのある建物: 未測定」を足す。モデル・版・閾値・面積の下限が §6.3 で測ったものと同じときだけ、その下に BDAPPV のテスト用の値を出す（有無の F1・ある写真で「ある」と答えた割合・「ある」と答えた写真に本当にあった割合・無い写真で「ある」と答えた割合。値は `frontend/lib/panel-reference.ts`）。「このアプリの写真での値ではない」「写真 1 枚ごとの有無で、建物ごとに数えた値ではない」と先に断る。入口は、アカウントのメニューの「このアプリの精度」と、チャットの精度カードのリンク。

- 見出しの数字（物体単位 F1・画素 IoU）には、**どの年の写真で測った値か**を明記する（`protocol.year`。無ければ 2014）。「再現率」は、「建物の抽出の再現率（正解の建物データに対する値）」と「新築の再現率（未測定）」を、必ず修飾して書き分ける。
- `year_compare` があれば、もう一方の年の写真での値と、年で比べる表を出す。無い・形が違うときは、その部分を出さず、画面は落ちない。
- 限界欄に、`existing_absent_in_2014` から描く「2014 年の写真での見落とし」（既存の建物のうち、2014 年の抽出が何も見ていない割合。正解データの代わりにならない）、参照と写真の時期のずれと物体単位の適合率が合成値であること、年ごとの再現率の違い（数字だけ。原因は書かない）を載せる。数字はデータから描き、手書きにしない。
- 評価の内部のキー名（`pixel_iou` など）は、日本語の見出しにする。
- **既知の限界と、出典と規約**: 既知の限界（写真が無い期間・比べるのは 2 時点・地区は新築の多い場所・タイルの縁・誤検出の可能性・対象範囲・未実装のもの＝衛星の「変化の当たり」・人による確認・公開。精度を測っていないときは「正解が無い」も）と、出典と規約（IGN の公開タイル配信と BD ORTHO＝Licence Ouverte 2.0、地区の選び方に使った FOTBCD の作者と CC BY 4.0、モデル `IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet`＝提供者 IGN・Licence Ouverte 2.0（Etalab 2.0）・最終更新 2026-04-28・パネルのモデル `gabrielkasmi/bdappv-models` と学習データ BDAPPV の作者＝CC BY 4.0、基にした重み〔Mayer ら 2022「3D-PV-Locator」・MIT〕とその学習の写真の提供元〔Geobasis NRW・openNRW〕（[ADR 0017](decisions/0017-panel-model-and-data.md)）・写真を機械学習に使うことは利用規約に記載が無い）。限界の「タイルの縁」は、地区の縁で切れた建物を見えている部分だけで分類し、面積が実際より小さい場合があること（精度を測っているときは、測定で縁の建物を外すことも）。「誤検出の可能性」は、目で見て確かめた誤りの例（道路の上を建物と判定・隣り合う建物が 1 つの形にまとまる）と、見落としもあること。

### 転送・依存・技術

- ブラウザから API へは、同じオリジンの `/api/*`（`frontend/proxy.ts` が転送する。転送先は実行時の環境変数 `API_URL`）。ただし `/api/auth/*`（ログイン・JWKS）は web 自身の Route Handler が受け、api へは転送しない（§2.1）。
- ログインの依存: `better-auth` 1.7.18 と `pg`（版を固定し、ロックファイルに含める）。ほかの新しいサービス・言語・DB は足さない。
- 技術: Next.js（最新の安定版を、版を固定して）、React、TypeScript strict、Node 24、`output: "standalone"`。地図は Leaflet（版を固定）。`npm ci` で入れる（ロックファイルをコミット対象に含める）。

### 7.1 会話の履歴（ログイン中だけ）

位置づけ: **実装済み**（2026-11-25。`frontend/components/ConversationList.tsx`・`HistoryProvider.tsx`・`chat/ChatPanel.tsx` ほか。API の形は §4.4、保存の動き・認可は §2.3）。実画面（ライト・ダーク・狭い幅・読み上げ）の確認は、一部だけ（下の §7.1.8）。サイドパネルの枠・アカウントのメニュー・拡大ビューは、§7 のとおり。本文の〔J5〕・〔J6〕は、ユーザー決定ではなく起草者の判断（§2.3 の冒頭。ADR 0006）。

#### 7.1.1 置き場

- **幅 1024px 以上の左サイドパネル（開いた表示）の中、「新しい会話」の下・アカウントの上**に、「会話の履歴」の領域がある（DocuNavi は「新しい会話」の下・アカウントの上）。残りの高さを使い、中だけをスクロールする。見た目は DocuNavi の `thread-*` に合わせ、TownScan の色の変数を使う。
- 細い帯（閉じた表示）では、一覧を出さない（DocuNavi と同じ。履歴・文字は隠す）。「新しい会話」は「＋」のアイコンで出す。
- **1023px 以下は、重ねて開くサイドパネルにも、同じ一覧を出す（2026-11-25 にユーザーが決定。初版は出さない決定だったのを改めた）。** 一覧は、パネルを開いたときだけ描く（閉じている間は描かない）。会話を選ぶと、パネルを閉じてその会話を開く。削除・状態の出し分け（§7.1.2）は広い幅と同じ。一覧の取得は幅によらず、ログイン中なら 1 回行う。パネルの幅は最大 18rem（§7）。DocuNavi は、狭い画面でもサイドバーを開く作り（閉じると完全に隠す。`useWideScreen`・`ws-shell[data-side]`）で、狭い画面の一覧は、CSS のコメントで「崩れないことの確認だけで、モバイル向けの最適化はしない」とある（`styles.css`）。TownScan は、狭い幅でも一覧を使えるようにする。実画面での確認（狭い幅・読み上げ）は §7.1.8。

#### 7.1.2 一覧の状態

見出しは「会話の履歴」、領域の名前（読み上げ）は「会話の一覧」（DocuNavi と同じ文言）。

| 状態 | いつ | 表示 |
|---|---|---|
| ログインしていない（ログインを使える設定） | 未ログイン | 1〜2 行の案内「ログインすると、会話を保存して、ここから開き直せます。」と、`/login` への入口。何も無いのと区別がつくように、領域は出す（DocuNavi も、使えない理由を示すため、領域を出す） |
| ログインを使えない設定 | `isAuthConfigured()` が偽 | 「ログインを設定していない環境では、会話は保存されません。」。入口は出さない |
| 読み込み中 | 最初の取得 | 「読み込み中…」（`role="status"`） |
| 失敗 | 取得の失敗 | 「会話の一覧を取得できませんでした。しばらく待ってから再試行してください。」（`role="alert"`）＋「再読み込み」（DocuNavi と同じ文言） |
| 空 | 0 件 | 「まだ会話がありません。質問を送ると、ここに並びます。」（DocuNavi と同じ文言） |
| 一覧 | 1 件以上 | 項目の並び（§7.1.3） |
| ログインの期限切れ | 取り直しても 401（§7.1.7） | 「ログインの有効期限が切れました。ログインし直してください。」＋`/login` への入口 |

- **未ログインのとき、履歴の API を呼ばない。** 画面の中の会話は、今までどおり。
- 取り直している間も、前の一覧を出し続ける（ちらつかせない。DocuNavi と同じ）。
- 文言は、未ログイン・設定なしの 2 つとも、この文書の案のとおりで決定（ユーザー決定。ADR 0006 の D12）。

#### 7.1.3 項目と操作

- 項目は、題名（`title`。長いときは「…」で省く。`title` 属性に全文）と、更新時刻（`ja-JP`・月日と時分。DocuNavi の `formatTime` と同じ）。開いている会話に `aria-current="true"`。
- 項目を押す → その会話を開く（§7.1.4）。**生成中（`sending`）は、開いている会話を削除できず、別の会話にも移れない**（生成が止まってしまうため。DocuNavi と同じ）。
- 一覧は、回答が最後まで届く（または止まる）たびと、削除のあとに取り直す（DocuNavi の `settledCount`）。
- **「新しい会話」**（サイドパネルのボタンと、チャット列のボタン。どちらも同じ処理）: 返答待ちの通信を止め、発言を 0 件に戻し、**開いている会話 ID を忘れる**（`sessionStorage` の値を消す。「保存を飛ばした」印も戻す。§7.1.7）。次に送るとき、新しい `conversation_id` を作る。拡大ビューは、§7 の「新しい会話」のとおり（閉じて、回答ごとの状態を捨てる）。ほかのページ（精度）からは、ID を消してからホームへ移る。
- **ほかのページ（`/accuracy`）で項目を押す** → 開く会話の ID を `sessionStorage` に書いてから、ホーム（`/`）へ移る。ホームのチャットは、立ち上がったときに保存された ID を見て、開き直す。
- **ログイン中は、`/accuracy` から `/` へ（ロゴ・ブラウザーの戻る）戻っても、`sessionStorage` に会話 ID があれば、最後に開いていた会話を開き直す**（決定。ログインしていないときは、ほかのページへ移ると会話が消える。「新しい会話」は ID を消してから移るので、開き直さない）。

#### 7.1.4 開き直し（再開）

1. 押したら、返答待ちを止め、発言を空にし、**拡大ビューも「新しい会話」と同じに閉じて、回答ごとの状態を捨て**（前の会話の絞り込み・強調・選んだ候補・タブ・寄せ先が残らないように）、会話 ID を `sessionStorage`（キー `townscan:conversation_id`。タブごと）に書く。
   - **新しい会話の ID を `sessionStorage` に書くのは、`conversation_id` つきで送った最初の回答が届いたとき**（保存されたとき）〔J6〕。最初の送信が失敗した・保存を飛ばして送り直した（§7.1.7）のに ID だけが残り、再読み込みで「見つかりません」になるのを避ける。
2. `GET /api/conversations/{id}/messages` を取る。取っている間、チャット欄には説明（`Welcome`）ではなく「これまでのやり取りを読み込んでいます…」（`role="status"`）を出す（DocuNavi と同じ文言）。取得の間に別の会話へ移った・新しい会話にした・送信を始めたなら、遅れて届いた結果は捨てる（DocuNavi の `jobRef`）。
3. 届いたら、`ChatEntry`（`role`・`content`・`results`・`tool_calls`）として並べる（形が合わない `results` は、壊れずに飛ばす）。以後、続きを送れる（送る `messages` は、画面の発言から作り、`conversation_id` を付ける）。並べた位置は、「回答が届いたあと」の規則（長い回答は質問の先頭が見える位置）と同じ。**拡大ビューは開かず、画面は替えない**（回答が届いたときと同じ。§7）。回答の中の図は、回答が届いたときと同じく、回答の中に出る（地図は画面に近づくまでマウントしない）。解析結果が変わっていた回答の扱いは §7.1.5。
4. **失敗:** 「過去のやり取りを読み込めませんでした。もう一度読み込むか、新しい会話を始めてください。」（`role="alert"`。DocuNavi と同じ文言）＋「再試行」＋「新しい会話」。失敗しても会話 ID は捨てない（再試行できるように）。
5. **404（会話が無い）は、失敗と分ける:** 「この会話は見つかりませんでした。削除されたか、保存の上限（1 人 50 件・最後の動きから 7 日）で消えた可能性があります。」を出し、会話 ID を忘れる（`sessionStorage` を消す）。DocuNavi は 404 も同じ失敗の表示で、再試行しても直らない（保存期間を過ぎたタブで起きうる）。この差は、TownScan が上限を持つため。**文は「可能性」で書く:** 50 件の整理は保存のたびに効くが、7 日の掃除は手で流す（§2.3.8）ので、7 日を過ぎた会話が必ず消えているとは言えない。
6. **再読み込み・ホームへの戻り:** ログイン中は、`sessionStorage` に会話 ID があれば、立ち上がりのときに自動で開き直す（DocuNavi の `restoredRef`）。DocuNavi の `docs/api.md` は「ページの再読み込みだけでは取得しない」と書くが、コード（`useChat.ts`）は取得する。コードに合わせた。ログインしていないときは、ID を見ない（残っていれば消す）。
7. 読み上げ: 開き直しで並べる発言は、読み上げない（並べ終えるまで `aria-busy` を真にする。実際の読み上げでの挙動は未確認）。フォーカスは動かさない（押した一覧のボタンに残す）。

#### 7.1.5 開き直した会話の、拡大ビューと解析結果の食い違い

拡大ビュー（地図・グラフ・写真の比較）の回答ごとの状態（選んでいるタブ・絞り込み・選んだ候補・強調・寄せ先）は、保存しない。**保存した回答の `results` から、その回答をはじめて図に出すとき・はじめて開くときの早いほうで決める**（§7「拡大の単位は、回答 1 件」。通すのは保存された値だけで、値を作り直さない）。

規則:

0. 開き直しの始めに、拡大ビューを「新しい会話」と同じ状態へ戻す（閉じて、回答ごとの状態を捨てる。§7.1.4 の 1）。
1. 開き直した会話の回答を並べても、**拡大ビューは開かず、画面は替わらない**（回答が届いたときと同じ。§7）。そのため、読み上げ・スクロール・フォーカスの移動も無い。
2. **待つ:** 規則 3 の比較は、`GET /api/health`（`HealthProvider`）の読み込みが終わってから（成功・失敗どちらでも）、1 回だけ行う。終わるまでは、規則 4 と同じに、拡大ビューへ進むボタンを押せなくし、図と写真を出さない（注意書きは、別の解析結果と分かってから出す）。
3. **解析結果（run）が変わっていたら、その回答は「別の解析結果に基づく回答」として扱う**（拡大ビューを開かせない。規則 4）。回答ごとに、作ったときの run といまの run を比べる:
   - 作ったとき: 回答の `results` の `provenance.run_id`（`refusal` には無い）と、その回答の `run_created_at`（§2.3.2・§4.4）〔J4〕。
   - いま: `GET /api/health` の `run.run_id` と `run.created_at`（`HealthProvider` が持つ）。
   - **`run_id` が同じでも、`run_created_at` が違えば、別の解析結果。** 実データの `run_id` は run のフォルダ名（`pipeline/run_postprocess.py` の `default_run_id`）で、`created` の既定は現在時刻。ローダーは同じ `run_id` の行を消して入れ直す（`pipeline/load.py` の `write_run`）。同じ run を後処理し直して読み込み直すと、候補 ID・件数が変わっても `run_id` は同じで、`created_at` だけが変わる。
   - 時刻は、文字列ではなく時刻として（`Date.parse` のミリ秒）比べる（表記が違いうるため）。
   - 回答に `provenance` があるのに `run_created_at` が null のときは、別の解析結果と見る（安全側）。`refusal` だけの回答は、run に依らないので、別の解析結果とは見ない。ただし「調べていない」（`not_examined`）は、作ったときの解析結果についての答えなので、`run_created_at` だけで比べる。
   - 現在の run が分からない（health の取得に失敗）ときも、別の解析結果と見る（食い違いを見せない側に倒す）。
   - 残る穴: 後処理の `--created` で、同じ時刻を明示して入れ直した場合は見分けられない（ADR 0006 の未確認）。
4. 別の解析結果の回答があるときは、会話の先頭に注意書き「この会話の一部は、いまとは別の解析結果に基づいています。件数や地図は、いまのデータと食い違うことがあります。」を 1 行出す。**その回答のカードの、拡大ビューへ進むボタンは、押せなくし、回答の中の図（地図・グラフ）は出さない**（ボタン: 地図の表示の「地図で見る」、候補の一覧の写真のカード。回答の下の「表示を切り替える」は出さない。図は、いまのデータで描くので、食い違った地図・グラフを見せない。押すと、いまのデータに無い地区・候補を開いてしまう。質問の例のボタン〔`ask`〕は、新しい質問を送るだけなので、そのまま使える）。カードの数字・文は、保存された値のまま読める。**検出画像のカード・候補の一覧・パネルの数は、写真も読み込まない**（検出画像は、写真を押すボタンも出さない。件数の回答は、写真のカードを出さない）〔J5〕（保存された画像の URL は、別の解析結果では、無い候補・別の建物を指しうるため。代わりに「別の解析結果の写真は表示しません」と出す。この 1 点は、ユーザー決定の「ボタンを無効にする」への、起草者の追加）。実装: `ChatPanel` が、回答ごとに `runCheck` で `staleRun` を決め、`ResultCard` へ渡して、ボタンの `disabled` と写真の抑止に使い、図（`renderFigure`）を呼ばない（`frontend/components/chat/conversation.ts`・`types.ts`・`ChatPanel.tsx`・`ResultCard.tsx`・`cards.tsx`・`PhotoCards.tsx`・`PanelCountCard.tsx`）。

**理由:** 回答の `results` は、その時点の run（`kind` が `synthetic` か `real` かも含む）の値で、候補 ID（`c-x-y-n`）・地区の `filter` も run ごとに違う。解析結果は、読み込み直すと入れ替わる（`python -m pipeline.load`。表示するのは最新の run）。合成データで話した会話を、実データになってから開くと、カードの件数と地図が食い違う。TownScan は、「古い run の画面を作らない」とする（DocuNavi は、保存した検索範囲がいま見えないとき〔`scope_unavailable`〕、範囲を主張せず、続きは保存された範囲で探す）。

#### 7.1.6 削除（2 段階）

DocuNavi の `ThreadSidebar` と同じ。

1. 項目の右のゴミ箱（`aria-label`「「{題名}」を削除」・`title`「削除」）を押すと、その場でボタンが「削除する」「やめる」に替わる（同時に確認が出るのは 1 件だけ）。誤って押しても、まだ消えない。
2. 「削除する」→ `DELETE`。成功したら一覧を取り直す。**開いていた会話を消したときは、画面も最初の状態に戻す**（会話 ID を忘れる）。404 は成功として扱う。
3. 失敗したら、一覧の上に「会話を削除できませんでした。しばらく待ってから再試行してください。」（`role="alert"`。DocuNavi と同じ文言）。
4. 開いている会話は、生成中は削除できない（ボタンを無効にする）。
5. 取り消しの案内・ゴミ箱の一覧は作らない（削除は物理削除。§2.3.7）。

#### 7.1.7 再読み込み・ログアウト・ログインの期限切れ

- **ログアウト:** 既存のサーバーアクションで `/` へ戻る（画面が作り直される）。保存した会話は消えない（ログインし直せば見える）。`sessionStorage` の会話 ID は、未ログインで立ち上がったときに消す（次に同じタブで別の人がログインしても、前の人の ID を開こうとしない。開こうとしても、サーバーは 404 を返す）。
- **ログインの期限切れ**（セッションは 14 日で、延長しない。`frontend/lib/auth.ts`）: 履歴の API が、取り直しても 401 のとき、画面は「ログインしていない」扱いにする。一覧は §7.1.2 の「期限切れ」の表示。チャットは**止めない**: 送るときの `conversation_id` を外して（保存せずに）送り直し、回答の下に注記を出す。「ログインしなくても全機能が使える」を、ログインの失敗で崩さない。
  - **保存を飛ばしたあとの整合の規則:** 上の送り直しで保存を 1 度でも飛ばした会話では、**それ以降の送信にも `conversation_id` を付けない**（画面の会話の状態として、その会話の間だけ持つ。「新しい会話」・開き直しで戻る。理由は §2.3.4）。保存済みの部分は、そのまま残る（開き直すと、飛ばす前までが見える）。
  - **注記**（飛ばした回答に 1 回だけ。以降の回答には繰り返さない）:「ログインを確認できなかったため、この回答から保存されません。続きを保存するには、新しい会話を始めてください。」
  - **LLM の呼び出し回数:** 401 は、LLM を呼ぶ前に返る（トークンが不正・期限切れ、または `auth_user` に行が無い。§4.4・§2.3.3）。初回の 401 →（§2.3.6）トークンを取り直して再送 → 2 回目の 401 → 保存なしの送り直し、で、LLM を呼ぶのは**最後の 1 回だけ**。例外は、存在の確認の直後に利用者の行が消える競合だけで、保存の段の 401 になり、LLM を 1 回余分に呼ぶ（まれ。許容する）。
- **ログインの確認だけが 503**（JWKS に届かない・設定が無い）のときも、同じく保存せずに送り直し、同じ注記と同じ規則（以降も `conversation_id` を付けない）。
- **DB が使えない 503**（`db_unavailable`）は、送り直さない（チャット自体が DB を使うため）。既存の「送信できませんでした」＋「もう一度送る」。この失敗は、保存を飛ばしたことにならない（その往復は、回答も保存も無く、画面も失敗の印をつける。「もう一度送る」で再送すれば、同じ `conversation_id` で保存される）。
- **`conversation_full`（422）**: 再送しても直らないので、「もう一度送る」を出さず、メッセージ（「この会話は長くなりすぎました。新しい会話を始めてください」）と「新しい会話」を示す。
- **別のタブで消した会話に続きを送る:** 保存先が無いので、続きだけの新しい会話として保存される（DocuNavi も同じ。返答の生成中に同じ会話を削除したときの挙動は、DocuNavi も未確認と書く）。

#### 7.1.8 そのほか

- 狭い幅・細い帯・テーマ（ライト・ダーク）・キーボード操作（項目とゴミ箱が Tab の順に入る。確認の 2 つのボタンへフォーカスが移る）は、DocuNavi の `ThreadSidebar` に合わせて作った。
- 実画面での確認: 済んだのは、Chrome での保存・一覧・開き直し・再読み込み・2 段階の削除（§8 の「E9 の内訳」）。**未確認**は、狭い幅・細い帯・テーマ・キーボード操作・読み上げ。
- 画面の部品の置き場: `frontend/lib/conversations-api.ts`（3 本の呼び出し）、`frontend/lib/auth-token.ts`（§2.3.6）、`frontend/lib/use-conversations.ts`、`frontend/components/ConversationList.tsx`（サイドパネルの中）、`frontend/components/HistoryProvider.tsx`。
- 画面に、件数の上限（50 件）を知らせる表示は、初版では作らない（古い会話が自動で消えることは、404 の文でだけ伝わる。ADR 0006 の未確認）。

## 8. 出口条件（実行して確かめる）

| # | 検査 | 担当 |
|---|---|---|
| E1 | `scripts/verify.sh repo` が合格 | 統合 |
| E2 | `pipeline` の単体テストが合格（タイル計算・ベクトル化・正解の建物データの読み込み・評価指標・分類・固定の値の経路・地区名を、合成データで） | pipeline |
| E3 | `scripts/test-go.sh`（数字の検査 `GuardNumbers`・範囲外の拒否・画像の切り出し・DB を使うもの）と、`scripts/verify.sh loader`（ローダーの冪等性）が合格 | api・loader |
| E4 | `frontend` の型検査・lint・テスト・`next build` が合格 | frontend |
| E5 | `scripts/dev-up.sh` で 3 つが起動し、`/api/health`・web の `/`・web 経由の `/api/candidates` が応答。3 つの使用メモリを実測して記録 | 統合 |
| E6 | 実データを読み込み、DB の件数 = `candidates.geojson` の件数 = UI の件数 | メイン |
| E7 | Chrome で、質問 → 結果カード → 拡大ビュー（地図・グラフ）→ 詳細（2014/2024 の写真）→ 精度の画面、の一連を、**広い幅と狭い幅の両方**（どちらも 4 つのタブ）で操作して確認（スクリーンショット）。ライト・ダークも見る。VoiceOver での確認（タブの読み上げ・新着の知らせ・フォーカス）は、確かめられなければ「未確認」と書く | メイン |
| E8 | `frontend` のテストが、回答の中の図と拡大ビュー（§7）を確かめる（内訳は下の「E8 の内訳」） | frontend |
| E9 | 会話の履歴（§2.3・§4.3・§4.4・§7.1）の、契約の検査・Go のテスト・`frontend` のテストが、すべて合格する（内訳は下の「E9 の内訳」） | api（Go）・contract・frontend |

**E8 の内訳**（`frontend` のテストが確かめること。§7）:

- ①最初の画面は、タブの帯（4 つ）が出て回答のタブが選ばれ、結果つきの回答が届いても、拡大ビューは開かず、画面は替わらない（図は回答の中に出る）。最初の画面で地図・グラフ・画像のタブを押すと、回答を持たない拡大ビューがその画面で開く
- ②**図の出る条件**: 順位が 1 位の結果が比較ならグラフ、地図の表示なら地図で、1 つの回答に多くても 1 つ。件数・一覧・検出画像・精度・お断り・壊れた結果は図を出さない。回答の中の図は分類で分けない（凡例なし。地図は 1 色の印・形、グラフは 1 色の棒）。件数のカードは、写真のカード（4 件と残りを開くボタン。分類の見出し・札は無い。数が件数と合わなければ出さない。候補 ID は画面に出さない）と出典の 1 行を持つ。回答に「根拠を見る」と「対象・条件」の行は無い
- ③図の「拡大」・写真・地図の表示の「地図で見る」・「表示を切り替える」で、その回答の画面（地図・グラフ・写真の比較）が、**全幅の 4 つのタブ**（`aria-modal`・`inert` なし）で開き、右上の ✕ か Esc で閉じて、開いたボタン（図の「拡大」・写真を含む）へフォーカスが戻る（詳細の中の Esc も同じ。詳細だけを閉じる操作は無い）
- ④回答ごとにタブ・絞り込み・選んだ候補を保ち、**図で変えた絞り込み・選択が拡大ビューに引き継がれ（逆も）**、鍵（回答）を渡す操作が別の回答の状態を壊さない
- ⑤「新しい会話」で拡大ビューを閉じ、図も回答ごとの状態も捨てる
- ⑥回答の下の表示は順位で 1 つで、2 位以下は「表示を切り替える」（2 つまで・最新の回答だけ・押しても API を呼ばない）。比較のカードは合計の 1 行で、地区の表は出さない
- ⑦**地図は、画面に近づくまでマウントしない**（`IntersectionObserver` が無い環境では、すぐマウントする）。一度マウントしたら保つ。図は名前つきの region（`aria-live="off"`）で、記録（`role="log"`）の中にあり、Tab で図の外へ抜けられる
- ⑧地図・グラフ・写真の比較・回答の条件の既存のテストが、拡大ビューの中で同じ振る舞いで通る
- ⑨**結果のタブ（[ADR 0008](decisions/0008-full-width-tabs.md)。ADR 0007 の受け入れ条件 1〜6 のうち、テストで確かめられるもの）**: `tablist`・`tab`・`tabpanel` の属性（`aria-label`・`aria-controls`・`aria-selected`・`aria-labelledby`）・矢印キーで端から反対側へ回る・非アクティブな画面が `hidden`・チャットを隠しても外れず入力中の文が残る・別のタブにいる間に回答が届いたとき回答のタブに文字の印が出て、**先に空で置いたライブ領域**へ 1 文が入る（フォーカスは動かない）。Esc で回答のタブへ戻り（タブの帯は残る）、開いたボタンへフォーカスが戻る・新しい回答が届いても画面は切り替わらない・拡大ビューの中の Esc（地図の選択の解除は閉じない）。幅の判定は無いので、窓の幅を変えても形も状態も変わらない（幅を替える検査は無い）。**VoiceOver での確認は、テストではなく実機の確認で、「未確認」から始める**

**E9 の内訳**（会話の履歴。§2.3・§4.3・§4.4・§7.1）: 次の 3 つが、すべて合格する。**API（Go）・画面ともに実装済みで、①②③は合格した**（2026-11-25: 契約 660 件・Go のテスト 445 件・frontend の Vitest 1261 件）。実機の通し確認は、Chrome で一部（保存・一覧・開き直し・再読み込み・2 段階の削除）。

- ①`scripts/test-contract.sh go` が、構成 `history` の H-系と、既存の構成へ足す H-A5〜A7（行の数は下の「検査の数」）に加えて、既存の検査（H-A3 = `contract/test_auth_independence.py`。変更しない）まで、全件合格する。
- ②`api/` の `go vet` と `go test -race -count=1` が、下の「契約にしない」項目（並行・巻き戻し・LLM を呼ぶ前の拒否・ログ・保守コマンドなど）を含めて合格する。
- ③`frontend` の型検査・lint・Vitest が、下の「画面（Vitest）」の項目を含めて合格する。

契約の検査 `contract/` の H-系は、**書き終えていて、Go の API が合格している**。DocuNavi の対応する検査は、`tests/test_threads.py` の関数名で示す。

**前提:** 契約の検査は、HTTP だけで叩く（アプリのコードを import しない）。履歴は、構成 **`history`**（環境は `main` と同じ。合成データ・偽の JWKS）で流す。認証の設定が無い・JWKS に届かない・DB が止まる、の検査（H-A5〜A7）は、既存の構成（`noauth`・`badauth`・`jwksdown`・`dbdown`）に足す。

**検査の数（構成ごとの内訳）:** 下の表は 30 行。`history` に新しく入るのが **26 行**（H-A1・A2・A4、L1〜L8、M1〜M5、D1〜D3、C1〜C7）、既存の構成に足すのが **3 行**（H-A5 は `noauth`・`badauth`、H-A6 は `jwksdown`、H-A7 は `dbdown`。H-A5 は 2 つの構成で流れる）、既存の検査（`main` の `test_auth_independence.py`。変更しない）が 1 行（H-A3）。

**データの準備の追加（利用者の行）**〔J7〕: 偽の JWT の `sub` に対応する `auth_user` の行が要る（外部キー・LLM の前の存在の確認）。検査は互いの状態に依存してはならない（H-L1 の「一覧が空」や、H-L4・H-L5 の件数は、同じ利用者を別の検査が使うと順序で壊れる）ので、**検査ごとに別の利用者を使う**:

- `scripts/test-contract.sh` の、データを読み込む段のあと（`auth_user` の表ができたあと）に、使い捨ての DB へ、**検査用の利用者を十分な人数**（既定 200 人。`CONTRACT_HISTORY_USERS`）入れる（`docker exec` で `psql`。`INSERT INTO auth_user (id, name, email, "emailVerified") SELECT … FROM generate_series(1, 200) …`）。`id` は `ct_user_000001` の形（`sub` の規則 `[A-Za-z0-9_-]{8,64}` に合う）。契約の検査自身は DB に触れない。
- 検査は、`fresh_user()`（`contract/support/fakes.py`。fixture は `contract/conftest.py`。同じ実行の中で重ならない `sub` を返す。プールを使い切ったら、はっきり失敗する）で利用者を取る。`make_token(sub=…)` で別の利用者の JWT を作れる（`fakes.py` の `make_token(**overrides)` が `claims` の項目を上書きする）。**行の無い利用者**（H-A4）は、プールの外の固定の `sub`（例 `ct_nouser_000001`）。
- 後始末はしない（DB は、実行ごとの使い捨て）。**`history` 構成は、使い捨ての DB 専用**（同じ DB に 2 回流すと、利用者が新しくならず、H-L1 などが落ちる）。この制約と、手で用意するときの SQL は、`contract/README.md` の「データの準備」にある。

| # | 検査 | 構成 | 確かめること | DocuNavi の対応 |
|---|---|---|---|---|
| H-A1 | 未ログインは 3 経路とも 401 | history | 一覧・発言の取得・削除を、`Authorization` 無し・`Basic`・`Bearer` だけ・でたらめ・期限切れ・`aud` 違いで叩く → 401・`{error:{code:"unauthorized",message:"ログインしてください"}}`・`WWW-Authenticate: Bearer`・`Cache-Control: no-store`。どれも同じ応答。形が違う ID（422 になる ID）でも、ログインが先なので 401 | `test_list_needs_a_token_when_auth_is_required`・`test_messages_need_a_token…`・`test_delete_needs_a_token…` |
| H-A2 | `conversation_id` つきの chat は、未ログインなら 401 で、保存も回答もしない。本文の不正は、ログインより先に 422 | history | `Authorization` 無し・不正・期限切れで `POST /api/chat`＋`conversation_id` → 401。そのあと有効な JWT の利用者で一覧が空のまま（保存されていない）。応答に回答（`message`）が無い。**さらに、未ログインでも、本文が不正（空の発言・最後が assistant・形が違う `conversation_id`）なら 422（本文が先）** | — |
| H-A3 | `conversation_id` なしの chat は、ログインの有無に影響されない | main（既存） | 既存の `test_auth_independence.py` が、そのまま合格する（`Authorization` の有無・不正で応答が同じ）。変更しない | — |
| H-A4 | `auth_user` に行が無い `sub` | history | 行の無い利用者の有効な JWT で、chat＋`conversation_id` → 401（保存は増えない）。一覧は 200・空、発言の取得・削除は 404（行は確かめない）。**LLM を呼ぶ前に確かめること**は、契約からは見えない（模擬モデルは決定的で、呼び出しが数えられない）ので、Go のテストで持つ（偽の LLM の呼び出しが 0 回） | — |
| H-A5 | ログインの設定が無い構成は 503 | noauth・badauth | 3 経路と chat＋`conversation_id` が、JWT の有無・形を見る前に 503 `unavailable`。**3 経路の 503 は `Cache-Control: no-store`**。`conversation_id` なしの chat は 200（従来どおり） | `/api/me` の `test_me_unconfigured.py` に準じる |
| H-A6 | JWKS に届かない構成 | jwksdown | `Authorization` 無し → 401。形は正しいトークン → 503 `unavailable`（鍵を取れないため。3 経路は `no-store`）。`conversation_id` なしの chat は 200 | 同上 |
| H-A7 | DB が止まったとき | dbdown | 有効な JWT で 3 経路と chat＋`conversation_id` → 503 `db_unavailable`（3 経路は `no-store`）。chat は回答が無い。応答に接続先・例外の文字列を含まない | `test_store_failure_is_a_fixed_503` |
| H-L1 | 一覧が空 | history | 新しい利用者の一覧 → 200・`{"conversations":[]}` | `test_list_is_empty_for_a_user_without_threads` |
| H-L2 | 保存と一覧の形 | history | `conversation_id` つきの chat 1 回 → 一覧が 1 件。キーの集合は `{id,title,created_at,updated_at}` だけ。`id` は送った値。時刻は ISO 8601 で読め、`created_at` ≤ `updated_at` | `test_list_returns_only_the_users_own_threads_newest_first` |
| H-L3 | 題名の規則 | history | 短い質問はそのまま。ちょうど 40 文字はそのまま。41 文字は先頭 39 文字＋「…」（コードポイントで数える。日本語で確かめる）。連続する空白・タブ・改行・全角空白（U+3000）・NBSP（U+00A0）は、半角空白 1 つにまとめ、前後は除く。2 回目以降の質問で題名は変わらない。**新しい会話で `messages` に過去の往復があるとき（別のタブで消した会話に続きを送った場合）、題名は最後のユーザー発言で、保存されるのもその往復だけ（発言の取得が 2 件）** | `test_title_is_the_first_user_message_even_after_more_turns`・`test_make_title_collapses_whitespace_and_truncates` |
| H-L4 | 並び | history | 3 件作る → 新しい順。古い会話に続けると先頭に上がる（「同時刻は `id` の昇順」は、HTTP からは固定できないので、Go のテスト側） | `test_list_returns_only_the_users_own_threads_newest_first` |
| H-L5 | 件数の上限と、保存時の整理 | history | 1 人で 51 件作る → 一覧は 50 件で、**最も古い 1 件は消えている**（その会話の発言の取得は 404）。残る 50 件の発言は取れる。古い方の会話に続けて保存すると、その会話は先頭に上がり、代わりに最も古い別の会話が消える（DocuNavi は上限を差し替えて確かめる。契約は HTTP だけなので、実際に 51 件作る） | `test_list_is_capped_to_the_newest_threads` |
| H-L6 | 本人だけが見える | history | A の会話は B の一覧に出ない。B の一覧の応答の全文に、A の質問の文字列が無い | `test_list_returns_only_the_users_own_threads_newest_first` |
| H-L7 | 保存されないもの | history | `conversation_id` なし、または **`conversation_id: null`**（「無し」と読む）の chat（有効な JWT つきでも）は、一覧を増やさない | — |
| H-L8 | 保存は回答を変えない | history | 同じ質問を、`conversation_id` あり・なしで送って、`message` が同じ（模擬モデルは決定的） | — |
| H-M1 | 発言の往復と、見るだけでは更新しない | history | 2 往復 → `messages` が user・assistant・user・assistant の順。ユーザーの発言は `{role,content}` だけ。回答は、その回答を返した chat の `message` と **JSON として等しい**（`content`・`results`・`tool_calls`。キーの順は問わない）。保存したものにも、返答の数字の検査（`contract/support/chat.py`）を流す。**2 つの会話を作り、古い方の発言を取っても、一覧の並びと `updated_at` は変わらない** | `test_messages_returns_the_conversation_in_order` |
| H-M2 | 形が違う ID | history | `a:b`・空白・129 文字・`""` など → 422 `validation_error`（`details[].loc` は配列 `["path","conversation_id"]`／chat の本文は `["body","conversation_id"]`）。入力値は応答に出ない | `test_messages_reject_ids_that_could_carry_a_prefix`・`test_delete_rejects_ids_that_could_carry_a_prefix` |
| H-M3 | 無い ID・他人の ID は同じ 404 | history | 存在しない ID → 404 `not_found`。他人（A の会話を B が）→ 同じ 404 で、本文も文字単位で同じ。B の操作のあと、A の会話は変わらない | `test_messages_of_an_unknown_thread_is_404`・`test_messages_of_another_users_thread_is_404` |
| H-M4 | ヘッダー | history | 3 経路の 200・**204**・401・404・422 の応答がどれも `Cache-Control: no-store`（503 は H-A5・A6・A7）。`POST /api/chat` には付かない（既存のまま） | — |
| H-M5 | 回答を作った run | history | 回答の発言の `run_created_at` が、`GET /api/health` の `run.created_at` と同じ時刻（時刻として比べる。表記は問わない）。ユーザーの発言には、このキーが無い | — |
| H-D1 | 本人の削除 | history | 204・本文なし。一覧から消える。発言の取得は 404。二度目は 404。ほかの会話は残る | `test_user_can_delete_their_own_thread` |
| H-D2 | 他人は消せない | history | B の DELETE → 404（本文は存在しない ID と同じ）。A の会話は残り、A の発言の取得は変わらない | `test_user_cannot_delete_another_users_thread` |
| H-D3 | 本当に消える | history | 消した ID に同じ ID で chat → 新しい会話で、発言の取得が 2 件（古い発言が戻らない） | `test_user_can_delete_their_own_thread`（履歴そのものが消えている） |
| H-C1 | 追記 | history | 同じ ID に 2 往復 → 同じ会話に追記（一覧は 1 件）。順は `seq` どおり | `test_title_is_the_first_user_message_even_after_more_turns` |
| H-C2 | 同じ ID を別の人が使う | history | A と B が同じ `conversation_id` で chat → 別々の会話。互いの発言が見えない。B の送信で A の会話は変わらない | （`conversation_key` の効果） |
| H-C3 | 失敗した往復は保存しない | history | 最後が assistant の `messages`（422）・空の発言（422）・**空白だけの発言**（U+001F だけ・`　\n\t`。Python の `strip()` と同じ集合で空と判定する）に `conversation_id` → 保存されない（一覧・発言の数が変わらない） | — |
| H-C4 | 質問の上限 | history | 2000 文字は保存でき、発言の取得で同じ文字列。2001 文字は 422（既存）で保存されない | — |
| H-C5 | 1 会話の発言数の上限（500 件） | history | 250 往復で 500 件に達した会話に続けると 422 `conversation_full`。回答は無く、保存は増えない。別の会話は影響を受けない（模擬モデルで 250 往復。実行は数秒の見込みで、実測はしていない） | — |
| H-C6 | 結果の往復 | history | 件数・表・比較・地図・検出画像・精度・断りの結果を含む回答を保存し、発言の取得で値が一致（数値・配列の順・入れ子） | （出典が付く回答の検査: `test_thread_messages_endpoint_returns_sources_only_where_present`） |
| H-C7 | NUL を含む発言 | history | `conversation_id` つきで、`messages` のどれかの `content` に NUL → 422 `validation_error`（`details[].loc` は `["body","messages","<番号>","content"]`）。保存されない。同じ本文を `conversation_id` なしで送ると 200（従来どおり） | — |

**既存の検査へ足すもの（`main`。契約の追加。実装済み）:** `contract/test_chat_behavior.py` の「空の発言」の例（`"   "`・`"　\n\t"`）に、U+001C〜U+001F だけの発言を足した（Python の `strip()` はこれらを空白と見て 422 にする。Go の `unicode.IsSpace` だけでは通ってしまう。§4.4 の空白の集合）。

**契約にしない（Go のテスト `go test -race`・保守コマンドのテストに持つ）:**

- 同じ会話への同時の書き込みで `seq` が重複・欠落しない（行のロックと、同じ人の鍵）。`updated_at` が逆戻りしない。**同時の `DELETE` が入っても、保存が 401 に取り違えられない**（`ON CONFLICT DO UPDATE`。`conversations_user_fk` 以外の 23503 は 500）。同じ人の同時の保存で、1 人 50 件の整理がデッドロックしない。
- 一覧の「同時刻は `id` の昇順」（HTTP からは、同時刻を作れない）。
- 題名の作り方の単体（空白の扱い: Go の正規表現 `\s` は ASCII だけなので使わず、`unicode.IsSpace` に U+001C〜U+001F を足した関数で畳む。U+001F の畳み込み・題名が空になったときの「（題名なし）」。コードポイントで数える）。
- 保存のトランザクションの巻き戻し（上限の超過・外部キー違反）。**LLM を呼ぶ前に** `auth_user` の存在・NUL・発言数を断ること（偽の LLM の呼び出しが 0 回）。保存の失敗の分類（接続系は 503・それ以外は 500・`conversations_user_fk` の 23503 だけ 401）。
- ログに、質問の本文・題名・`results`・生の利用者 ID・会話 ID が出ない（ログを捕まえて確かめる。**`AccessLog` がテンプレートで記録する**こと、どのルートにも合わない要求は `?` になること）。
- 保守コマンド: 既定は削除しない・`--apply` で消す・境界（ちょうど N 日）・`--older-than-days 0` を断る・件数だけ表示。

**画面（Vitest。`frontend` のテスト）**: 一覧の状態（§7.1.2 の表の 7 行）・2 段階の削除・生成中の無効化・開き直し（取得中・失敗・404 の文）・**開き直した会話で、拡大ビューが開かない・画面が替わらない（読み上げ・スクロール・フォーカスの移動が無い）こと**・解析結果が違う回答の扱い（**`run_id` が同じで `run_created_at` が違う場合**・health が取れない場合・`refusal` だけの回答）・トークンの取り直し（60 秒前・401 で 1 回）・期限切れのときの保存なしの送り直し（**以降の送信に `conversation_id` を付けない**・注記は 1 回）・`conversation_full` で「もう一度送る」を出さない・**未ログインでは履歴の API も `/api/auth/token` も呼ばない**・`sessionStorage` の扱い（未ログインで消す・新しい会話で消す・最初の回答が届いてから書く）。DocuNavi の `Threads.test.tsx` の観点に合わせる。

確認できていないことは「確認済み」と書かない。アプリの写真（12 地区。IGN の配信タイル）での精度は測っていない（§6）。分類の閾値は、未検証の初期値である（§5）。
