package chat

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"townscan/api/internal/config"
	"townscan/api/internal/store"
)

// 実 LLM（Gemini）の窓口（gemini.go）と、道具を選ばせる口（gemini_model.go）、どちらの AI でも使う処理（llm_args.go・llm_error.go）の検査。実 API は呼ばない: HTTP は、net/http/httptest の偽のサーバー
// （127.0.0.1 の空きポート。外へは出ない）か、偽の送信関数（sendFunc）に差し替える。キーは、テストの中の作り物。
// 期限・待ちは、短い値に差し替えるか、偽の時計（fakeClock）で確かめる（実際に 27 秒は待たない）。

const (
	testKey   = "AIzaSyTEST-SECRET-KEY_0123456789abcdef" // どの出力にも出てはいけない
	testModel = "gemini-test-model"
)

// ---- 偽の Gemini ----

type recordedRequest struct {
	Method, Path, RawQuery string
	Header                 http.Header
	Body                   map[string]any
	Raw                    string
}

// geminiStep は、1 回の呼び出しへの応答の台本。
type geminiStep func(w http.ResponseWriter, r *http.Request)

type fakeGemini struct {
	t        *testing.T
	srv      *httptest.Server
	mu       sync.Mutex
	script   []geminiStep
	repeat   geminiStep
	requests []recordedRequest
}

func newFakeGemini(t *testing.T, steps ...geminiStep) *fakeGemini {
	t.Helper()
	f := &fakeGemini{t: t, script: steps}
	f.srv = httptest.NewServer(http.HandlerFunc(f.handle))
	t.Cleanup(f.srv.Close)
	return f
}

func (f *fakeGemini) handle(w http.ResponseWriter, r *http.Request) {
	raw, _ := io.ReadAll(io.LimitReader(r.Body, 16<<20))
	var body map[string]any
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	_ = dec.Decode(&body)
	f.mu.Lock()
	f.requests = append(f.requests, recordedRequest{Method: r.Method, Path: r.URL.Path, RawQuery: r.URL.RawQuery, Header: r.Header.Clone(), Body: body, Raw: string(raw)})
	var step geminiStep
	switch {
	case f.repeat != nil:
		step = f.repeat
	case len(f.script) > 0:
		step, f.script = f.script[0], f.script[1:]
	}
	f.mu.Unlock()
	if step == nil {
		f.t.Errorf("台本より多く呼ばれた（%d 回目）", len(f.requests))
		http.Error(w, "台本が尽きた", 599)
		return
	}
	step(w, r)
}

func (f *fakeGemini) count() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.requests)
}

func (f *fakeGemini) reqs() []recordedRequest {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]recordedRequest(nil), f.requests...)
}

func fcall(name string, args map[string]any, extra ...map[string]any) map[string]any {
	if args == nil {
		args = map[string]any{}
	}
	p := map[string]any{"functionCall": map[string]any{"name": name, "args": args}}
	for _, e := range extra { // id は functionCall の中、thoughtSignature は parts の中
		for k, v := range e {
			if k == "id" {
				p["functionCall"].(map[string]any)["id"] = v
			} else {
				p[k] = v
			}
		}
	}
	return p
}

func reply(parts ...map[string]any) map[string]any {
	ps := make([]any, len(parts))
	for i, p := range parts {
		ps[i] = p
	}
	return map[string]any{"candidates": []any{map[string]any{"content": map[string]any{"role": "model", "parts": ps}, "finishReason": "STOP"}}}
}

func textPart(s string) map[string]any { return map[string]any{"text": s} }

func jsonStep(status int, v any) geminiStep {
	return func(w http.ResponseWriter, _ *http.Request) {
		b, _ := json.Marshal(v)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = w.Write(b)
	}
}

func rawStep(status int, body string) geminiStep {
	return func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(status)
		_, _ = io.WriteString(w, body)
	}
}

func okReplyStep(v any) geminiStep { return jsonStep(200, v) }
func say(text string) geminiStep   { return okReplyStep(reply(textPart(text))) }

// helpText は、使い方の回答の本文（コードが作る）。
const helpText = "このアプリは、パリ南西の近郊の空中写真から、新築の候補を棟ごとに見つけて答えます。次のように聞けます。"

func call(name string, args map[string]any, extra ...map[string]any) geminiStep {
	return okReplyStep(reply(fcall(name, args, extra...)))
}

// googleError は、Google のエラーの形。message に、キーを入れておく（出さないことを確かめるため）。
func googleError(status int, googleStatus, reason string) geminiStep {
	err := map[string]any{"code": status, "message": "Quota exceeded for key " + testKey, "status": googleStatus}
	if reason != "" {
		err["details"] = []any{map[string]any{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}}
	}
	return jsonStep(status, map[string]any{"error": err})
}

// hangStep は、応答を返さない（クライアントが切るまで待つ）。
func hangStep() geminiStep {
	return func(_ http.ResponseWriter, r *http.Request) {
		select {
		case <-r.Context().Done():
		case <-time.After(10 * time.Second):
		}
	}
}

// dropStep は、応答を返さずに、接続を切る。
func dropStep() geminiStep {
	return func(w http.ResponseWriter, _ *http.Request) {
		conn, _, err := w.(http.Hijacker).Hijack()
		if err == nil {
			conn.Close()
		}
	}
}

