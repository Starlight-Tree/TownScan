import type { ReactNode } from 'react';
import type { Provenance } from '../../lib/api-types';

/**
 * 回答の本文（answerText）が、カードの中の文をすでに含んでいるか。含んでいれば、カードのほうは同じ文を出さない
 * （同じ文が本文とカードで 2 回出ないように。API の返答文は、お断りの理由や写真の説明を、そのまま本文にも入れる）
 */
export function saidInAnswer(answerText: string | undefined, text: string): boolean {
  const t = text.trim();
  return t !== '' && typeof answerText === 'string' && answerText.includes(t);
}

export function SyntheticChip({ kind }: { kind: string }) {
  return kind === 'synthetic' ? <span className="pill pill--warn pill--inline">合成データ</span> : null;
}

/**
 * 結果のカードの外枠と見出し（題と、合成データの印）。plain は枠を付けない。quiet は見出しを読み上げ用だけにする。
 * heading を渡さなければ、見出しは結果の題
 */
export function CardFrame({
  result,
  heading,
  plain = false,
  quiet = false,
  children,
}: {
  result: { title: string; provenance: Provenance };
  heading?: ReactNode;
  plain?: boolean;
  quiet?: boolean;
  children: ReactNode;
}) {
  return (
    <section className={plain ? 'result-card result-card--plain' : 'result-card'} aria-label={result.title}>
      <header className={quiet ? 'result-card__head result-card__head--quiet' : 'result-card__head'}>
        <h3 className={quiet ? 'visually-hidden' : 'result-card__title'}>{heading ?? result.title}</h3>
        <SyntheticChip kind={result.provenance.run_kind} />
      </header>
      {children}
    </section>
  );
}
