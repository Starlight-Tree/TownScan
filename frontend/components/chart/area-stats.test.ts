import { describe, expect, it } from 'vitest';
import type { AreaSummary, CandidateClass } from '../../lib/api-types';
import { panelAreas } from '../../tests/fixtures';
import { allClassesShown, buildPanelRows, buildRows, panelsExamined, sumCounts, sumShown } from './area-stats';

function area(id: string, name: string, counts: [number, number, number], total?: number): AreaSummary {
  const [confirmed_new, existing_omission, uncertain] = counts;
  return {
    id,
    name,
    ward: '中央区',
    bbox: [130.7, 32.8, 130.701, 32.801],
    centroid: [130.7005, 32.8005],
    counts: { confirmed_new, existing_omission, uncertain, total: total ?? confirmed_new + existing_omission + uncertain },
  };
}

const ALL = new Set<CandidateClass>(['confirmed_new', 'existing_omission', 'uncertain']);
// 中央（「2014 年も検出」）は、実際のデータと同じく 0
const areas = [area('a', 'イースト地区', [8, 0, 2]), area('b', 'アサヒ地区', [4, 0, 6]), area('c', 'ノース地区', [5, 0, 4]), area('d', 'ゼロ地区', [0, 0, 0])];

describe('地区の集計の補助', () => {
  it('sumCounts: 全地区、または 1 地区だけの件数を、API の値のまま足す', () => {
    const all = sumCounts(areas, '');
    expect(all.found).toBe(true);
    expect(all.byClass).toEqual({ confirmed_new: 17, existing_omission: 0, uncertain: 12 });
    expect(all.total).toBe(29);
    const one = sumCounts(areas, 'c');
    expect(one.byClass).toEqual({ confirmed_new: 5, existing_omission: 0, uncertain: 4 });
    expect(one.total).toBe(9);
  });

  it('sumCounts: 一覧に無い地区・地区が 0 件のときは、found が false（数字を作らない）', () => {
    expect(sumCounts(areas, 'zzz').found).toBe(false);
    expect(sumCounts(areas, 'zzz').total).toBe(0);
    expect(sumCounts([], '').found).toBe(false);
  });

  it('allClassesShown / sumShown', () => {
    expect(allClassesShown(ALL)).toBe(true);
    expect(allClassesShown(new Set<CandidateClass>(['uncertain']))).toBe(false);
    expect(allClassesShown(new Set())).toBe(false);
    const by = { confirmed_new: 5, existing_omission: 0, uncertain: 4 };
    expect(sumShown(by, ALL)).toBe(9);
    expect(sumShown(by, new Set<CandidateClass>(['confirmed_new', 'uncertain']))).toBe(9);
    expect(sumShown(by, new Set<CandidateClass>(['uncertain']))).toBe(4);
    expect(sumShown(by, new Set())).toBe(0);
  });

  it('buildRows: 合計の多い順。同数は地区名の順（かな）。0 件の地区も残す', () => {
    expect(buildRows(areas, ALL).map((r) => [r.area.name, r.total])).toEqual([
      ['アサヒ地区', 10],
      ['イースト地区', 10],
      ['ノース地区', 9],
      ['ゼロ地区', 0],
    ]);
  });

  it('buildRows: 分類の一部だけのときは、その分類の件数で並べ、合計もその和', () => {
    const rows = buildRows(areas, new Set<CandidateClass>(['uncertain']));
    expect(rows.map((r) => [r.area.name, r.total])).toEqual([
      ['アサヒ地区', 6],
      ['ノース地区', 4],
      ['イースト地区', 2],
      ['ゼロ地区', 0],
    ]);
  });

  it('buildRows: 全分類を表示しているとき、合計は API の total をそのまま使う（分類の和と違っても作り替えない）', () => {
    const odd = [area('x', 'ずれ地区', [1, 0, 1], 7)];
    expect(buildRows(odd, ALL)[0]!.total).toBe(7);
    expect(buildRows(odd, ALL)[0]!.stack).toBe(2);
    expect(buildRows(odd, new Set<CandidateClass>(['uncertain']))[0]!.total).toBe(1);
  });
});