// ---- サービスの組み立て ----

type testLogs struct {
	mu    sync.Mutex
	lines []string
}

func (l *testLogs) logf(format string, args ...any) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.lines = append(l.lines, fmt.Sprintf(format, args...))
}

func (l *testLogs) text() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return strings.Join(l.lines, "\n")
}

// geminiService は、偽の Gemini（f）へ向けたサービス。待ちは短い値にする（再試行の待ち 5 ms）。
func geminiService(t *testing.T, f *fakeGemini, data Data, mut ...func(*GeminiConfig)) (*Service, *testLogs) {
	t.Helper()
	cfg := GeminiConfig{
		APIKey: config.Secret(testKey), Model: testModel, BaseURL: f.srv.URL + "/v1beta/models",
		CallTimeout: 5 * time.Second, Deadline: 10 * time.Second, RetryDelay: 5 * time.Millisecond, MinAttempt: 100 * time.Millisecond,
	}
	for _, m := range mut {
		m(&cfg)
	}
	logs := &testLogs{}
	s, err := New(data, Config{Provider: "gemini", Gemini: cfg}, logs.logf)
	if err != nil {
		t.Fatal(err)
	}
	return s, logs
}

func ask(s *Service, text string, history ...Message) (Reply, error) {
	return s.Answer(context.Background(), append(append([]Message{}, history...), user(text)))
}

// mustAsk は、成功する質問。結果は、模擬モデルのときと同じ形（結果と tool_calls が同じ数）。
func mustAsk(t *testing.T, s *Service, text string, history ...Message) Reply {
	t.Helper()
	r, err := ask(s, text, history...)
	if err != nil {
		t.Fatalf("エラー: %v", err)
	}
	if r.Role != "assistant" || len(r.Results) != len(r.ToolCalls) || len(r.Results) < 1 {
		t.Fatalf("返答 = %s", jsonOf(t, r))
	}
	for _, res := range r.Results {
		checkResultShape(t, text, res)
	}
	return r
}

// llmErr は、エラーが *LLMError であること。
func llmErr(t *testing.T, err error) *LLMError {
	t.Helper()
	var le *LLMError
	if !errors.As(err, &le) {
		t.Fatalf("*LLMError のはずが: %T %v", err, err)
	}
	return le
}

// noSecrets は、キー・キーを含む URL の断片・偽のサーバーの URL が、どの出力にも無いこと。
func noSecrets(t *testing.T, f *fakeGemini, label string, outputs ...string) {
	t.Helper()
	for _, o := range outputs {
		for _, bad := range []string{testKey, "key=", "AIzaSy", f.srv.URL, strings.TrimPrefix(f.srv.URL, "http://")} {
			if strings.Contains(o, bad) {
				t.Errorf("%s: 出力に %q が含まれる: %s", label, bad, o)
			}
		}
	}
}

// ---- (a) 件数の質問: functionCall → 結果 → 文 ----

// ---- 数字の検査: LLM が結果に無い数字を書いた文は、安全なテンプレートに替わる ----

// ---- 範囲外 → refuse の結果 ----

// ---- 上限 ----

// ---- 失敗: HTTP の状態・タイムアウト・壊れた応答 → *LLMError。キー・URL・本文が、エラーにもログにも無い ----

