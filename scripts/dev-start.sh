#!/usr/bin/env bash
# ホストから、開発コンテナの中の scripts/dev.sh を背景で起動する。決定: docs/decisions/0023-dev-in-container.md
# 使い方: TOWNSCAN_INFISICAL_PROJECT_ID=<プロジェクト ID> scripts/dev-start.sh   （環境は TOWNSCAN_INFISICAL_ENV。既定 dev）
#   watch を付けると（scripts/dev-start.sh watch）、Go と画面が、保存で入れ替わる（scripts/dev.sh watch）
#   前提: 開発コンテナ（townscan-devcontainer）が起動済み（devcontainer up --workspace-folder .）、ホストで infisical login 済み
# やること: ホストの Infisical のログインで秘密を読み（infisical run）、docker exec の環境変数として dev.sh にだけ渡す。
#   -e には名前だけを書くので、値はコマンドの引数・履歴・ログに出ない。コンテナの定義（docker inspect）にも残らない。
# プロジェクト ID は秘密ではないが、公開の repo なので、ここには書かない。
set -euo pipefail

CONTAINER=townscan-devcontainer
LOG=/tmp/townscan-dev.log # コンテナの中
SECRETS=(GEMINI_API_KEY ANTHROPIC_API_KEY GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET BETTER_AUTH_SECRET)

die() { echo "エラー: $*" >&2; exit 1; }
mode="${1:-}"
case "$mode" in "" | watch) ;; *) die "引数は、なしか watch です（使い方は、このファイルの先頭）" ;; esac

command -v docker >/dev/null || die "docker が見つかりません（ホストで実行してください。開発コンテナの中では scripts/dev.sh）"
command -v infisical >/dev/null || die "infisical が見つかりません（Infisical を使わないときは、scripts/dev-up.sh を .env で流してください）"
project="${TOWNSCAN_INFISICAL_PROJECT_ID:-}"
env_name="${TOWNSCAN_INFISICAL_ENV:-dev}"
[ -n "$project" ] || die "TOWNSCAN_INFISICAL_PROJECT_ID がありません（Infisical のプロジェクト ID）"
case "$project$env_name" in
  *[!A-Za-z0-9_-]*) die "TOWNSCAN_INFISICAL_PROJECT_ID・TOWNSCAN_INFISICAL_ENV には、英数字・ハイフン・アンダースコアだけを使えます" ;;
esac
[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null || true)" = true ] \
  || die "開発コンテナ（$CONTAINER）が動いていません。devcontainer up --workspace-folder . で起動してください"
stop_hint="docker exec $CONTAINER pkill -f 'scripts/dev[.]sh'"
if docker exec "$CONTAINER" pgrep -f 'scripts/dev[.]sh' >/dev/null; then
  die "scripts/dev.sh は、もう動いています。起動し直すときは、先に止めてください: $stop_hint"
fi

pass=()
for name in "${SECRETS[@]}"; do pass+=(-e "$name"); done
# 端末の環境に同じ名前の値があっても使わない（Infisical が正。有料の鍵を、気づかずに渡さないため）
unset "${SECRETS[@]}"
infisical run --projectId "$project" --env "$env_name" -- \
  docker exec -d -u vscode -w /workspaces/TownScan "${pass[@]}" "$CONTAINER" \
  bash -c "exec scripts/dev.sh $mode >$LOG 2>&1" \
  || die "起動できませんでした（ホストで infisical login 済みか、プロジェクト ID・環境が合っているかを確かめてください）"

echo "起動を始めました（初回は、依存の取得とビルドで数分かかります）。"
echo "画面: http://localhost:3500   API: http://localhost:8500/api/health"
echo "ログ: docker exec $CONTAINER tail -f $LOG"
echo "止める: $stop_hint"
