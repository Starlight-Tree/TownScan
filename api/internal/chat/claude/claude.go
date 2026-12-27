// Package claude は、Claude API に、質問に合う道具を選ばせる（ADR 0022。StoreChat の internal/chat/claude と同じ呼び方）。
// 指示文と道具の定義、選んだあとの実行は、親の chat にある。
package claude

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/anthropics/anthropic-sdk-go/v2"
	"github.com/anthropics/anthropic-sdk-go/v2/option"

	"townscan/api/internal/chat"
	"townscan/api/internal/config"
)

// baseURL は、接続先。環境変数（ANTHROPIC_BASE_URL）では変えられない（鍵を別の宛先へ送る設定を、環境に持たせない）。
const baseURL = "https://api.anthropic.com"

const (
	callTimeout = 20 * time.Second // 1 回の呼び出しの待ち。要求全体の期限は、親の ctx（chat.RequestDeadline）
	maxRetries  = 1
	maxTokens   = 4096 // 考えた分も含む上限
)

// Client は、Claude API に道具を選ばせる。鍵は SDK の中だけにある（String・ログ・エラーに出さない）。
type Client struct {
	client anthropic.Client
	model  string
}

// New は、key と model を使う。options は、テストが偽のサーバーへ向けるための口。
func New(key config.Secret, model string, options ...option.RequestOption) *Client {
	fixed := []option.RequestOption{
		option.WithAPIKey(key.Reveal()),
		option.WithBaseURL(baseURL),
		option.WithHTTPClient(chat.NewHTTPClient()), // リダイレクトを追わない（鍵のヘッダーを別のホストへ送らない）
		option.WithRequestTimeout(callTimeout),
		option.WithMaxRetries(maxRetries),
	}
	return &Client{client: anthropic.NewClient(append(fixed, options...)...), model: model}
}

// String・GoString は、モデル名だけ（鍵を含めない）。
func (c *Client) String() string   { return "claude.Client(model=" + c.model + ")" }
func (c *Client) GoString() string { return c.String() }

// Choose は、質問に合う道具を 1 つ選ばせる。会話のこれまでのやりとりは、質問のあとの別の文のかたまりで渡す。
func (c *Client) Choose(ctx context.Context, q chat.Question) (chat.Decision, chat.Tokens, error) {
	message := []anthropic.BetaContentBlockParamUnion{anthropic.NewBetaTextBlock(q.Text)}
	if q.Previous != "" {
		message = append(message, anthropic.NewBetaTextBlock(q.Previous))
	}
	params := anthropic.BetaMessageNewParams{
		Model:     c.model,
		MaxTokens: maxTokens,
		System:    []anthropic.BetaTextBlockParam{{Text: q.Instructions}},
		Messages:  []anthropic.BetaMessageParam{anthropic.NewBetaUserMessage(message...)},
		Tools:     tools(q.Tools),
		ToolChoice: anthropic.BetaToolChoiceUnionParam{OfAuto: &anthropic.BetaToolChoiceAutoParam{
			DisableParallelToolUse: anthropic.Bool(true),
		}},
		OutputConfig: anthropic.BetaOutputConfigParam{Effort: anthropic.BetaOutputConfigEffortLow}, // 振り分けだけなので、浅く考える
	}
	response, err := c.client.Beta.Messages.New(ctx, params)
	if err != nil {
		return chat.Decision{}, chat.Tokens{}, failure(ctx, err)
	}
	tokens := chat.Tokens{
		Model:  string(response.Model),
		Input:  int(response.Usage.InputTokens),
		Output: int(response.Usage.OutputTokens),
	}
	switch response.StopReason {
	case anthropic.BetaStopReasonRefusal: // 安全の判定で断られた
		return chat.Decision{Tool: "refuse", Input: json.RawMessage(`{"topic":"forbidden"}`)}, tokens, nil
	case anthropic.BetaStopReasonToolUse:
		for _, block := range response.Content {
			if use, ok := block.AsAny().(anthropic.BetaToolUseBlock); ok {
				return chat.Decision{Tool: use.Name, Input: json.RawMessage(use.JSON.Input.Raw())}, tokens, nil
			}
		}
	}
	return chat.Decision{}, tokens, nil // 道具を選ばなかった（途中で切れた呼び出しも使わない）
}

// failure は、SDK のエラーを *chat.LLMError にする。元のエラー（URL・応答の本文を含む）は持ち越さない。
func failure(ctx context.Context, err error) error {
	var api *anthropic.Error
	if errors.As(err, &api) {
		return chat.StatusFailure(api.StatusCode, strings.ToUpper(string(api.Type())))
	}
	return chat.TransportFailure(ctx, err)
}

// tools は、共通の道具の定義を、Claude API の型にする。引数は全部必須にして、書いた順に送る（chat.ToolDefinition.Required）。
func tools(definitions []chat.ToolDefinition) []anthropic.BetaToolUnionParam {
	converted := make([]anthropic.BetaToolUnionParam, len(definitions))
	for i, one := range definitions {
		converted[i] = anthropic.BetaToolUnionParam{OfTool: &anthropic.BetaToolParam{
			Name:        one.Name,
			Description: anthropic.String(one.Description),
			Strict:      anthropic.Bool(true),
			InputSchema: anthropic.BetaToolInputSchemaParam{
				Properties:  append(chat.Arguments{}, one.Arguments...),
				Required:    one.Required(),
				ExtraFields: map[string]any{"additionalProperties": false},
			},
		}}
	}
	return converted
}