func TestHTTPFailuresAreLLMErrorsWithoutTheKeyAndNeverFallBackToTheMock(t *testing.T) {
	cases := []struct {
		name   string
		step   func(t *testing.T) geminiStep
		kind   string
		status int
		reason string
	}{
		{"429", func(*testing.T) geminiStep { return googleError(429, "RESOURCE_EXHAUSTED", "") }, "rate_limit", 429, "RESOURCE_EXHAUSTED"},
		{"500", func(*testing.T) geminiStep { return googleError(500, "INTERNAL", "") }, "server", 500, "INTERNAL"},
		{"503", func(*testing.T) geminiStep { return googleError(503, "UNAVAILABLE", "") }, "server", 503, "UNAVAILABLE"},
		{"504", func(*testing.T) geminiStep { return rawStep(504, "") }, "server", 504, ""},
		{"401", func(*testing.T) geminiStep { return googleError(401, "UNAUTHENTICATED", "") }, "auth", 401, "UNAUTHENTICATED"},
		{"403", func(*testing.T) geminiStep { return googleError(403, "PERMISSION_DENIED", "") }, "auth", 403, "PERMISSION_DENIED"},
		{"400 無効なキー", func(*testing.T) geminiStep { return googleError(400, "INVALID_ARGUMENT", "API_KEY_INVALID") }, "bad_request", 400, "INVALID_ARGUMENT/API_KEY_INVALID"},
		{"404", func(*testing.T) geminiStep { return googleError(404, "NOT_FOUND", "") }, "not_found", 404, "NOT_FOUND"},
		{"理由が定数の形でない", func(*testing.T) geminiStep { return googleError(500, "has space "+testKey, testKey) }, "server", 500, ""},
		{"エラー本文が JSON でない", func(*testing.T) geminiStep { return rawStep(502, "<html>Bad Gateway "+testKey+"</html>") }, "server", 502, ""},
		{"接続が切れる", func(*testing.T) geminiStep { return dropStep() }, "network", 0, ""},
		{"本文が壊れた JSON", func(*testing.T) geminiStep { return rawStep(200, `{"candidates": [ {"con`) }, "invalid_json", 0, ""},
		{"本文が JSON でない", func(*testing.T) geminiStep { return rawStep(200, "<html>Bad Gateway</html>") }, "invalid_json", 0, ""},
		{"本文が配列", func(*testing.T) geminiStep { return rawStep(200, "[1, 2, 3]") }, "invalid_json", 0, ""},
		{"本文が空", func(*testing.T) geminiStep { return rawStep(200, "") }, "invalid_json", 0, ""},
		{"JSON のあとに余分な文字", func(*testing.T) geminiStep { return rawStep(200, `{"candidates":[]} x`) }, "invalid_json", 0, ""},
		{"本文が上限（2 MiB）を超える", func(*testing.T) geminiStep { return rawStep(200, strings.Repeat(" ", 2<<20+5)) }, "too_large", 0, ""},
		{"リダイレクトは追わない", func(t *testing.T) geminiStep {
			other := newFakeGemini(t, say("ここへ来てはいけない"))
			t.Cleanup(func() {
				if other.count() != 0 {
					t.Errorf("リダイレクト先に、%d 回の要求が届いた（キーのヘッダーを別のホストへ送った）", other.count())
				}
			})
			return func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Location", other.srv.URL+"/steal")
				w.WriteHeader(302)
			}
		}, "http_error", 302, ""},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			f := newFakeGemini(t)
			f.repeat = c.step(t)
			s, logs := geminiService(t, f, newFakeData())
			r, err := ask(s, "新規出現は何件？")
			if err == nil {
				t.Fatalf("成功した（模擬に切り替えた？）: %s", jsonOf(t, r))
			}
			le := llmErr(t, err)
			if le.Kind != c.kind || le.Status != c.status || le.Reason != c.reason {
				t.Errorf("失敗 = %+v、期待 %s・%d・%q", le, c.kind, c.status, c.reason)
			}
			// 一時的な失敗（5xx・タイムアウト・接続エラー）だけ、1 回やり直す。4xx・壊れた応答は、やり直さない
			transient := c.kind == "server" || c.kind == "timeout" || c.kind == "network"
			wantCalls := 1
			if transient {
				wantCalls = 2
			}
			if f.count() != wantCalls {
				t.Errorf("呼び出し %d 回、期待 %d", f.count(), wantCalls)
			}
			if got := strings.Count(logs.text(), "やり直します"); got != wantCalls-1 {
				t.Errorf("やり直しのログ %d 行、期待 %d: %s", got, wantCalls-1, logs.text())
			}
			noSecrets(t, f, "エラー・ログ", err.Error(), fmt.Sprintf("%v %+v %#v %q", le, le, le, le), logs.text())
			for _, req := range f.reqs() { // キーは URL でなくヘッダー（やり直しの要求も同じ）
				if req.Header.Get("x-goog-api-key") != testKey || req.RawQuery != "" || strings.Contains(req.Path, "key") {
					t.Errorf("要求 = %s ?%s %v", req.Path, req.RawQuery, req.Header)
				}
			}
		})
	}
}

func TestATimeoutIsRetriedOnceAndThenFails(t *testing.T) {
	f := newFakeGemini(t)
	f.repeat = hangStep()
	s, logs := geminiService(t, f, newFakeData(), func(c *GeminiConfig) { c.CallTimeout = 150 * time.Millisecond })
	_, err := ask(s, "使い方")
	if le := llmErr(t, err); le.Kind != "timeout" || le.Status != 0 {
		t.Errorf("失敗 = %+v", le)
	}
	if f.count() != 2 || !strings.Contains(logs.text(), "種別=timeout HTTP=None 理由=None") {
		t.Errorf("呼び出し %d 回: %s", f.count(), logs.text())
	}
}

func TestAGoodResponseThroughTheRealHTTPPath(t *testing.T) {
	f := newFakeGemini(t, call("show_help", nil))
	s, _ := geminiService(t, f, newFakeData())
	r := mustAsk(t, s, "使い方")
	if _, ok := r.Results[0].(TableResult); !ok || r.Content != helpText {
		t.Errorf("返答 = %s", jsonOf(t, r))
	}
}

