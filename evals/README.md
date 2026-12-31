# チャットの評価

質問ごとに、期待したツールが呼ばれるかを測ります（[docs/plan.md](../docs/plan.md) の P4 の出口条件）。質問と期待は [chat_tool_cases.json](chat_tool_cases.json)、実行するのは [run_chat_tools.py](run_chat_tools.py) です。

- 判定するのは、呼んだツールの名前（1 回だけ）と、結果の絞り込み（範囲・分類・パネルがある候補だけか）か、断りの理由と話題（`topic`。文をコードが決める断り）です。**返答の本文の良し悪しは測りません。**
- 会話の設問（`id` が `talk-` で始まり、`turns` に質問を並べたもの）は、続けて聞く質問を測ります。画面と同じく、それまでの質問と実際の返答を付けて、順に送ります。どれか 1 問でも期待と違えば、その会話は不合格です。
- LLM が一時的に応答できないとき（502）は、同じ質問を 2 回まで送り直します。それでも届かない設問は、「測れず」と出します。モデルの間違いではないので、`--only` で流し直します。
- 会話の中の写真と地図は、出た地区や対象の名前（`shows`）と、前の返答と同じ候補か（`same_candidate`）も判定します。
- 地区の名前は実データ（パリ南西の近郊の 12 地区）のものです。名前は解析結果を読み込むと決まるので、地区を取り直したら質問も直します。送り先の API は、実データを読み込んだ手元の DB を読みます（`scripts/evals.sh` が一時的に立てます。下の「実行」）。
- ログインせずに送るので、会話は保存されません。

## 実行

```bash
python3 evals/run_chat_tools.py   # 何も送らず、件数だけを出す
scripts/evals.sh                  # Claude に送る（有料の実 API。先に件数と回数を示して承認を得る）
```

評価は、いつも Claude で流します（[ADR 0022](../docs/decisions/0022-claude-chat-model.md)）。`scripts/evals.sh` は、手元の DB を読む API を一時的に立て、終わったら消します。鍵は、環境変数 `ANTHROPIC_API_KEY` か、端末の非表示の入力欄から受け取り、保存しません。

1 問につき 1 回の呼び出しです（再試行があれば増えます）。返答の本文を読むときは `--show-replies` を付けます。動いている手元の API（Gemini の無料キー）に送るときは `python3 evals/run_chat_tools.py --run --real` です（間隔は 7 秒）。

評価の道具そのものの確認には、模擬モデルを使います（Claude Code の内部の検証だけ）。模擬モデルの結果は、実 LLM の成績ではありません。

```bash
scripts/with-mock-llm.sh python3 evals/run_chat_tools.py --run --base http://127.0.0.1:8510
```

模擬になるのは `compose.yaml` の api（8510）だけです。開発コンテナの API（8500）は実 LLM のままです。秘密を Infisical に置いているときは、`TOWNSCAN_INFISICAL_PROJECT_ID` を設定して流します。
