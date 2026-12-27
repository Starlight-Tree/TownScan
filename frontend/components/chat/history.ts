import type { ChatRequestMessage } from '../../lib/api-types';
import type { ChatEntry } from './types';

// 1 件の文字数は API の上限（api/internal/chat/normalize.go の MaxMessageChars）。超えると 422 になり、以後の質問も同じ履歴で失敗し続ける。
// 件数は画面の上限（API の上限は 500 件。api/internal/handlers/chat.go の maxChatMessages）
export const MAX_CONTENT_LENGTH = 2000;
export const MAX_MESSAGES = 40;

// サーバーは文字数を Unicode のコードポイントで数える。JS の length より多く数えることは無いので、コードポイントで切る
function clip(text: string): string {
  const chars = Array.from(text);
  return chars.length > MAX_CONTENT_LENGTH ? chars.slice(0, MAX_CONTENT_LENGTH).join('') : text;
}

// 写真の回答の本文には、どの候補かが書かれていない。続きの「それを地図で」がその 1 棟を指せるように、送る分にだけ ID を添える（画面の本文は変えない）
function contentOf(entry: ChatEntry): string {
  const photo = entry.results?.find((r) => r.type === 'detection_image');
  return photo ? `${entry.content}（候補 ${photo.candidate_id}）` : entry.content;
}

/**
 * 画面の会話から、API へ送る messages を作る。
 * - 送信に失敗した発言（failed）は、サーバーに届いていないので含めない
 * - 上限の件数に収まるよう古い方から落とす。落とした結果が assistant から始まらないよう、先頭は user にそろえる
 */
export function buildRequestMessages(entries: readonly ChatEntry[], text: string): ChatRequestMessage[] {
  const past = entries.filter((e) => !e.failed).map<ChatRequestMessage>((e) => ({ role: e.role, content: clip(contentOf(e)) }));
  const recent = past.slice(-(MAX_MESSAGES - 1));
  const firstUser = recent.findIndex((m) => m.role === 'user');
  return [...(firstUser < 0 ? [] : recent.slice(firstUser)), { role: 'user', content: clip(text) }];
}