func TestUnusableModelResponsesAreLLMErrors(t *testing.T) {
	cases := []struct {
		name string
		resp any
		kind string
	}{
		{"空", map[string]any{}, "no_candidates"},
		{"候補が空", map[string]any{"candidates": []any{}}, "no_candidates"},
		{"候補が辞書でない", map[string]any{"candidates": []any{"x"}}, "no_candidates"},
		{"拒否", map[string]any{"promptFeedback": map[string]any{"blockReason": "SAFETY"}}, "blocked"},
		{"拒否（理由が文字列でない）", map[string]any{"promptFeedback": map[string]any{"blockReason": json.Number("5")}}, "blocked"},
		{"本文なし", map[string]any{"candidates": []any{map[string]any{"finishReason": "SAFETY"}}}, "empty_content"},
		{"parts が空", map[string]any{"candidates": []any{map[string]any{"content": map[string]any{"parts": []any{}}, "finishReason": "MAX_TOKENS"}}}, "empty_content"},
		{"parts が辞書でない", map[string]any{"candidates": []any{map[string]any{"content": map[string]any{"parts": []any{"not a dict"}}}}}, "empty_content"},
		{"名前の無い呼び出し", reply(map[string]any{"functionCall": map[string]any{"args": map[string]any{}}}), "invalid_function_call"},
		{"名前が文字列でない", reply(map[string]any{"functionCall": map[string]any{"name": json.Number("5")}}), "invalid_function_call"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			f := newFakeGemini(t, okReplyStep(c.resp))
			s, _ := geminiService(t, f, newFakeData())
			_, err := ask(s, "件数は？")
			if le := llmErr(t, err); le.Kind != c.kind {
				t.Errorf("種別 = %s、期待 %s", le.Kind, c.kind)
			}
			if f.count() != 1 {
				t.Errorf("呼び出し %d 回（壊れた応答は、やり直さない）", f.count())
			}
		})
	}
	// 理由は、Google の定数の形のときだけ残る
	if le := newLLMError("blocked", 0, "SAFETY"); le.Reason != "SAFETY" {
		t.Errorf("理由 = %q", le.Reason)
	}
	if le := newLLMError("server", 500, "has space"); le.Reason != "" {
		t.Errorf("理由 = %q", le.Reason)
	}
}

func TestAFailedRequestDoesNotBreakTheNextOne(t *testing.T) {
	f := newFakeGemini(t, googleError(429, "RESOURCE_EXHAUSTED", ""), call("show_help", nil))
	s, _ := geminiService(t, f, newFakeData())
	if _, err := ask(s, "使い方"); err == nil {
		t.Fatal("1 回目は失敗するはず")
	}
	if r := mustAsk(t, s, "使い方"); r.Content != helpText {
		t.Errorf("content = %q", r.Content)
	}
}

// ---- 再試行: 一時的な失敗だけ・チャット 1 回の要求につき最大 1 回・期限つき ----

func TestA503IsRetriedOnceAndTheSecondTrySucceeds(t *testing.T) {
	f := newFakeGemini(t, googleError(503, "UNAVAILABLE", ""), call("show_help", nil))
	s, logs := geminiService(t, f, newFakeData())
	r := mustAsk(t, s, "使い方")
	if r.Content != helpText || f.count() != 2 {
		t.Errorf("返答 = %s・%d 回", jsonOf(t, r), f.count())
	}
	if reqs := f.reqs(); reqs[0].Raw != reqs[1].Raw { // やり直しは、同じ本文を送る
		t.Error("やり直しの本文が違う")
	}
	// やり直したことは、種別つきでログに残る（成功しても残る）。キー・URL・本文は出ない
	if !strings.Contains(logs.text(), "種別=server HTTP=503 理由=UNAVAILABLE") || !strings.Contains(logs.text(), "やり直します") {
		t.Errorf("ログ = %s", logs.text())
	}
	noSecrets(t, f, "ログ", logs.text())
}

func TestEachRequestHasItsOwnRetry(t *testing.T) {
	f := newFakeGemini(t,
		googleError(503, "", ""), call("show_help", nil),
		googleError(503, "", ""), call("show_help", nil))
	s, _ := geminiService(t, f, newFakeData())
	mustAsk(t, s, "使い方")
	mustAsk(t, s, "使い方") // 前の要求が再試行を使ったことは、次の要求に響かない
	if f.count() != 4 {
		t.Errorf("呼び出し %d 回", f.count())
	}
}

func TestOtherFailuresAreNotRetried(t *testing.T) {
	for _, kind := range []struct {
		name string
		step geminiStep
	}{
		{"429", googleError(429, "RESOURCE_EXHAUSTED", "")}, {"403", googleError(403, "", "")}, {"400", googleError(400, "", "")},
		{"404", googleError(404, "", "")}, {"本文が壊れている", rawStep(200, "{")},
	} {
		f := newFakeGemini(t, kind.step)
		s, logs := geminiService(t, f, newFakeData())
		if _, err := ask(s, "使い方"); err == nil || f.count() != 1 || strings.Contains(logs.text(), "やり直します") {
			t.Errorf("%s: %v・%d 回・%s", kind.name, err, f.count(), logs.text())
		}
	}
}

// 期限は、短い値に差し替えて、本物の HTTP で確かめる。
func TestTheRequestDeadlineEndsAHangingServerInTime(t *testing.T) {
	f := newFakeGemini(t)
	f.repeat = hangStep()
	s, _ := geminiService(t, f, newFakeData(), func(c *GeminiConfig) {
		c.CallTimeout = 2 * time.Second
		c.Deadline = 400 * time.Millisecond
		c.MinAttempt = 50 * time.Millisecond
	})
	start := time.Now()
	_, err := ask(s, "使い方")
	elapsed := time.Since(start)
	if le := llmErr(t, err); le.Kind != "timeout" {
		t.Errorf("種別 = %s", le.Kind)
	}
	// 1 回目は、期限いっぱい（400 ms）までは待たない。待ちは min(呼び出しの上限, 残り) = 400 ms → 失敗 → 残りが無いので、やり直さない
	if elapsed < 300*time.Millisecond || elapsed > 1500*time.Millisecond {
		t.Errorf("所要 %v（期限 400 ms）", elapsed)
	}
	if f.count() != 1 {
		t.Errorf("呼び出し %d 回（残りの期限が無いので、やり直さない）", f.count())
	}
}

