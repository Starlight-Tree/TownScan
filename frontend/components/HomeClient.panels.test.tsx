import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AreaSummary, CandidateFeature, ToolResult } from '../lib/api-types';
import { areas as oldAreas, compare, count, countWithPanels, jsonResponse, panelAreas, panelCount, panelFeatures, panelShapes } from '../tests/fixtures';
import { HomeClient } from './HomeClient';

// 太陽光パネルの回答から、地図・グラフ・一覧・写真へ、条件と件数が引き継がれるかを、本物の部品をつないで確かめる（Leaflet だけ差し替え）
vi.mock('./map/LeafletMap', () => ({
  default: (p: { features: CandidateFeature[] }) => <div data-testid="leaflet" className="leaflet-host" data-ids={p.features.map((f) => f.properties.id).join(',')} />,
}));

const fetchMock = vi.fn<typeof fetch>();

function route(results: ToolResult[], areas: AreaSummary[]) {
  fetchMock.mockImplementation(async (input) => {
    const url = new URL(String(input), 'http://x');
    if (url.pathname === '/api/areas') return jsonResponse(areas);
    if (url.pathname === '/api/candidates.geojson') return jsonResponse({ type: 'FeatureCollection', features: panelFeatures });
    if (url.pathname === '/api/panels.geojson') return jsonResponse(panelShapes);
    if (url.pathname === '/api/candidates') {
      const items = panelFeatures.map((f) => f.properties).filter((p) => url.searchParams.get('with_panels') !== 'true' || p.has_panel);
      return jsonResponse({ total: items.length, items });
    }
    if (url.pathname === '/api/chat') return jsonResponse({ message: { role: 'assistant', content: '回答です。', results, tool_calls: [] } });
    return jsonResponse({ error: { code: 'not_found', message: 'テストに無いパス' } }, 404);
  });
}

async function ask(results: ToolResult[], areas: AreaSummary[] = panelAreas) {
  route(results, areas);
  render(<HomeClient />);
  await act(async () => {});
  await userEvent.type(screen.getByRole('textbox', { name: '質問を入力' }), '質問です{Enter}');
  await screen.findByText('回答です。');
}

const expanded = () => within(document.querySelector<HTMLElement>('.expanded-view')!);
const PANEL_IDS = 'c-1-2-1,c-1-2-3,c-2-2-1';
const ALL_IDS = panelFeatures.map((f) => f.properties.id).join(',');
const CANDIDATES = '地区ごとの件数';
const BUILDINGS = '地区ごとの、パネルを見つけた建物の数';
const box = () => expanded().getByRole('checkbox', { name: /パネルがある候補だけ/ });
const mapIds = () => expanded().getByTestId('leaflet').getAttribute('data-ids');
/** 拡大ビューのグラフの題を、上から順に */
const chartTitles = () => [...document.querySelectorAll('.expanded-view .area-chart__title')].map((h) => h.textContent);
const chartOf = (title: string) => [...document.querySelectorAll<HTMLElement>('.expanded-view .area-chart')].find((s) => s.querySelector('h2')!.textContent === title)!;
const totals = (root: HTMLElement) => [...root.querySelectorAll('.area-chart__total strong')].map((e) => Number(e.textContent));
const sum = (ns: number[]) => ns.reduce((a, b) => a + b, 0);
/** 選んでいない画面の中身は隠れている（押せない・読み上げに出ない）ので、タブで切り替える */
const openTab = (name: string) => userEvent.click(screen.getByRole('tab', { name }));
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe('「パネルがある候補だけ」の引き継ぎ', () => {
  it('件数の回答 → 写真のカード・地図・集計の帯・一覧・グラフが、どれも 3 件。「条件を解除」で、どれも 5 件に戻る', async () => {
    await ask([countWithPanels]);
    expect(document.querySelectorAll('.photo-card')).toHaveLength(3);
    await press('地図で見る');
    await waitFor(() => expect(mapIds()).toBe(PANEL_IDS));
    expect(box()).toBeChecked();
    expect(expanded().getByRole('group', { name: '件数の集計' })).toHaveTextContent('全 5 件のうち、表示中 3 件');
    await userEvent.click(expanded().getByText('候補を一覧で見る（面積の大きい順）'));
    expect(await expanded().findByText('全 3 件中 3 件を表示')).toBeInTheDocument();
    expect(sum(totals(chartOf(CANDIDATES)))).toBe(3);

    await userEvent.click(expanded().getByRole('button', { name: '条件を解除' }));
    expect(box()).not.toBeChecked();
    expect(mapIds()).toBe(ALL_IDS);
    expect(await expanded().findByText('全 5 件中 5 件を表示')).toBeInTheDocument();
    expect(sum(totals(chartOf(CANDIDATES)))).toBe(5);
  });

  it('比較の回答も、回答の中のグラフと拡大ビューに条件が写る。回答の中の図は、候補のグラフだけ', async () => {
    await ask([{ ...compare, filter: { with_panels: true, scope: '全地区' } }]);
    const figure = await screen.findByRole('region', { name: 'グラフ' });
    await waitFor(() => expect(totals(figure)).toEqual([2, 1]));
    expect(figure).not.toHaveTextContent(BUILDINGS);
    await userEvent.click(within(figure).getByRole('button', { name: 'グラフを拡大ビューで開く' }));
    expect(totals(chartOf(CANDIDATES))).toEqual([2, 1]);
    await openTab('地図');
    expect(box()).toBeChecked();
  });
});

