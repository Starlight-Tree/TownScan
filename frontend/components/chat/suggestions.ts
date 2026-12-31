/** 答えられる質問の例 */
export const IN_SCOPE_SUGGESTIONS = [
  '候補は何件ありますか？',
  '建て替えの候補は何件ありますか？',
  '地区ごとの候補数を比べて',
  '面積の大きい候補を一覧にして',
  'いちばん大きい候補の写真を見せて',
  '太陽光パネルのある建物は何棟？',
  'このアプリの精度は？',
];

/** 範囲外の質問の例。押すと、断って理由を返す（最初の画面で「断る」ことも見せる） */
export const OUT_OF_SCOPE_SUGGESTIONS = ['渋谷の新築は？'];

export const SUGGESTIONS = [...IN_SCOPE_SUGGESTIONS, ...OUT_OF_SCOPE_SUGGESTIONS];