func TestAParentDeadlineShorterThanTheBudgetIsHonoured(t *testing.T) {
	f := newFakeGemini(t)
	f.repeat = hangStep()
	s, _ := geminiService(t, f, newFakeData(), func(c *GeminiConfig) { c.CallTimeout = 5 * time.Second; c.Deadline = 10 * time.Second })
	ctx, cancel := context.WithTimeout(context.Background(), 300*time.Millisecond) // 要求全体の期限（httpx.Timeout）
	defer cancel()
	start := time.Now()
	_, err := s.Answer(ctx, []Message{user("使い方")})
	if le := llmErr(t, err); le.Kind != "timeout" && le.Kind != "deadline" {
		t.Errorf("種別 = %s", le.Kind)
	}
	if time.Since(start) > 2*time.Second {
		t.Errorf("要求全体の期限（300 ms）を超えて待った: %v", time.Since(start))
	}
}

func TestAClientThatLeavesIsNotAnLLMFailure(t *testing.T) {
	f := newFakeGemini(t)
	f.repeat = hangStep()
	s, logs := geminiService(t, f, newFakeData())
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		time.Sleep(150 * time.Millisecond)
		cancel()
	}()
	_, err := s.Answer(ctx, []Message{user("使い方")})
	var le *LLMError
	if !errors.Is(err, context.Canceled) || errors.As(err, &le) {
		t.Errorf("err = %v（取り消しのはず。LLM の失敗にしない）", err)
	}
	if f.count() != 1 || strings.Contains(logs.text(), "やり直します") {
		t.Errorf("取り消しのあとに、やり直した: %d 回・%s", f.count(), logs.text())
	}
}

// ---- 偽の時計で、27 秒の期限を確かめる（実際には待たない。既定の値: 呼び出し 20 秒・要求 27 秒・待ち 1 秒・最小 5 秒） ----

type fakeClock struct {
	now    time.Time
	sleeps []time.Duration
}

func newFakeClock() *fakeClock { return &fakeClock{now: time.Now()} }

func (c *fakeClock) Now() time.Time { return c.now }
func (c *fakeClock) Sleep(_ context.Context, d time.Duration) error {
	c.sleeps = append(c.sleeps, d)
	c.now = c.now.Add(d)
	return nil
}

type sendStep struct {
	took time.Duration // この呼び出しにかかった時間（時計を進める）
	resp map[string]any
	err  error
}

// fakeSend は、sendFunc の偽物。台本を 1 回ごとに 1 つ使い、渡された待ちの上限を記録する。
type fakeSend struct {
	clock    *fakeClock
	steps    []sendStep
	timeouts []time.Duration
}

func (f *fakeSend) send(_ context.Context, _ map[string]any, timeout time.Duration) (map[string]any, error) {
	f.timeouts = append(f.timeouts, timeout)
	step := f.steps[0]
	f.steps = f.steps[1:]
	f.clock.now = f.clock.now.Add(step.took)
	return step.resp, step.err
}

func timeoutFailure() error { return newLLMError("timeout", 0, "") }
func serverFailure() error  { return newLLMError("server", 503, "UNAVAILABLE") }

func fakeClient(t *testing.T, steps ...sendStep) (*geminiClient, *fakeClock, *fakeSend) {
	t.Helper()
	c, err := newGeminiClient(GeminiConfig{APIKey: config.Secret(testKey), Model: testModel}, nil)
	if err != nil {
		t.Fatal(err)
	}
	clock := newFakeClock()
	fs := &fakeSend{clock: clock, steps: steps}
	c.now, c.sleep, c.send = clock.Now, clock.Sleep, fs.send
	return c, clock, fs
}

func TestDefaultsAreThePythonValues(t *testing.T) {
	c, _, _ := fakeClient(t)
	if c.callTimeout != 20*time.Second || c.deadline != 27*time.Second || c.retryDelay != time.Second || c.minAttempt != 5*time.Second {
		t.Errorf("既定 = %v %v %v %v", c.callTimeout, c.deadline, c.retryDelay, c.minAttempt)
	}
	if RequestDeadline != 27*time.Second || maxRetries != 1 {
		t.Error("定数が Python と違う")
	}
	if want := "https://generativelanguage.googleapis.com/v1beta/models/" + testModel + ":generateContent"; c.endpoint != want {
		t.Errorf("endpoint = %s", c.endpoint)
	}
}

func TestTheRetryWaitIsTakenFromTheRemainingDeadline(t *testing.T) {
	// 20 秒のタイムアウトのあと 1 秒待つと、残りは 27 - 21 = 6 秒。やり直しの待ちは、その残りを超えない
	ok := reply(textPart("結果のとおりです。"))
	c, clock, fs := fakeClient(t, sendStep{20 * time.Second, nil, timeoutFailure()}, sendStep{2 * time.Second, ok, nil})
	got, err := c.generate(context.Background(), nil, c.newBudget(context.Background()))
	if err != nil || jsonOf(t, got) != jsonOf(t, ok) {
		t.Fatalf("結果 = %v・%v", got, err)
	}
	if fmt.Sprint(fs.timeouts) != "[20s 6s]" || fmt.Sprint(clock.sleeps) != "[1s]" {
		t.Errorf("待ち = %v・%v", fs.timeouts, clock.sleeps)
	}
}

