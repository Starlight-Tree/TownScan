import type { AreaSummary, CandidateClass, ClassCounts } from '../../lib/api-types';
import { CLASS_ORDER } from '../../lib/classes';

// 地区の集計（API の /api/areas の counts）を、グラフ・集計の帯（分類のチェックボックスを含む）で同じ式で足すための補助。
// 数字は API の値を足すだけで、ここでは推測も補完もしない。

export type ClassSums = Record<CandidateClass, number>;

/** 3 分類のすべてが表示対象か（絞り込みが「分類については全部」か） */
export function allClassesShown(classes: ReadonlySet<CandidateClass>): boolean {
  return CLASS_ORDER.every((c) => classes.has(c));
}

/** 太陽光パネルを調べた解析結果か（地区の一覧に、パネルの数があるか）。調べていないことと、0 棟を分ける */
export function panelsExamined(areas: readonly AreaSummary[]): boolean {
  return areas.length > 0 && areas.every((a) => a.panels !== undefined);
}

/** 地区の候補の件数。withPanels なら、パネルがある候補だけの件数（調べていない解析結果では undefined） */
export function countsOf(area: AreaSummary, withPanels = false): ClassCounts | undefined {
  return withPanels ? area.panels?.candidates : area.counts;
}

/** 表示対象の分類の件数だけを足す */
export function sumShown(byClass: ClassSums, classes: ReadonlySet<CandidateClass>): number {
  let sum = 0;
  for (const c of CLASS_ORDER) if (classes.has(c)) sum += byClass[c];
  return sum;
}

export interface ScopeSums {
  /**
   * 対象の地区がすべて見つかったか。見つからないとき（地区の一覧が未着・条件が一覧に無い地区）は、数字を出さない。
   * 複数の地区（区など）の条件では、一部だけ見つかった和を「その区の件数」と見せないよう、すべて見つかったときだけ true にする
   */
  found: boolean;
  byClass: ClassSums;
  /** API の total を足した値（全分類） */
  total: number;
}

/** 件数を足す地区の範囲。'' か null なら全地区、文字列ならその 1 地区、集合ならそれらの地区（区など、複数の地区） */
export type AreaScope = string | ReadonlySet<string> | null;

/** areaScope が空（'' か null）なら全地区、そうでなければ、その地区（の集合）だけの件数を足す。withPanels なら、パネルがある候補だけの件数（調べていなければ found は false） */
export function sumCounts(areas: readonly AreaSummary[], areaScope: AreaScope, withPanels = false): ScopeSums {
  const wanted: ReadonlySet<string> | null =
    areaScope === null || areaScope === '' ? null : typeof areaScope === 'string' ? new Set([areaScope]) : areaScope;
  const byClass: ClassSums = { confirmed_new: 0, existing_omission: 0, uncertain: 0 };
  let total = 0;
  const seen = new Set<string>();
  for (const a of areas) {
    const counts = countsOf(a, withPanels);
    if (!counts || (wanted && !wanted.has(a.id))) continue;
    seen.add(a.id);
    for (const c of CLASS_ORDER) byClass[c] += counts[c] ?? 0;
    total += counts.total ?? 0;
  }
  const found = wanted ? wanted.size > 0 && seen.size === wanted.size : seen.size > 0;
  return { found, byClass, total };
}

export interface AreaRow {
  area: AreaSummary;
  byClass: ClassSums;
  /** 行の合計。全分類を表示しているときは API の total、一部だけのときは、表示する分類の件数の和 */
  total: number;
  /** 棒の長さの基になる、表示する分類の件数の和 */
  stack: number;
}

type TotalRow = Pick<AreaRow, 'area' | 'total'>;

/** 合計の多い順（同数は地区名、それも同じなら id） */
const byTotal = (a: TotalRow, b: TotalRow) => b.total - a.total || a.area.name.localeCompare(b.area.name, 'ja') || a.area.id.localeCompare(b.area.id);

/** 地区ごとの、パネルを見つけた建物の数（候補でない建物も入る）。多い順 */
export function buildPanelRows(areas: readonly AreaSummary[]): TotalRow[] {
  return areas.map((area) => ({ area, total: area.panels?.buildings ?? 0 })).sort(byTotal);
}

/** 地区ごとの行。合計の多い順。withPanels なら、パネルがある候補だけの件数 */
export function buildRows(areas: readonly AreaSummary[], classes: ReadonlySet<CandidateClass>, withPanels = false): AreaRow[] {
  const whole = allClassesShown(classes);
  return areas
    .map((area) => {
      const counts = countsOf(area, withPanels);
      const byClass: ClassSums = {
        confirmed_new: counts?.confirmed_new ?? 0,
        existing_omission: counts?.existing_omission ?? 0,
        uncertain: counts?.uncertain ?? 0,
      };
      const stack = sumShown(byClass, classes);
      return { area, byClass, total: whole ? (counts?.total ?? stack) : stack, stack };
    })
    .sort(byTotal);
}
