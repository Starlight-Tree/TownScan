#!/usr/bin/env bash
# 手元で画面と API を動かす。開発コンテナの中で実行する: scripts/dev.sh → http://localhost:3500（API は 8500。止めるときは Ctrl+C）
# ホストから起動するときは scripts/dev-start.sh（Infisical の秘密を渡して、これを背景で流す）。決定: docs/decisions/0023-dev-in-container.md
#
# やること: 秘密を受け取る → API をビルドして 8500 で起動（表の作成は API が起動のときに行う）→ DB に解析結果が 1 件も無いときだけ読み込む
#          → 画面の依存（変わったときだけ npm ci）→ next build → standalone を 3500 で起動。Go か画面を変えたときは、起動し直す。
# scripts/dev.sh watch は、直した所だけを入れ替える。Go を保存すると、Air がビルドして API を入れ替え、画面を保存すると、next dev が反映する。
#   DB の表（api/internal/store/sql/）を変えたときは、起動し直す。見た目の最後の確認は、本番と同じビルドになる引数なしで行う。
# 秘密: 環境変数で受け取る（scripts/dev-start.sh）。1 つも無ければ、このプロジェクト専用のマシン ID（~/.infisical/identity）で Infisical から読む。
#   LLM の鍵は API のプロセスにだけ、Google のクライアントと BETTER_AUTH_SECRET は画面のプロセスにだけ渡す。値は表示しない。
#   コンテナの中で infisical login はしない（ほかのプロジェクトの秘密まで読めてしまうため）。
# 接続先などの値は、開発コンテナの環境変数から読む（.devcontainer/docker-compose.yml）。
set -euo pipefail
cd "$(dirname "$0")/.."
mode="${1:-}"
case "$mode" in
  "" | watch) ;;
  *)
    echo "使い方: scripts/dev.sh [watch]" >&2
    exit 2
    ;;
esac

API_PORT=8500
WEB_PORT=3500
# 空の DB に入れる解析結果。画面が今出している物（最新）を選ぶ
RUN_DIR=data/townscan/fr6/out
VENV="${TOWNSCAN_VENV:-$HOME/.venvs/townscan}"

die() { echo "エラー: $*" >&2; exit 1; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

[ -n "${DATABASE_URL:-}" ] || die "DATABASE_URL がありません。開発コンテナの中で実行してください（ホストからは scripts/dev-start.sh）"
for port in "$API_PORT" "$WEB_PORT"; do
  if port_open "$port"; then die "ポート $port は使われています。scripts/dev.sh がもう動いていないか確かめてください"; fi
done

# --- 秘密。ほかの手順（go build・npm ci・next build・読み込み）に引き継がせないよう、環境変数から外して、シェルの変数だけに持つ ---
api_secrets=(GEMINI_API_KEY ANTHROPIC_API_KEY)
web_secrets=(GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET BETTER_AUTH_SECRET)
secrets=("${api_secrets[@]}" "${web_secrets[@]}")
given=""
for name in "${secrets[@]}"; do given+="${!name:-}"; done

if [ -z "$given" ]; then
  identity="$HOME/.infisical/identity"
  project="${TOWNSCAN_INFISICAL_PROJECT_ID:-}"
  [ -r "$identity" ] || die "秘密がありません。ホストで scripts/dev-start.sh を流すか、このプロジェクト専用のマシン ID（Viewer）を $identity に置いてください（ADR 0023）"
  [ -n "$project" ] || die "TOWNSCAN_INFISICAL_PROJECT_ID がありません（Infisical のプロジェクト ID）"
  # 標準エラーは捨てる（identity が壊れていたときの断片が出ないように）。資格情報はサブシェルの中だけで読む
  token="$({ set -a; . "$identity"; set +a; infisical login --method=universal-auth --plain --silent </dev/null; } 2>/dev/null)" || token=""
  case "$token" in "" | *[!A-Za-z0-9._-]*) die "マシン ID（$identity）で Infisical に入れませんでした（期限と権限を確かめてください）" ;; esac
  # 使う名前だけを受け取る（プロジェクトにほかの値があっても、ここへは入れない）
  while IFS= read -r -d '' pair; do
    printf -v "${pair%%=*}" '%s' "${pair#*=}"
  done < <(INFISICAL_TOKEN="$token" infisical run --silent --projectId "$project" --env "${TOWNSCAN_INFISICAL_ENV:-dev}" -- \
    bash -c 'for name in "$@"; do printf "%s=%s\0" "$name" "${!name:-}"; done' _ "${secrets[@]}" 2>/dev/null)
  unset token
  given=""
  for name in "${secrets[@]}"; do given+="${!name:-}"; done
  [ -n "$given" ] || die "Infisical から秘密を読めませんでした（プロジェクト ID・環境・マシン ID の権限を確かめてください）"
fi
unset given
export -n "${secrets[@]}"

presence() { # presence <名前…>: 値は出さず、あり／なしだけを出す
  local name
  for name in "$@"; do if [ -n "${!name:-}" ]; then printf ' %s=あり' "$name"; else printf ' %s=なし' "$name"; fi; done
  echo
}
echo "== API に渡す秘密:$(presence "${api_secrets[@]}")"
echo "== 画面に渡す秘密:$(presence "${web_secrets[@]}")"