func TestARequestWithARetryNeverRunsPastTheDeadline(t *testing.T) {
	// 20 秒のタイムアウト → 1 秒待つ → 残り 6 秒の呼び出しも、6 秒（その上限いっぱい）で失敗
	c, clock, fs := fakeClient(t, sendStep{20 * time.Second, nil, timeoutFailure()}, sendStep{6 * time.Second, nil, timeoutFailure()})
	start := clock.now
	_, err := c.generate(context.Background(), nil, c.newBudget(context.Background()))
	if le := llmErr(t, err); le.Kind != "timeout" || len(fs.timeouts) != 2 {
		t.Errorf("失敗 = %+v・%d 回", le, len(fs.timeouts))
	}
	if clock.now.Sub(start) != 27*time.Second {
		t.Errorf("全体の所要 %v、期待 27 秒", clock.now.Sub(start))
	}
}

func TestNoRetryWhenTooLittleOfTheDeadlineIsLeft(t *testing.T) {
	for _, c := range []struct {
		slow    time.Duration
		retried bool
	}{
		{21 * time.Second, true},          // 残り 6 秒 - 待ち 1 秒 = 5 秒（新しい呼び出しの最小）。ちょうど足りる
		{21500 * time.Millisecond, false}, // 残り 5.5 秒 - 待ち 1 秒 = 4.5 秒。足りないので、やり直さず、最初の失敗のまま
		{26 * time.Second, false},
	} {
		ok := reply(textPart("結果のとおりです。"))
		client, clock, fs := fakeClient(t, sendStep{c.slow, nil, serverFailure()}, sendStep{time.Second, ok, nil})
		got, err := client.generate(context.Background(), nil, client.newBudget(context.Background()))
		if c.retried {
			if err != nil || got == nil || fmt.Sprint(clock.sleeps) != "[1s]" || fmt.Sprint(fs.timeouts) != "[20s 5s]" {
				t.Errorf("%v: %v・%v・%v", c.slow, err, clock.sleeps, fs.timeouts)
			}
			continue
		}
		if le := llmErr(t, err); le.Kind != "server" || le.Status != 503 || len(clock.sleeps) != 0 || len(fs.timeouts) != 1 {
			t.Errorf("%v: %v・%v・%v", c.slow, err, clock.sleeps, fs.timeouts)
		}
	}
}

func TestTheBudgetNeverOutlivesTheParentContext(t *testing.T) {
	c, clock, fs := fakeClient(t, sendStep{time.Second, reply(textPart("x")), nil})
	ctx, cancel := context.WithDeadline(context.Background(), clock.now.Add(3*time.Second)) // 要求全体の期限が、先に来る
	defer cancel()
	_, err := c.generate(ctx, nil, c.newBudget(ctx))
	if le := llmErr(t, err); le.Kind != "deadline" || len(fs.timeouts) != 0 { // 残り 3 秒 < 5 秒。呼ばない
		t.Errorf("失敗 = %+v・%d 回", le, len(fs.timeouts))
	}
}

// ---- データが無いとき・設定 ----

func TestNoDataDoesNotCallTheLLM(t *testing.T) {
	f := newFakeGemini(t)
	d := newFakeData()
	d.run = nil
	s, _ := geminiService(t, f, d)
	r := mustAsk(t, s, "件数は？")
	if r.Results[0].(RefusalResult).Reason != "no_data" || f.count() != 0 {
		t.Errorf("返答 = %s・%d 回", jsonOf(t, r), f.count())
	}
}

func TestNewWithGeminiNeedsAKeyAndNeverShowsIt(t *testing.T) {
	d := newFakeData()
	for _, cfg := range []GeminiConfig{{Model: testModel}, {APIKey: "", Model: testModel}, {APIKey: config.Secret(testKey)}} {
		_, err := New(d, Config{Provider: "gemini", Gemini: cfg}, nil)
		if err == nil || strings.Contains(err.Error(), testKey) {
			t.Errorf("%+v: err = %v", cfg, err)
		}
	}
	if _, err := New(d, Config{Provider: "gemini"}, nil); err == nil || !strings.Contains(err.Error(), "GEMINI_API_KEY") {
		t.Errorf("キー無し: %v", err)
	}
	// mock のときは、gemini の設定を読まない（キーが空でも、通る）
	if s, err := New(d, Config{Provider: "mock"}, nil); err != nil || s.ai != nil {
		t.Errorf("mock: %v", err)
	}
	// どの書き方でも、キーは出ない
	cfg := GeminiConfig{APIKey: config.Secret(testKey), Model: testModel}
	c, err := newGeminiClient(cfg, nil)
	if err != nil {
		t.Fatal(err)
	}
	s := &Service{ai: c}
	for _, out := range []string{fmt.Sprintf("%v|%+v|%#v|%s", c, c, c, c), fmt.Sprintf("%v|%+v|%#v", cfg, cfg, cfg), fmt.Sprintf("%v|%+v", s, s), jsonOf(t, cfg)} {
		if strings.Contains(out, testKey) || strings.Contains(out, "AIzaSy") {
			t.Errorf("キーが出ている: %s", out)
		}
	}
	if !strings.Contains(fmt.Sprint(c), testModel) {
		t.Errorf("モデル名は出してよい: %v", c)
	}
}

