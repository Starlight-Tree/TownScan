package claude_test

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/anthropics/anthropic-sdk-go/v2/option"

	"townscan/api/internal/chat"
	"townscan/api/internal/chat/claude"
	"townscan/api/internal/config"
	"townscan/api/internal/store"
)

// Claude の口の検査。実 API は呼ばない（偽のサーバー）。鍵は、テストの中の作り物。
const testKey = "claude-dummy-key-for-tests"

func question(previous string) chat.Question {
	areas := []store.Area{{ID: "z18-1-1", Name: "Rue de Metz", Ward: "ナンテール"}}
	return chat.Question{Instructions: chat.Instructions(areas, store.Run{MidYears: []int{2018, 2021}}), Text: "候補は何件？", Previous: previous, Tools: chat.DefaultRegistry(0).Definitions()}
}

func message(stop, content string) string {
	return `{"id":"msg_1","type":"message","role":"assistant","model":"claude-haiku-5-5","content":[` + content + `],"stop_reason":"` + stop + `","usage":{"input_tokens":1500,"output_tokens":40}}`
}

const useCount = `{"type":"thinking","thinking":"","signature":"s"},{"type":"tool_use","id":"toolu_1","name":"count_candidates","input":{"area_ids":[],"wards":[],"cls":"none","with_panels":false}}`

func serve(t *testing.T, handler http.HandlerFunc) *claude.Client {
	t.Helper()
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	t.Setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:1") // 環境変数では、接続先は変わらない
	return claude.New(config.Secret(testKey), config.DefaultClaudeModel, option.WithBaseURL(server.URL))
}

func TestChooseSendsOneRequestAndReadsTheTool(t *testing.T) {
	var body []byte
	var header http.Header
	client := serve(t, func(w http.ResponseWriter, r *http.Request) {
		body, _ = io.ReadAll(r.Body)
		header = r.Header.Clone()
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, message("tool_use", useCount))
	})
	d, tokens, err := client.Choose(context.Background(), question("（会話の続き）\n質問: こんにちは\n"))
	if err != nil || d.Tool != "count_candidates" || string(d.Input) != `{"area_ids":[],"wards":[],"cls":"none","with_panels":false}` {
		t.Fatalf("選んだもの = %s %s・%v", d.Tool, d.Input, err)
	}
	if tokens != (chat.Tokens{Model: "claude-haiku-5-5", Input: 1500, Output: 40}) {
		t.Errorf("使った量 = %+v", tokens)
	}
	if header.Get("Authorization") != "Bearer "+testKey || bytes.Contains(body, []byte(testKey)) {
		t.Error("鍵は、ヘッダーだけで送る")
	}
	// 送る内容を、丸ごと固定する。変えるときは UPDATE_GOLDEN=1 を付けて流し、testdata の差を確かめる
	var got bytes.Buffer
	if err := json.Indent(&got, body, "", "  "); err != nil {
		t.Fatal(err)
	}
	got.WriteByte('\n')
	const path = "testdata/request.json"
	if os.Getenv("UPDATE_GOLDEN") == "1" {
		if err := os.MkdirAll("testdata", 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, got.Bytes(), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got.Bytes(), want) {
		t.Errorf("Claude に送る内容が、%s と違います:\n%s", path, got.String())
	}
}

func TestStopReasons(t *testing.T) {
	for _, c := range []struct{ name, answer, tool, input string }{
		{"文だけを返した", message("end_turn", `{"type":"text","text":"候補は 7777 件です。"}`), "", ""},
		{"安全の判定で断られた", message("refusal", ``), "refuse", `{"topic":"forbidden"}`},
		{"途中で切れた呼び出しは使わない", message("max_tokens", useCount), "", ""},
	} {
		client := serve(t, func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(w, c.answer)
		})
		d, _, err := client.Choose(context.Background(), question(""))
		if err != nil || d.Tool != c.tool || string(d.Input) != c.input {
			t.Errorf("%s: %q %s・%v", c.name, d.Tool, d.Input, err)
		}
	}
}

// 失敗は、種類・HTTP の状態・理由の定数だけの *chat.LLMError。鍵・接続先・相手の本文は出ない。一時的な失敗だけ、1 回やり直す
func TestFailuresHideTheKeyAndTheBody(t *testing.T) {
	for _, c := range []struct {
		status       int
		kind, reason string
		calls        int
	}{
		{401, "auth", "AUTHENTICATION_ERROR", 1}, {400, "bad_request", "INVALID_REQUEST_ERROR", 1}, {404, "not_found", "NOT_FOUND_ERROR", 1},
		{429, "rate_limit", "RATE_LIMIT_ERROR", 2}, {529, "server", "OVERLOADED_ERROR", 2},
	} {
		calls := 0
		client := serve(t, func(w http.ResponseWriter, _ *http.Request) {
			calls++
			w.Header().Set("Content-Type", "application/json")
			w.Header().Set("Retry-After-Ms", "1")
			w.WriteHeader(c.status)
			_, _ = fmt.Fprintf(w, `{"type":"error","error":{"type":"%s","message":"secret %s"}}`, strings.ToLower(c.reason), testKey)
		})
		_, _, err := client.Choose(context.Background(), question(""))
		var failure *chat.LLMError
		if !errors.As(err, &failure) || failure.Kind != c.kind || failure.Status != c.status || failure.Reason != c.reason || calls != c.calls {
			t.Errorf("%d: %#v・%d 回", c.status, err, calls)
			continue
		}
		for _, out := range []string{err.Error(), fmt.Sprintf("%+v %#v", err, err), fmt.Sprintf("%v %+v %#v", client, client, client)} {
			if strings.Contains(out, testKey) || strings.Contains(out, "127.0.0.1") {
				t.Errorf("%d: 鍵か接続先が出ている: %s", c.status, out)
			}
		}
	}
}

func TestRedirectsAreNotFollowed(t *testing.T) {
	reached := false
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { reached = true }))
	defer other.Close()
	client := serve(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Location", other.URL)
		w.WriteHeader(http.StatusTemporaryRedirect)
	})
	_, _, err := client.Choose(context.Background(), question(""))
	var failure *chat.LLMError
	if !errors.As(err, &failure) || reached {
		t.Errorf("リダイレクト先に届いた=%v・%v", reached, err)
	}
}

func TestTheParentDeadlineAndCancelAreHonoured(t *testing.T) {
	client := serve(t, func(_ http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-r.Context().Done():
		case <-time.After(3 * time.Second):
		}
	})
	ctx, cancel := context.WithTimeout(context.Background(), 150*time.Millisecond)
	defer cancel()
	_, _, err := client.Choose(ctx, question(""))
	var failure *chat.LLMError
	if !errors.As(err, &failure) || failure.Kind != "timeout" {
		t.Errorf("期限 = %v", err)
	}
	ctx, cancel = context.WithCancel(context.Background())
	time.AfterFunc(100*time.Millisecond, cancel)
	if _, _, err := client.Choose(ctx, question("")); !errors.Is(err, context.Canceled) || errors.As(err, &failure) && failure.Kind == "" {
		t.Errorf("取り消し = %v", err)
	}
}