work="$(mktemp -d)"
groups=() # API と画面。子のプロセスも残さないよう、プロセスグループごと止める
cleanup() {
  for pid in "${groups[@]:-}"; do
    [ -n "$pid" ] && kill -- "-$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# watch が使う Air。版を固定する。入っていれば取得しない（取得は、開発コンテナを作り直したあとの 1 回だけ。2 回目からは、回線が無くても起動できる）
air="$(go env GOPATH)/bin/air"
if [ "$mode" = watch ] && ! grep -qF 'github.com/air-verse/air	v1.67.5' <<< "$(go version -m "$air" 2> /dev/null)"; then
  GOBIN="${air%/*}" go install github.com/air-verse/air@v1.67.5
fi

wait_http() { # wait_http <URL> <PID>: 応答するまで待つ（60 秒まで）。プロセスが終わったら、すぐ失敗する
  local deadline=$((SECONDS + 60))
  until curl -fsS -o /dev/null --max-time 3 "$1" 2>/dev/null; do
    kill -0 "$2" 2>/dev/null || return 1
    [ "$SECONDS" -lt "$deadline" ] || return 1
    sleep 1
  done
}

# --- API ---
echo "== API をビルドする"
(cd api && CGO_ENABLED=0 go build -buildvcs=false -trimpath -o "$work/api" ./cmd/api)
(
  export TILES_DIR="$PWD/data/townscan/tiles"
  export GEMINI_API_KEY="${GEMINI_API_KEY:-}" ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:-}" ANTHROPIC_MODEL="${TOWNSCAN_ANTHROPIC_MODEL:-}"
  export AUTH_ISSUER="$BETTER_AUTH_URL" AUTH_AUDIENCE="$JWT_AUDIENCE" AUTH_JWKS_URL="http://127.0.0.1:$WEB_PORT/api/auth/jwks"
  export GOMEMLIMIT=800MiB
  if [ "$mode" = watch ]; then
    # Air が api/ の .go を見張り、ビルドして API を入れ替える（設定は scripts/air.toml）。ビルドには、LLM の鍵を渡さない
    cd api
    exec setsid "$air" -c ../scripts/air.toml --tmp_dir "$work/air" \
      --build.cmd "env -u GEMINI_API_KEY -u ANTHROPIC_API_KEY -u GOMEMLIMIT CGO_ENABLED=0 go build -buildvcs=false -trimpath -ldflags=-w -o $work/api ./cmd/api" \
      --build.entrypoint "$work/api" -- -listen ":$API_PORT"
  fi
  exec setsid "$work/api" -listen ":$API_PORT"
) &
groups+=("$!")
wait_http "http://127.0.0.1:$API_PORT/api/health" "$!" || die "API が起動しませんでした（上のログを確認。LLM の鍵が両方とも無いときも、ここで止まります）"
echo "== API: http://localhost:$API_PORT/api/health"

# --- データ。解析結果が 1 件も無いときだけ入れる（入れ直すと、その結果が最新になり、画面の表示が替わるため）---
if [ "$(psql "$DATABASE_URL" -tAc 'SELECT count(*) FROM runs')" = 0 ]; then
  if [ -f "$RUN_DIR/run.json" ]; then
    echo "== DB が空なので、解析結果（$RUN_DIR）を読み込む"
    scripts/setup-dev.sh
    "$VENV/bin/python" -m pipeline.load --run "$RUN_DIR"
  else
    echo "== DB に解析結果がありません（$RUN_DIR も無いので、候補は空のままです）"
  fi
fi

# --- 画面。依存は、package.json とロックが変わったときだけ入れ直す ---
(
  cd frontend
  stamp=node_modules/.deps-sha256
  want="$(cat package.json package-lock.json | sha256sum | cut -d' ' -f1)"
  if [ "$(cat "$stamp" 2>/dev/null || true)" != "$want" ]; then
    npm ci --no-audit --no-fund
    echo "$want" > "$stamp"
  fi
  [ "$mode" = watch ] || npm run build
)
if [ "$mode" = watch ]; then
  (
    cd frontend
    export GOOGLE_CLIENT_ID="${GOOGLE_CLIENT_ID:-}" GOOGLE_CLIENT_SECRET="${GOOGLE_CLIENT_SECRET:-}" BETTER_AUTH_SECRET="${BETTER_AUTH_SECRET:-}"
    export API_URL="http://127.0.0.1:$API_PORT" NEXT_TELEMETRY_DISABLED=1
    exec setsid npx next dev -H 0.0.0.0 -p "$WEB_PORT"
  ) &
else
  # 作業用の場所へ写してから動かす（動いている間に scripts/verify.sh frontend が .next を作り直しても、画面が壊れないように）
  cp -r frontend/.next/standalone "$work/web"
  mkdir -p "$work/web/.next/static" "$work/web/public" # この 2 つは standalone の出力に入らない（CSS・JS・アイコン）
  cp -r frontend/.next/static/. "$work/web/.next/static/"
  cp -r frontend/public/. "$work/web/public/"
  GOOGLE_CLIENT_ID="${GOOGLE_CLIENT_ID:-}" GOOGLE_CLIENT_SECRET="${GOOGLE_CLIENT_SECRET:-}" BETTER_AUTH_SECRET="${BETTER_AUTH_SECRET:-}" \
    API_URL="http://127.0.0.1:$API_PORT" PORT="$WEB_PORT" HOSTNAME=0.0.0.0 NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 \
    setsid node "$work/web/server.js" &
fi
groups+=("$!")
unset "${secrets[@]}"
wait_http "http://127.0.0.1:$WEB_PORT/healthz" "$!" || die "画面が起動しませんでした（上のログを確認）"

echo "http://localhost:$WEB_PORT を開いてください（ログインは localhost で。127.0.0.1 では戻れません）。止めるときは Ctrl+C。"
[ "$mode" != watch ] || echo "Go と画面は、保存すると入れ替わります。DB の表を変えたときは、起動し直してください。"
# どちらかが終わったら、残りも止める
wait -n || true
echo "API か画面が終わったので、全部止めます。" >&2
exit 1