// 模擬モデルは、既定のまま、ネットワークを開かない。
func TestMockIsStillTheDefaultAndNeverTouchesTheNetwork(t *testing.T) {
	s, _ := newTestService(t, newFakeData())
	if s.ai != nil {
		t.Fatal("mock なのに、実 LLM の窓口がある")
	}
	r := answer(t, s, user("新規出現の候補は何件ありますか？"))
	if r.Results[0].(CountResult).Total != 4 || !strings.Contains(r.Content, "4 件") {
		t.Errorf("返答 = %s", jsonOf(t, r))
	}
}

// ---- 会話の送り方 ----

// ---- 部品 ----

func TestResolveAreaNames(t *testing.T) {
	areas := newFakeData().areas
	cases := []struct {
		in   any
		want string
	}{
		{[]any{"合成町", "試験町"}, a1 + " " + a2},
		{[]any{"\u3000合成町\u3000"}, a1}, // 全角の空白
		{[]any{"合成"}, a1},              // 「町」を除いた名前（2 文字以上）
		{[]any{"合成町", "合成町"}, a1},      // 重複は 1 つに
		{a1, a1},                       // 文字列 1 つでも、ID のままなら通す
		{[]any{"仮想町"}, a3},
		{[]any{"z18-0-0", "存在しない町"}, "z18-0-0 存在しない町"}, // 直せないものは、そのまま（Registry が断る）
		{[]any{map[string]any{"a": json.Number("1")}}, `{"a":1}`},
		{[]any{}, ""},
		{nil, ""},
		{[]any{"町"}, "町"}, // 核が 1 文字以下なら、部分一致しない
	}
	for _, c := range cases {
		if got := strings.Join(resolveAreaNames(c.in, areas), " "); got != c.want {
			t.Errorf("resolveAreaNames(%v) = %q、期待 %q", c.in, got, c.want)
		}
	}
}

// アポストロフィの字形（’ と '）とアクセント（é と e）の違いだけなら、同じ地区と見なす。2 つの地区に当たるときは、当てずにそのまま渡す（Registry が断る）
func TestResolveAreaNamesIgnoresApostropheShapeAndAccents(t *testing.T) {
	areas := []store.Area{
		{ID: "z18-1-1", Name: "Rue de l’Oiseau Bleu"},
		{ID: "z18-1-2", Name: "Rue Charles Grégoire"},
		{ID: "z18-1-3", Name: "Rue françoise barré-sinoussi"},
		{ID: "z18-1-4", Name: "Rue Rene"},
		{ID: "z18-1-5", Name: "Rue René"},
		{ID: "z18-1-6", Name: "がわ通り"},
	}
	cases := []struct{ in, want string }{
		{"Rue de l'Oiseau Bleu", "z18-1-1"},
		{"rue de l‘oiseau bleu", "z18-1-1"},
		{"Rue Charles Gregoire", "z18-1-2"},
		{"Rue Charles Gre\u0301goire", "z18-1-2"}, // 分解した形の é
		{"Rue Francoise Barre-Sinoussi", "z18-1-3"},
		{"Rue Rene", "z18-1-4"}, // 書いたとおりの名前があれば、それだけ
		{"Rue René", "z18-1-5"},
		{"Rue Renè", "Rue Renè"},       // 違いを除くと 2 つの地区に当たる
		{"かわ通り", "かわ通り"},               // 日本語の濁点は、別の字のまま
		{"Rue Charles", "Rue Charles"}, // 名前の一部だけでは当てない
	}
	for _, c := range cases {
		if got := strings.Join(resolveAreaNames([]any{c.in}, areas), " "); got != c.want {
			t.Errorf("resolveAreaNames(%q) = %q、期待 %q", c.in, got, c.want)
		}
	}
}

func TestTheArgsOfEveryToolSurviveTheRoundTrip(t *testing.T) {
	// LLM の引数 → Args → JSON（tool_calls）。宣言した項目だけ・型どおりに残る
	raw := map[string]any{
		"area_ids": []any{"合成町"}, "ward": "中央区", "wards": []any{"東区", "西区"}, "cls": "uncertain", "with_panels": true, "limit": json.Number("7"), "candidate_id": "c-1-2-3",
	}
	args, ok := argsFromLLM(raw, newFakeData().areas)
	if !ok {
		t.Fatal("型が合わないと判定された")
	}
	want := `{"candidate_id":"c-1-2-3","area_ids":["` + a1 + `"],"ward":"中央区","wards":["東区","西区"],"cls":"uncertain","with_panels":true,"limit":7}`
	if got := jsonOf(t, args); got != want {
		t.Errorf("args = %s", got)
	}
}

