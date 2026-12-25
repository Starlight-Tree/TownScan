// Package testdb は、DB を使うテストが、テストごとに新しいデータベースを作るための部品（テストからだけ使う）。
//
// 環境変数 TEST_DATABASE_URL（使い捨ての Postgres への接続。scripts/test-go.sh が用意する）が無いときは、テストを skip する。
// テストごとに別のデータベースを作るので、パッケージを並べて流しても（go test ./...）、互いの行を消さない。
package testdb

import (
	"context"
	"crypto/rand"
	"encoding/binary"
	"encoding/hex"
	"io"
	"net"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
)

// URL は、新しい空のデータベースへの接続文字列を返す（テストの終わりに、そのデータベースを消す）。
func URL(t testing.TB) string {
	t.Helper()
	base := os.Getenv("TEST_DATABASE_URL")
	if base == "" {
		t.Skip("TEST_DATABASE_URL が未設定のため DB のテストを飛ばします（scripts/test-go.sh で実行してください）")
	}
	u, err := url.Parse(base)
	if err != nil {
		t.Fatalf("TEST_DATABASE_URL を読めません: %v", err)
	}
	var b [6]byte
	if _, err := rand.Read(b[:]); err != nil {
		t.Fatal(err)
	}
	name := "tsgo_" + hex.EncodeToString(b[:])

	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	admin, err := pgx.Connect(ctx, base)
	if err != nil {
		t.Fatalf("テスト用の DB に接続できません: %v", err)
	}
	defer admin.Close(ctx)
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+name); err != nil {
		t.Fatalf("テスト用のデータベースを作れません: %v", err)
	}
	t.Cleanup(func() {
		cctx, ccancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer ccancel()
		c, err := pgx.Connect(cctx, base)
		if err != nil {
			t.Logf("後始末: 接続できません: %v", err)
			return
		}
		defer c.Close(cctx)
		if _, err := c.Exec(cctx, "DROP DATABASE IF EXISTS "+name+" WITH (FORCE)"); err != nil {
			t.Logf("後始末: %s を消せません: %v", name, err)
		}
	})
	u.Path = "/" + name
	return u.String()
}

// Startup は、接続の始まりだけを受け取る偽の Postgres を立て、その接続文字列と、最初の接続で届いた起動の項目（user・statement_timeout など）を返す。
// コマンドが、設定を実際の接続へ渡しているか（配線）を、DB なしで確かめるため。受け取った接続はすぐ閉じるので、呼び出し側には、届かない DB に見える。
func Startup(t testing.TB) (dsn string, params <-chan map[string]string) {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = ln.Close() })
	first := make(chan map[string]string, 1)
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			if p, err := readStartup(c); err == nil {
				select {
				case first <- p:
				default: // 2 本目からは捨てる
				}
			}
			_ = c.Close()
		}
	}()
	return "postgresql://u:pw@" + ln.Addr().String() + "/x?sslmode=disable", first
}

// readStartup は、起動の通知（長さ 4 バイト・版 4 バイト・「名前 NUL 値 NUL」の並び・終わりの NUL）を読む。
func readStartup(c net.Conn) (map[string]string, error) {
	_ = c.SetDeadline(time.Now().Add(5 * time.Second))
	var size uint32
	if err := binary.Read(c, binary.BigEndian, &size); err != nil {
		return nil, err
	}
	if size < 8 || size > 10000 {
		return nil, io.ErrUnexpectedEOF
	}
	body := make([]byte, size-4)
	if _, err := io.ReadFull(c, body); err != nil {
		return nil, err
	}
	params := map[string]string{}
	fields := strings.Split(string(body[4:]), "\x00")
	for i := 0; i+1 < len(fields) && fields[i] != ""; i += 2 {
		params[fields[i]] = fields[i+1]
	}
	return params, nil
}
