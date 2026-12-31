'use client';

import type { ToolResult } from '../../lib/api-types';
import { ErrorBoundary } from '../ErrorBoundary';
import {
  AccuracyCard,
  CompareCard,
  CountCard,
  DetectionImageCard,
  MapFocusCard,
  RefusalCard,
  TableCard,
  UnknownResultCard,
} from './cards';
import { PanelCountCard } from './PanelCountCard';
import type { ResultActions } from './types';

function renderResult(result: ToolResult, actions: ResultActions, answerText: string | undefined, staleRun: boolean, chipOnly: boolean) {
  switch (result.type) {
    case 'count':
      return <CountCard result={result} actions={actions} staleRun={staleRun} />;
    case 'table':
      return <TableCard result={result} actions={actions} staleRun={staleRun} />;
    case 'compare':
      return <CompareCard result={result} answerText={answerText} staleRun={staleRun} />;
    case 'map_focus':
      return <MapFocusCard result={result} actions={actions} staleRun={staleRun} chipOnly={chipOnly} />;
    case 'detection_image':
      return <DetectionImageCard result={result} actions={actions} answerText={answerText} staleRun={staleRun} />;
    case 'accuracy':
      return <AccuracyCard result={result} />;
    case 'panel_count':
      return <PanelCountCard result={result} staleRun={staleRun} />;
    case 'refusal':
      return <RefusalCard result={result} actions={actions} answerText={answerText} />;
    default: {
      // 型を足して上の switch に足し忘れると、ここで never にならずコンパイルが通らない。
      // 実行時には、API が新しい型を返しても画面を壊さず「表示できない」と出す。
      const unexpected: never = result;
      return <UnknownResultCard raw={unexpected} />;
    }
  }
}

/**
 * answerText は、このカードを含む回答の本文。カードの中の文（お断りの理由・写真の説明・比較の最も多い地区）が本文にすでにあれば、カードでは出さない
 * （同じ文が 2 回並ばないように）。渡さなければ、カードは自分の文をすべて出す。
 * staleRun は、開き直した会話の回答が、いまとは別の解析結果に基づくとき（仕様 §7.1.5）: 拡大ビューへ進むボタン（地図の表示の「地図で見る」・件数と一覧の写真）を押せなくし、
 * 検出画像は写真も、押すボタンも出さない。件数・一覧・パネルの数のカードも、写真を読み込まない。カードの数字・文は、保存された値のまま読める。質問の例のボタン（ask）は、新しい質問を送るだけなので、そのまま使える。
 * chipOnly は地図の表示だけに効く: カードの代わりに、合成データの印だけを出す
 */
export function ResultCard({
  result,
  actions,
  answerText,
  staleRun = false,
  chipOnly = false,
}: {
  result: ToolResult;
  actions: ResultActions;
  answerText?: string;
  staleRun?: boolean;
  chipOnly?: boolean;
}) {
  if (!result || typeof result !== 'object' || typeof (result as { type?: unknown }).type !== 'string') {
    return <UnknownResultCard raw={result} reason="結果の形が正しくありません。" />;
  }
  return (
    <ErrorBoundary
      fallback={(error) => <UnknownResultCard raw={result} reason={`表示中にエラーが起きました（${error.message}）。`} />}
    >
      {renderResult(result, actions, answerText, staleRun, chipOnly)}
    </ErrorBoundary>
  );
}