// 偽の GeminiConfig の既定: キー以外が 0 でも、既定が入る。
func TestGeminiConfigDefaults(t *testing.T) {
	c, err := newGeminiClient(GeminiConfig{APIKey: config.Secret(testKey), Model: "gemini-3.5-flash-lite", BaseURL: "http://127.0.0.1:9/x/"}, nil)
	if err != nil {
		t.Fatal(err)
	}
	if c.endpoint != "http://127.0.0.1:9/x/gemini-3.5-flash-lite:generateContent" {
		t.Errorf("endpoint = %s", c.endpoint)
	}
}

// ---- 道具を選ばせる要求と、選んだ道具の読み取り ----

func TestGeminiChoosesOneToolInOneCall(t *testing.T) {
	step := reply(fcall("count_candidates", map[string]any{"cls": "confirmed_new", "wards": []any{}}), fcall("show_help", nil)) // 複数返っても、最初の 1 つだけ使う
	step["usageMetadata"] = map[string]any{"promptTokenCount": 1200, "candidatesTokenCount": 30, "thoughtsTokenCount": 5}
	f := newFakeGemini(t, okReplyStep(step))
	s, logs := geminiService(t, f, newFakeData())
	r := mustAsk(t, s, "新規出現の候補は何件ありますか？", user("こんにちは"), assistant("お答えできません。"))
	if got := jsonOf(t, r.ToolCalls); got != `[{"name":"count_candidates","args":{"cls":"confirmed_new"}}]` {
		t.Errorf("tool_calls = %s", got)
	}
	if c := r.Results[0].(CountResult); c.Total != 4 || r.Content != renderCount(c) {
		t.Errorf("content = %q", r.Content)
	}
	if logs.text() != "LLM の使用量: モデル="+testModel+" 入力=1200 出力=35" {
		t.Errorf("ログ = %s", logs.text())
	}
	req := f.reqs()[0]
	if f.count() != 1 || req.Method != "POST" || req.Path != "/v1beta/models/"+testModel+":generateContent" || req.RawQuery != "" ||
		req.Header.Get("x-goog-api-key") != testKey || strings.Contains(req.Raw, testKey) {
		t.Errorf("要求 = %s %s ?%s（%d 回）", req.Method, req.Path, req.RawQuery, f.count())
	}
	// 質問が最初のかたまり、これまでのやりとりが 2 つ目
	if got := jsonOf(t, req.Body["contents"]); got != `[{"parts":[{"text":"新規出現の候補は何件ありますか？"},{"text":"（会話の続き。下は、同じ会話のこれまでのやりとりです。古い順）\n質問: こんにちは\n返答: お答えできません。\n"}],"role":"user"}]` {
		t.Errorf("contents = %s", got)
	}
	if got := jsonOf(t, req.Body["toolConfig"]); got != `{"functionCallingConfig":{"mode":"ANY"}}` {
		t.Errorf("toolConfig = %s", got)
	}
	if got := jsonOf(t, req.Body["systemInstruction"]); got != jsonOf(t, map[string]any{"parts": []any{map[string]any{"text": Instructions(newFakeData().areas, store.Run{})}}}) {
		t.Errorf("指示文が違う: %s", got)
	}
}

func TestGeminiGetsTheSharedToolsInItsOwnDialect(t *testing.T) {
	decls := map[string]map[string]any{}
	for _, d := range functionDeclarations(DefaultRegistry(0).Definitions()) {
		dm := d.(map[string]any)
		decls[dm["name"].(string)] = dm
	}
	for _, name := range []string{"get_accuracy", "show_help"} {
		if _, ok := decls[name]["parameters"]; ok {
			t.Errorf("%s: 引数の無いツールに parameters がある（Gemini は空の properties の OBJECT を 400 にする）", name)
		}
	}
	p := generic(t, jsonOf(t, decls["list_candidates"]["parameters"])).(map[string]any)
	if p["type"] != "OBJECT" || jsonOf(t, p["required"]) != `["area_ids","wards","cls","with_panels","limit"]` {
		t.Errorf("list_candidates = %s", jsonOf(t, p))
	}
	props := p["properties"].(map[string]any)
	for name, want := range map[string]string{"area_ids": "ARRAY", "wards": "ARRAY", "cls": "STRING", "with_panels": "BOOLEAN", "limit": "INTEGER"} {
		if got := props[name].(map[string]any)["type"]; got != want {
			t.Errorf("%s の型 = %v、期待 %s", name, got, want)
		}
	}
	got := toGeminiSchema(map[string]any{"type": "object", "properties": map[string]any{"a": map[string]any{"type": "string", "pattern": "x", "format": "uri"}}})
	if jsonOf(t, got) != `{"properties":{"a":{"type":"STRING"}},"type":"OBJECT"}` {
		t.Errorf("知らない項目 = %s", jsonOf(t, got))
	}
}

// 道具を選ばず、文だけを返したとき: その文は使わず、断る
func TestGeminiTextWithoutAToolIsNeverUsed(t *testing.T) {
	f := newFakeGemini(t, say("たぶん百件くらいです。"))
	s, _ := geminiService(t, f, newFakeData())
	if r := mustAsk(t, s, "件数は？"); r.Content != msgChitchat || r.ToolCalls[0].Name != "refuse" {
		t.Errorf("返答 = %s", jsonOf(t, r))
	}
}
