import type { MetricsResponse } from './api-types';

/**
 * 別のデータ（FOTBCD の val）で測った参考値。このアプリの写真で測った値ではなく、**調整に使ったデータの値**（ADR 0015・0016）。
 * 出どころは、仕様 §6.1 の比較の出力 data/fr/compare_val.json（Git には入れない）の models.flair_lowres.objects の with_edge（端の除外だけを外した併記）。
 * アプリの分類は、写真の端に接する建物も数えるので、主な値ではなく、この併記が当たる（仕様 §5）。
 */
interface MeasuredOn {
  label: string;
  /** 後の写真の、建物の抽出の物体単位 F1 */
  f1: number;
  /** 対応した新築の数と、正解の新築の数・「前の写真では未検出」の候補の数 */
  matched: number;
  references: number;
  candidates: number;
}

/** 測ったモデルと設定。倍率は、アプリの数え方（比較の出力の 1.0 が、アプリの 2.0。ADR 0016） */
const MEASURED = { model: 'IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet', scale: 2, threshold: 0.6 };

export const VALIDATION_COLUMNS: readonly MeasuredOn[] = [
  { label: '3 つの県の全体', f1: 0.794, matched: 665, references: 1078, candidates: 845 },
  { label: '県 92（このアプリの地区がある県）', f1: 0.855, matched: 26, references: 68, candidates: 67 },
];

/** 参考値を並べてよい解析結果か。モデルと固定の設定が、測ったものとそろって一致するときだけ（別の設定の値を、その解析結果の値に見せない） */
export function hasValidationReference(m: MetricsResponse): boolean {
  return (
    m.provenance?.model === MEASURED.model &&
    m.provenance.run_kind !== 'synthetic' &&
    m.chosen?.selected_by === 'fixed' &&
    m.chosen.scale === MEASURED.scale &&
    m.chosen.threshold === MEASURED.threshold
  );
}
