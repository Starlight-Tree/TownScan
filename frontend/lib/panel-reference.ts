import type { MetricsResponse } from './api-types';

/**
 * 太陽光パネルのモデルを、別のデータ（BDAPPV のテスト用の写真。IGN の分）で測った参考値。このアプリの写真で測った値ではない。
 * 出どころは、data/bdappv/eval_test.json（Git には入れない。仕様 §6.3）の overall.presence。写真 1 枚ごとに「パネルがあるか」を当てた値で、建物ごとの値ではない
 */
export const PANEL_REFERENCE = {
  /** 測った写真の数 */
  photos: 2593,
  /** パネルの有無の F1 */
  f1: 0.864,
  /** パネルがある写真と、そのうち「ある」と答えた写真 */
  withPanels: 1239,
  found: 1211,
  /** 「ある」と答えた写真 */
  answered: 1564,
  /** パネルが無い写真と、そのうち「ある」と答えた写真 */
  withoutPanels: 1354,
  falseAlarms: 353,
};

/** 測ったモデルと設定 */
const MEASURED = {
  model: 'gabrielkasmi/bdappv-models',
  model_revision: '06f6e5e82b4a0b46a484e71b7131f5400864fa24',
  core_threshold: 0.9,
  min_core_m2: 2,
};

/** 参考値を並べてよい解析結果か。モデル・版・設定が、測ったものとそろって一致し、合成データでないときだけ（別の設定の値を、その解析結果の値に見せない） */
export function hasPanelReference(m: MetricsResponse): boolean {
  return (
    m.provenance?.run_kind !== 'synthetic' &&
    m.panels?.model === MEASURED.model &&
    m.panels.model_revision === MEASURED.model_revision &&
    m.panels.core_threshold === MEASURED.core_threshold &&
    m.panels.min_core_m2 === MEASURED.min_core_m2
  );
}