describe('複数の地区（区など）の件数', () => {
  it('sumCounts: 地区の集合を渡すと、その地区だけを足す（API の値のまま）。全地区・1 地区の足し方と食い違わない', () => {
    const two = sumCounts(areas, new Set(['a', 'c']));
    expect(two.found).toBe(true);
    expect(two.byClass).toEqual({ confirmed_new: 13, existing_omission: 0, uncertain: 6 });
    expect(two.total).toBe(19);
    // 1 要素の集合・文字列・null / ''（全地区）は、これまでと同じ答え
    expect(sumCounts(areas, new Set(['c']))).toEqual(sumCounts(areas, 'c'));
    expect(sumCounts(areas, null)).toEqual(sumCounts(areas, ''));
    expect(sumCounts(areas, new Set(['a', 'b', 'c', 'd'])).total).toBe(sumCounts(areas, '').total);
  });

  it('sumCounts: 集合の地区が 1 つでも一覧に無ければ found は false（足りない和を、その区の件数として見せない）', () => {
    expect(sumCounts(areas, new Set(['a', 'zzz'])).found).toBe(false);
    expect(sumCounts(areas, new Set(['zzz', 'yyy'])).found).toBe(false);
    expect(sumCounts(areas, new Set<string>()).found).toBe(false);
    expect(sumCounts([], new Set(['a'])).found).toBe(false);
  });
});

describe('パネルがある候補だけの件数（withPanels）', () => {
  it('sumCounts・buildRows は、counts の代わりに panels.candidates を足す。付けなければ、今までどおり', () => {
    expect(sumCounts(panelAreas, '', true)).toEqual({ found: true, byClass: { confirmed_new: 2, existing_omission: 0, uncertain: 1 }, total: 3 });
    expect(sumCounts(panelAreas, 'z18-1-2', true).total).toBe(2);
    expect(sumCounts(panelAreas, '').total).toBe(5);
    expect(buildRows(panelAreas, ALL, true).map((r) => [r.area.id, r.total, r.stack])).toEqual([['z18-1-2', 2, 2], ['z18-2-2', 1, 1]]);
    expect(buildRows(panelAreas, new Set<CandidateClass>(['uncertain']), true).map((r) => r.total)).toEqual([1, 0]);
    expect(buildRows(panelAreas, ALL).map((r) => r.total)).toEqual([3, 2]);
  });

  it('buildPanelRows: パネルを見つけた建物の数（候補でない建物も入る）を、多い順に。同数は地区名の順', () => {
    const more = { ...panelAreas[1]!, id: 'z18-3-3', name: 'テスト地区 00', panels: { ...panelAreas[1]!.panels!, buildings: 3 } };
    expect(buildPanelRows([panelAreas[1]!, panelAreas[0]!, more]).map((r) => [r.area.name, r.total])).toEqual([
      ['テスト地区 00', 3],
      ['テスト地区 01', 2],
      ['テスト地区 02', 2],
    ]);
  });

  it('パネルを調べていない解析結果（panels が無い）では、found が false。0 件と読ませない。0 棟は「調べた」', () => {
    expect(sumCounts(areas, '', true).found).toBe(false);
    expect(panelsExamined(areas)).toBe(false);
    expect(panelsExamined([])).toBe(false);
    expect(panelsExamined(panelAreas)).toBe(true);
    const none = { buildings: 0, candidates: { confirmed_new: 0, existing_omission: 0, uncertain: 0, total: 0 } };
    const zero = areas.map((a) => ({ ...a, panels: none }));
    expect(panelsExamined(zero)).toBe(true);
    expect(sumCounts(zero, '', true)).toMatchObject({ found: true, total: 0 });
  });
});