describe('グラフの画面の、候補とパネルの 2 つのグラフ', () => {
  it('ふつうの回答では、候補が上、パネルが下', async () => {
    await ask([{ ...count, total: 3, filter: { cls: 'confirmed_new' } }]);
    await press('グラフで見る');
    expect(chartTitles()).toEqual([CANDIDATES, BUILDINGS]);
  });

  it('パネルについての回答では、パネルが上。絞り込みを替えても、入れ替わらない', async () => {
    await ask([countWithPanels]);
    await press('グラフで見る');
    expect(chartTitles()).toEqual([BUILDINGS, CANDIDATES]);
    await openTab('地図');
    await userEvent.click(box());
    expect(box()).not.toBeChecked();
    await openTab('グラフ');
    await userEvent.click(within(chartOf(BUILDINGS)).getByRole('button', { name: /テスト地区 01/ }));
    expect(chartTitles()).toEqual([BUILDINGS, CANDIDATES]);
    // 行の絞り込みは、もう 1 つのグラフ・地図と共通
    expect(within(chartOf(CANDIDATES)).getByRole('button', { name: /テスト地区 01/ })).toHaveAttribute('aria-pressed', 'true');
    await openTab('地図');
    await waitFor(() => expect(mapIds()).toBe('c-1-2-1,c-1-2-2,c-1-2-3'));
  });

  it('調べていない解析結果では、候補のグラフだけ', async () => {
    await ask([{ ...count, total: 0 }], oldAreas);
    await press('グラフで見る');
    expect(chartTitles()).toEqual([CANDIDATES]);
  });
});

describe('パネルの数の回答（panel_count）から開く地図とグラフ', () => {
  const inArea: ToolResult = { ...panelCount, total: 2, photos: [panelCount.photos[0]!], filter: { area_id: 'z18-1-2', scope: 'テスト地区 01' } };

  it('「地図で見る」「グラフで見る」を出し、地区の条件だけを引き継ぐ（パネルがある候補だけ、にはしない）', async () => {
    await ask([inArea]);
    expect(within(screen.getByRole('group', { name: '表示を切り替える' })).getAllByRole('button').map((b) => b.textContent)).toEqual(['地図で見る', 'グラフで見る']);
    await press('地図で見る');
    await waitFor(() => expect(mapIds()).toBe('c-1-2-1,c-1-2-2,c-1-2-3'));
    expect(box()).not.toBeChecked();
    expect(expanded().getByRole('combobox', { name: '地区' })).toHaveValue('z18-1-2');
    await openTab('グラフ');
    expect(chartTitles()).toEqual([BUILDINGS, CANDIDATES]);
    expect(within(chartOf(BUILDINGS)).getByRole('button', { name: /テスト地区 01/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('地図とグラフにパネルを出せないとき（地区の一覧に panels が無い API）は、切り替えを出さない', async () => {
    await ask([inArea], oldAreas);
    expect(screen.queryByRole('group', { name: '表示を切り替える' })).not.toBeInTheDocument();
  });
});
