import type { MetricsResponse } from './api-types';

/**
 * 別のデータ（FOTBCD の test と val の場所）で測った参考値。このアプリの 12 地区で測った値ではない（ADR 0015・0016）。
 * アプリの分類は、写真の端に接する建物も数えるので、主な値ではなく、端の除外だけを外した併記 with_edge が当たる（仕様 §5）。
 * 最後の列だけは、同じ場所を、アプリと同じ IGN の配信タイルで測った値。
 */
export interface MeasuredOn {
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

const ALL = '3 つの県の全体';
const DEP_92 = '県 92（このアプリの地区がある県）';
const DEP_92_IGN = '県 92（アプリと同じ IGN の写真）';

/**
 * **調整に使っていないデータの値**（test。1 回だけ測った。plan の F4。モデルの学習・検証と重なる 12 組は、測る前に外した）。
 * 出どころは data/fr/eval_test.json の overall と by_dep.92、最後の列は data/fr/eval_test_ign92.json（どちらも Git には入れない）。
 */
export const TEST_COLUMNS: readonly MeasuredOn[] = [
  { label: ALL, f1: 0.793, matched: 723, references: 1091, candidates: 930 },
  { label: DEP_92, f1: 0.829, matched: 13, references: 41, candidates: 58 },
  { label: DEP_92_IGN, f1: 0.807, matched: 13, references: 41, candidates: 67 },
];

/**
 * **調整に使ったデータの値**（val。倍率と閾値もここで選んだ）。
 * 出どころは、仕様 §6.1 の比較の出力 data/fr/compare_val.json の models.flair_lowres.objects、最後の列は data/fr/eval_ign92.json（plan の F3c）の by_dep.92。
 */
export const VALIDATION_COLUMNS: readonly MeasuredOn[] = [
  { label: ALL, f1: 0.794, matched: 665, references: 1078, candidates: 845 },
  { label: DEP_92, f1: 0.855, matched: 26, references: 68, candidates: 67 },
  { label: DEP_92_IGN, f1: 0.825, matched: 27, references: 68, candidates: 80 },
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
