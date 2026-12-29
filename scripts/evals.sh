#!/usr/bin/env bash
# チャットの評価（evals/）を、Claude で流す（ホストで実行。費用がかかる）。手元の画面は、ふだん Gemini の無料キーで動くので、評価は別の API を一時的に立てて流す（ADR 0022）。
# 使い方: scripts/evals.sh [run_chat_tools.py の引数…]    例: scripts/evals.sh --only count-all help --show-replies
# Claude API の鍵は、環境変数 ANTHROPIC_API_KEY。無ければ、端末の非表示の入力欄で聞く（どこにも保存しない）。
# やること: いまの api/ からイメージを作る → townscan-evals-api を 127.0.0.1:18500 に立てる（手元の DB を使う。読み取りだけ）→ 質問を流す → 消す。
# 開発コンテナの API（8500）・compose の api（8510）・画面には触らない。
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=townscan-evals-api
PORT=18500
die() { echo "エラー: $*" >&2; exit 1; }
command -v docker >/dev/null || die "docker が見つかりません（ホストで実行してください）"

if [ -z "${ANTHROPIC_API_KEY:-}" ]; then
  [ -t 0 ] || die "ANTHROPIC_API_KEY がありません（対話端末なら、入力欄で聞きます）"
  read -rs -p "Claude API の鍵を貼って Enter（表示されません）: " ANTHROPIC_API_KEY
  echo
fi
[ -n "$ANTHROPIC_API_KEY" ] || die "鍵が空です"
export ANTHROPIC_API_KEY  # 値は、下の -e で名前だけを渡す（引数・ログに出さない）

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT INT TERM
cleanup
docker compose build api >/dev/null
docker compose run -d --rm --no-deps --name "$NAME" -p "127.0.0.1:$PORT:8000" -e LLM_PROVIDER=claude -e ANTHROPIC_API_KEY api >/dev/null
unset ANTHROPIC_API_KEY
curl -fsS -o /dev/null --retry 30 --retry-delay 1 --retry-all-errors "http://127.0.0.1:$PORT/api/health" \
  || { docker logs --tail 20 "$NAME" >&2 || true; die "評価用の API が起動しませんでした"; }

status=0
python3 -u evals/run_chat_tools.py --run --real --base "http://127.0.0.1:$PORT" "$@" || status=$?
# 使った量の合計（1 問ごとの行は、API のログにある）
docker logs "$NAME" 2>&1 | awk '/LLM の使用量/ { n++; for (i = 1; i <= NF; i++) { if ($i ~ /^入力=/) { sub("入力=", "", $i); a += $i } if ($i ~ /^出力=/) { sub("出力=", "", $i); b += $i } } }
  END { printf "使った量: %d 回・入力 %d・出力 %d トークン\n", n, a, b }'
docker logs "$NAME" 2>&1 | grep -E "LLM が応答できませんでした|差し替えました|引数を処理できませんでした" >&2 || true
exit "$status"
