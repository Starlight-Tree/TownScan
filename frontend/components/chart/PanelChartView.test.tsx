import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { AreaSummary, CandidateClass } from '../../lib/api-types';
import { ALL_FILTER, type MapFilter } from '../../lib/result-view';
import { areas as oldAreas, panelAreas } from '../../tests/fixtures';
import { PanelChartView } from './PanelChartView';

const area = (id: string, name: string, buildings: number): AreaSummary => ({ ...panelAreas[0]!, id, name, panels: { ...panelAreas[0]!.panels!, buildings } });
const areas = [area('a', 'アサヒ地区', 1), area('b', 'ノース地区', 3), area('c', 'イースト地区', 1), area('d', 'ゼロ地区', 0)];

function setup(filter: MapFilter = ALL_FILTER, list: AreaSummary[] = areas) {
  const onFilterChange = vi.fn();
  return { onFilterChange, ...render(<PanelChartView areas={list} filter={filter} onFilterChange={onFilterChange} />) };
}
const chart = () => screen.getByRole('region', { name: '地区ごとの、パネルを見つけた建物の数' });
const rows = () => within(within(chart()).getByRole('list')).getAllByRole('button');

describe('グラフ（地区ごとの、パネルを見つけた建物の数）', () => {
  it('多い順（同数は地区名の順）に、1 色の棒と「棟」で並べる。0 棟の地区は 1 行にまとめる', () => {
    setup();
    expect(rows().map((r) => r.getAttribute('aria-label'))).toEqual(['ノース地区（中央区）、3 棟', 'アサヒ地区（中央区）、1 棟', 'イースト地区（中央区）、1 棟']);
    expect(rows().map((r) => r.querySelector('.area-chart__total')?.textContent)).toEqual(['3 棟', '1 棟', '1 棟']);
    expect(rows().map((r) => Math.round(parseFloat(r.querySelector<HTMLElement>('.area-chart__seg--panel')!.style.width)))).toEqual([100, 33, 33]);
    expect(chart()).toHaveTextContent('0 棟の地区（1） ゼロ地区');
  });

  it('候補でない建物も入ること・正しさを測っていないこと・合計と境の数え方を言う。分類の凡例と「表で見る」は無い', () => {
    setup();
    expect(chart()).toHaveTextContent(
      'モデルが 2024 年の写真でパネルを見つけた建物です。候補でない、前からある建物も入ります。見まちがいや見落としがありえます（検出の正しさは測っていません）。',
    );
    expect(chart()).toHaveTextContent('合計 5 棟。区画の境で切れた建物は、両方の区画で数えています。');
    expect(within(chart()).queryByRole('group')).not.toBeInTheDocument();
    expect(within(chart()).queryByText('表で見る')).not.toBeInTheDocument();
  });

  it('行を押すと、その地区に絞り、もう一度押すと戻す。分類・パネルの条件は保つ', async () => {
    const filter: MapFilter = { areaId: '', classes: new Set<CandidateClass>(['uncertain']), withPanels: true };
    const { onFilterChange, unmount } = setup(filter);
    await userEvent.click(rows()[1]!);
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...filter, areaId: 'a' });
    unmount();
    const on = setup({ ...filter, areaId: 'a' });
    expect(rows()[1]).toHaveAttribute('aria-pressed', 'true');
    // 1 つの地区を選んでも、行は減らさない（候補のグラフと同じ）
    expect(rows()).toHaveLength(3);
    await userEvent.click(rows()[1]!);
    expect(on.onFilterChange).toHaveBeenLastCalledWith(filter);
  });

  it('分類・「パネルがある候補だけ」の条件では、数は変わらない（建物の数で、候補の数ではない）', () => {
    setup({ areaId: '', classes: new Set<CandidateClass>(['uncertain']), withPanels: true });
    expect(chart()).toHaveTextContent('合計 5 棟。');
  });

  it('複数の地区の条件なら、その地区の行だけ。対象の名前を出し、合計もその和。行を押すと、その 1 地区に絞り直す', async () => {
    const { onFilterChange } = setup({ ...ALL_FILTER, areaIds: ['b', 'd'], scope: '中央区' });
    expect(rows()).toHaveLength(1);
    expect(chart()).toHaveTextContent('対象: 中央区');
    expect(chart()).toHaveTextContent('合計 3 棟。');
    await userEvent.click(rows()[0]!);
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...ALL_FILTER, areaId: 'b' });
  });

  it('どの地区も 0 棟なら、行を並べず、見つけていないと言う', () => {
    setup(ALL_FILTER, [area('a', 'アサヒ地区', 0)]);
    expect(within(chart()).queryByRole('list')).not.toBeInTheDocument();
    expect(chart()).toHaveTextContent('モデルがパネルを見つけた建物は、どの地区にもありません。');
  });

  it('調べていない解析結果・地区の一覧が空のときは、何も出さない', () => {
    expect(setup(ALL_FILTER, oldAreas).container).toBeEmptyDOMElement();
    expect(setup(ALL_FILTER, []).container).toBeEmptyDOMElement();
  });
});
