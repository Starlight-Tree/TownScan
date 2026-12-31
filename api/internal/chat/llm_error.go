package chat

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
)

// 実 LLM（Claude・Gemini）の窓口が共通で使うもの: 失敗の種類（LLMError）と分類、リダイレクトを追わない HTTP クライアント、JSON の読み方。
// エラー・ログ・応答には、失敗の種類・HTTP の状態・相手が返した理由の定数だけを持たせる。

// 失敗の種類（LLMError.Kind）。Python の LlmUnavailable.kind と同じ語。
const (
	kindServer       = "server"       // HTTP 5xx
	kindTimeout      = "timeout"      // 待ちの上限・要求全体の期限
	kindNetwork      = "network"      // 接続できない・途中で切れた
	kindDeadline     = "deadline"     // 要求の期限を使い切った（新しい呼び出しを始めなかった）
	kindAuth         = "auth"         // 401・403（キーが無効・API が有効でない）
	kindRateLimit    = "rate_limit"   // 429
	kindNotFound     = "not_found"    // 404（モデル名の誤り）
	kindBadRequest   = "bad_request"  // 400（Google は、無効なキーにも 400 を返すことがある）
	kindHTTPError    = "http_error"   // そのほかの HTTP 状態（リダイレクトを含む）
	kindInvalidJSON  = "invalid_json" // 本文が JSON のオブジェクトでない
	kindTooLarge     = "too_large"    // 本文が上限（2 MiB）を超えた
	kindNoMessages   = "no_messages"
	kindBlocked      = "blocked"
	kindNoCandidates = "no_candidates"
	kindEmptyContent = "empty_content"
	kindBadFunction  = "invalid_function_call"
)

// 理由の定数（INVALID_ARGUMENT・API_KEY_INVALID など。"/" でつなぐ）。この形の文字列だけ、ログに出す
var enumRE = regexp.MustCompile(`^[A-Z][A-Z0-9_]{2,60}(?:/[A-Z][A-Z0-9_]{2,60})*$`)

// LLMError は、実 LLM が使えないとき。失敗の種類（Kind）・HTTP の状態（Status。無ければ 0）・Google が返した理由の定数（Reason。無ければ ""）だけを持つ。
// 原因のエラー・URL・キー・応答の本文は、持たない（ログ・エラーの表示に混ざらないように）。API は 502（llm_unavailable）にする。
type LLMError struct {
	Kind   string
	Status int
	Reason string
}

func newLLMError(kind string, status int, reason string) *LLMError {
	if !enumRE.MatchString(reason) {
		reason = ""
	}
	return &LLMError{Kind: kind, Status: status, Reason: reason}
}

func (e *LLMError) Error() string { return "LLM が使えません（" + e.Kind + "）" }

// LogFields は、ログに出す 3 つの値（Python と同じ「種別=… HTTP=… 理由=…」。無いものは None）。
func (e *LLMError) LogFields() (kind, status, reason string) {
	status, reason = "None", "None"
	if e.Status != 0 {
		status = fmt.Sprint(e.Status)
	}
	if e.Reason != "" {
		reason = e.Reason
	}
	return e.Kind, status, reason
}

// NewHTTPClient は、リダイレクトを追わない HTTP クライアント。追うと、キーのヘッダーを別のホストへ送ってしまう恐れがある
// （3xx は、そのまま「http_error」の失敗になる）。待ちの上限は、呼び出しごとの context で付ける。環境のプロキシ設定は、標準のとおり使う（Python の urllib と同じ）。
func NewHTTPClient() *http.Client {
	tr := http.DefaultTransport.(*http.Transport).Clone()
	return &http.Client{
		Transport:     tr,
		CheckRedirect: noRedirect,
	}
}

func noRedirect(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }

// TransportFailure は、通信のエラーを、失敗の種類にする。クライアントが切ったとき（親の ctx の取り消し）は、そのエラー。
func TransportFailure(parent context.Context, err error) error {
	if errors.Is(parent.Err(), context.Canceled) {
		return context.Canceled
	}
	var ne net.Error
	if errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &ne) && ne.Timeout()) {
		return newLLMError(kindTimeout, 0, "")
	}
	return newLLMError(kindNetwork, 0, "")
}

// StatusFailure は、HTTP の失敗（2xx 以外）を、失敗の種類にする。reason は、相手が返した理由の定数（定数の形でなければ、残さない）。
func StatusFailure(status int, reason string) *LLMError {
	kind := kindHTTPError
	switch {
	case status == 401 || status == 403:
		kind = kindAuth
	case status == 429:
		kind = kindRateLimit
	case status == 404:
		kind = kindNotFound
	case status == 400:
		kind = kindBadRequest
	case status >= 500:
		kind = kindServer
	}
	return newLLMError(kind, status, reason)
}

// decodeObject は、JSON のオブジェクト 1 つ（後ろに余分な文字が無い）を読む。数は json.Number のまま（書き戻しても、桁が変わらない）。
func decodeObject(raw []byte) (map[string]any, bool) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		return nil, false
	}
	if _, err := dec.Token(); err != io.EOF {
		return nil, false
	}
	obj, ok := v.(map[string]any)
	return obj, ok
}
