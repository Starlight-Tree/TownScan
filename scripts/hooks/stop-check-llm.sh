#!/usr/bin/env bash
# Claude Code の Stop フック: 返答を終えるとき、api の LLM が模擬のままなら、1 回だけ止めて戻させる。
# 見るのは 2 つ: 8500（本人が見る画面の API。開発コンテナの scripts/dev.sh）と、8510（compose.yaml の api。scripts/with-mock-llm.sh が模擬にする側）。
# 止めるのは「どちらかの api が答え、llm が mock のとき」だけ。次は何もせず通す（止めない）:
#   ・stop_hook_active が true（すでに 1 回止めた。無限ループを防ぐ）  ・api が止まっている／届かない／遅い（確認の通信は、それぞれ最大 2 秒）
#   ・応答が読めない  ・llm が実 LLM（claude・gemini）
# 背景: 模擬は Claude Code の内部の検証だけ（利用者は使わない。ユーザー決定 2026-11-25）。ガードであり、完全な防御ではない
#       （Claude Code を通さない操作・別の端末からの切り替え・Stop が動かない環境では検知できない）。
# テスト用に、確認先は LLM_HEALTH_URL で替えられる（空白で区切って複数）。
input="$(cat)"
if printf '%s' "$input" | grep -Eq '"stop_hook_active"[[:space:]]*:[[:space:]]*true'; then exit 0; fi
for url in ${LLM_HEALTH_URL:-http://127.0.0.1:8500/api/health http://127.0.0.1:8510/api/health}; do
  body="$(curl -fsS --max-time 2 "$url" 2>/dev/null)" || continue
  llm="$(printf '%s' "$body" | grep -Eo '"llm"[[:space:]]*:[[:space:]]*"[a-z]*"' | head -1 | sed -E 's/.*"([a-z]*)"$/\1/')"
  [ "$llm" = "mock" ] || continue
  printf '%s\n' '{"decision":"block","reason":"api の LLM が模擬（mock）のままです（'"$url"'。既定は実 LLM）。8500 なら、開発コンテナの scripts/dev.sh を止めて、ホストの scripts/dev-start.sh で起動し直してください。8510 なら、docker compose stop api で止めてください。/api/health の llm が mock でなくなったか、止まったことを確かめてから終えてください。模擬の検証は scripts/with-mock-llm.sh <コマンド> を使うと、自動で戻ります。"}'
  exit 0
done
exit 0
