# shellcheck shell=bash
# 使い捨ての Postgres の起動（test-go.sh・test-loader.sh・test-contract.sh が読み込む。単体では流さない）。
# 後始末（コンテナとネットワークを消す trap）は、呼び出し側が、起動の前に置く。

TEST_DB_IMAGE=postgres:17

# start_test_db <コンテナ名> <ネットワーク名> <DB 名> <パスワード> <max_connections>
# 外へ出られないネットワーク（--internal）を作り、その中で Postgres（mem_limit 256m・データは tmpfs・ポートは公開しない）を起動して、
# 接続できるまで待つ。60 秒以内に起動しなければ、スクリプトごと止める（exit 1）。パスワードは表示しない。
start_test_db() {
  local db="$1" net="$2" dbname="$3" pw="$4" max_connections="$5" i
  docker network create --internal "$net" >/dev/null
  docker run -d --name "$db" --network "$net" --memory 256m --memory-swap 256m \
    --tmpfs /var/lib/postgresql/data \
    -e POSTGRES_USER=townscan -e POSTGRES_PASSWORD="$pw" -e POSTGRES_DB="$dbname" \
    "$TEST_DB_IMAGE" -c fsync=off -c shared_buffers=32MB -c max_connections="$max_connections" >/dev/null
  for i in $(seq 1 60); do
    # -h 127.0.0.1: 初回の初期化中の一時サーバー（ソケットだけ待ち受ける）を、起動済みと見なさないため
    if docker exec "$db" pg_isready -h 127.0.0.1 -U townscan -d "$dbname" >/dev/null 2>&1; then return 0; fi
    if [ "$i" = 60 ]; then echo "Postgres が 60 秒以内に起動しませんでした" >&2; exit 1; fi
    sleep 1
  done
}
