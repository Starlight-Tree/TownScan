#!/usr/bin/env bash
# compose.yaml の api（コンテナ townscan-api・8510）の LLM を一時的に模擬にして、コマンドを 1 つ流し、終わったら（失敗・中断でも）必ず既定（実 LLM。鍵で claude か gemini に決まる）へ戻す。
# 本人が見る画面と API（開発コンテナの scripts/dev.sh。3500・8500）には触らない。そちらは実 LLM のまま（ADR 0023）。
# 使うのは Claude Code の内部の検証だけ（利用者は使わない。ユーザー決定 2026-11-25）。戻し忘れを仕組みで防ぐための入口で、
# 模擬へ手で切り替える（LLM_PROVIDER=mock scripts/dev-up.sh など）代わりに、こちらを使う。
# 使い方: scripts/with-mock-llm.sh <コマンド> [引数…]      例: scripts/with-mock-llm.sh curl -s http://127.0.0.1:8510/api/health
# コマンドの確認先は 8510（8500 は実 LLM なので、模擬の確認にならない）。
# やること: いまの api/ からイメージを作る → api だけを作り直す（web・db は触らない）→ /api/health の llm が mock になるのを待つ → コマンド →
#          （終了時）api を既定へ作り直す → llm が実 LLM（mock 以外）に戻ったのを確かめる → 始める前に api が止まっていたなら止め、無かったなら消す。
#          戻せなかったときは、非 0 で終わり、理由を出す。
# 秘密の置き場は dev-up.sh と同じ（TOWNSCAN_INFISICAL_PROJECT_ID があれば infisical run、無ければ .env）。値は表示しない。
set -uo pipefail
cd "$(dirname "$0")/.."

die() { echo "エラー: $*" >&2; exit 1; }
[ $# -gt 0 ] || die "使い方: scripts/with-mock-llm.sh <コマンド> [引数…]"
command -v docker >/dev/null || die "docker が見つかりません（ホストで実行してください）"

HEALTH_URL="http://127.0.0.1:8510/api/health"
INFISICAL_PROJECT="${TOWNSCAN_INFISICAL_PROJECT_ID:-}"
INFISICAL_ENV="${TOWNSCAN_INFISICAL_ENV:-dev}"

# 始める前の状態（true = 動いていた、false = 止まっていた、空 = コンテナが無かった。ふだんは無い）。終わりに、同じ状態へ戻す
WAS_RUNNING="$(docker inspect -f '{{.State.Running}}' townscan-api 2>/dev/null || true)"
put_back() {
  case "$WAS_RUNNING" in
    true) return 0 ;;
    false) docker compose stop api >/dev/null 2>&1 && echo "== api を、始める前と同じ、止めた状態に戻しました" >&2 ;;
    *) docker compose rm -s -f api >/dev/null 2>&1 && echo "== api のコンテナは始める前に無かったので、消しました" >&2 ;;
  esac
}

# api を作り直す（$1 = mock のとき模擬、空のとき既定）。LLM_PROVIDER は、ここで明示的に付ける・外す
recreate_api() {
  if [ -n "$INFISICAL_PROJECT" ]; then
    if [ -n "$1" ]; then
      LLM_PROVIDER="$1" infisical run --projectId "$INFISICAL_PROJECT" --env "$INFISICAL_ENV" -- docker compose up -d --no-deps --force-recreate api >/dev/null
    else
      env -u LLM_PROVIDER infisical run --projectId "$INFISICAL_PROJECT" --env "$INFISICAL_ENV" -- docker compose up -d --no-deps --force-recreate api >/dev/null
    fi
  else
    if [ -n "$1" ]; then
      LLM_PROVIDER="$1" docker compose up -d --no-deps --force-recreate api >/dev/null
    else
      env -u LLM_PROVIDER docker compose up -d --no-deps --force-recreate api >/dev/null
    fi
  fi
}

# /api/health の llm が $1 になるのを待つ（最大 90 秒）。$1 が real なら、mock 以外になるのを待つ。なった値は LLM_NOW に入る
LLM_NOW=""
wait_llm() {
  local want="$1" deadline=$((SECONDS + 90)) body got
  while [ "$SECONDS" -lt "$deadline" ]; do
    body="$(curl -fsS -m 3 "$HEALTH_URL" 2>/dev/null || true)"
    got="$(printf '%s' "$body" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("llm",""))
except Exception: print("")' 2>/dev/null)"
    LLM_NOW="$got"
    [ "$got" = "$want" ] && return 0
    [ "$want" = real ] && [ -n "$got" ] && [ "$got" != mock ] && return 0
    sleep 2
  done
  return 1
}

restore() {
  local status=$?
  trap - EXIT INT TERM
  echo "== 既定の LLM へ戻す" >&2
  if recreate_api "" && wait_llm real; then
    echo "== 戻しました: /api/health の llm = $LLM_NOW" >&2
    put_back || { echo "エラー: api を始める前の状態に戻せませんでした（docker compose stop api で止めてください）" >&2; exit 1; }
    exit "$status"
  fi
  echo "エラー: 実 LLM へ戻せませんでした（鍵が無い・api が起動しない、など）。鍵を確かめてください。いまの api（8510）は模擬のままか、止まっている可能性があります。docker compose stop api で止めれば、模擬は残りません（本人が見る 8500 の API には影響しません）" >&2
  put_back || true
  exit 1
}
echo "== api のイメージを、いまの api/ から作る" >&2
docker compose build api >/dev/null || die "api のイメージを作れませんでした（api には触っていません）"

trap restore EXIT INT TERM

echo "== api を模擬の LLM で作り直す（このコマンドの間だけ。終わったら自動で既定へ戻す）" >&2
recreate_api mock || die "api を模擬で作り直せませんでした"
wait_llm mock || die "api の llm が mock になりませんでした"

"$@"
