import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AreaSummary, CandidateFeature, PanelFeature } from '../../lib/api-types';
import { ApiError } from '../../lib/api';
import { ALL_FILTER } from '../../lib/result-view';
import { areas as oldAreas, panelAreas, panelFeatures, panelShapes } from '../../tests/fixtures';
import { MapPanel } from './MapPanel';

// 太陽光パネル（「パネルがある候補だけ」と「パネルの枠」）。Leaflet 本体は LeafletMap.test.tsx で確かめ、ここでは、地図へ渡す物と、地図の外の表示を見る
const api = vi.hoisted(() => ({ getCandidates: vi.fn(), getPanelsGeoJson: vi.fn() }));
vi.mock('../../lib/api', async (importOriginal) => ({ ...(await importOriginal<typeof import('../../lib/api')>()), ...api }));
vi.mock('./LeafletMap', () => ({
  default: (p: { features: CandidateFeature[]; panels?: PanelFeature[]; onZoom: (z: number) => void }) => (
    <div data-testid="leaflet" className="leaflet-host" data-count={p.features.length} data-panels={p.panels?.length ?? 0}>
      {[15, 17].map((z) => (
        <button key={z} type="button" onClick={() => p.onZoom(z)}>
          ズーム（{z}）
        </button>
      ))}
    </div>
  ),
}));

type Props = ComponentProps<typeof MapPanel>;
const setup = async (over: Partial<Props> = {}, areas: AreaSummary[] = panelAreas) => {
  render(
    <MapPanel
      areas={areas}
      areasState={{ status: 'ready', data: areas }}
      candidatesState={{ status: 'ready', data: panelFeatures }}
      reloadCandidates={vi.fn()}
      reloadAreas={vi.fn()}
      focus={null}
      selectedId={null}
      highlightIds={new Set()}
      onSelect={vi.fn()}
      onOpen={vi.fn()}
      onClearHighlight={vi.fn()}
      {...over}
    />,
  );
  await screen.findByTestId('leaflet'); // 地図は、遅れて読み込む
  await act(async () => {}); // パネルの形の読み込み
};

const map = () => screen.getByTestId('leaflet');
const frames = () => screen.queryByRole('checkbox', { name: 'パネルの枠' });
const zoom = (z: 15 | 17) => userEvent.click(screen.getByRole('button', { name: `ズーム（${z}）` }));
const band = () => document.querySelector('.map-status')!;
const KEY = '水色の枠は、モデルが見つけたパネルです（見まちがいや見落としがありえます）。';
const MARKS = '候補は印で表示しています。拡大すると建物の形が見えます。';
const MARKS_WITH_PANELS = '候補は印で表示しています。拡大すると建物の形とパネルの枠が見えます。';

beforeEach(() => {
  api.getCandidates.mockReset().mockResolvedValue({ total: 0, items: [] });
  api.getPanelsGeoJson.mockReset().mockResolvedValue(panelShapes);
});

describe('パネルの枠（地図のツールバー）', () => {
  it('「解析した地区の枠」の次に、既定で付けて出す。付いているあいだ、パネルの形を地図へ渡す', async () => {
    await setup();
    expect(screen.getAllByRole('checkbox').slice(0, 2)).toEqual([screen.getByRole('checkbox', { name: '解析した地区の枠' }), frames()]);
    expect(frames()).toBeChecked();
    expect(map()).toHaveAttribute('data-panels', '4');
    await userEvent.click(frames()!);
    expect(map()).toHaveAttribute('data-panels', '0');
  });

  it('枠の説明は、描いているときだけ（拡大していて、付いていて、2014 年の写真でない）。印だけの段では、拡大すると枠も見えると言う', async () => {
    await setup();
    await zoom(15);
    expect(band()).not.toHaveTextContent('水色の枠');
    expect(band()).toHaveTextContent(MARKS_WITH_PANELS);
    await userEvent.click(frames()!);
    expect(band()).toHaveTextContent(MARKS);
    await userEvent.click(frames()!);
    await zoom(17);
    expect(band()).toHaveTextContent(KEY);
    await userEvent.click(frames()!);
    expect(band()).not.toHaveTextContent('水色の枠');
    await userEvent.click(frames()!);
    await userEvent.click(screen.getByRole('button', { name: '標準地図' }));
    expect(band()).toHaveTextContent(KEY);
  });

  it('2014 年の写真では描かず、チェックを無効にして、理由を言う。2024 年へ戻すと、また描く', async () => {
    await setup();
    await zoom(17);
    await userEvent.click(screen.getByRole('button', { name: '2014 年の写真' }));
    expect(map()).toHaveAttribute('data-panels', '0');
    expect(frames()).toBeDisabled();
    expect(band()).toHaveTextContent('パネルは 2024 年の写真だけで調べています。');
    expect(band()).not.toHaveTextContent('水色の枠');
    await zoom(15);
    expect(band()).toHaveTextContent(MARKS);
    await userEvent.click(screen.getByRole('button', { name: '2024 年の写真' }));
    expect(frames()).toBeEnabled();
    expect(map()).toHaveAttribute('data-panels', '4');
    expect(band()).not.toHaveTextContent('だけで調べています');
  });

  it('読み込みに失敗しても、地図と候補はそのまま。帯に 1 文だけ出す（role=status）', async () => {
    api.getPanelsGeoJson.mockRejectedValue(new ApiError('DB に接続できません。', 503, 'db_down'));
    await setup();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('パネルの枠を読み込めませんでした（DB に接続できません。）。'));
    expect(band()).toContainElement(screen.getByRole('status'));
    expect(map()).toHaveAttribute('data-count', '5');
    expect(map()).toHaveAttribute('data-panels', '0');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    await zoom(17);
    expect(band()).not.toHaveTextContent('水色の枠');
  });

  it('0 棟なら、枠の説明は出さない', async () => {
    api.getPanelsGeoJson.mockResolvedValue({ type: 'FeatureCollection', features: [] });
    await setup();
    await zoom(17);
    expect(frames()).toBeInTheDocument();
    expect(band()).not.toHaveTextContent('水色の枠');
  });

  it('回答の中の図では、読み込まず、描かない', async () => {
    await setup({ inline: true });
    expect(api.getPanelsGeoJson).not.toHaveBeenCalled();
    expect(map()).toHaveAttribute('data-panels', '0');
    expect(frames()).toBeNull();
    await zoom(15);
    expect(band()).toHaveTextContent(MARKS);
  });

  it('調べていない解析結果では、チェックを出さず、読み込まない。今までと同じ画面', async () => {
    await setup({}, oldAreas);
    await zoom(15);
    expect(band()).toHaveTextContent(MARKS);
    expect(screen.queryByRole('checkbox', { name: /パネル/ })).toBeNull();
    expect(api.getPanelsGeoJson).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: '2014 年の写真' }));
    expect(document.body).not.toHaveTextContent('パネル');
  });
});

describe('パネルがある候補だけ（地図）', () => {
  const withPanels = { ...ALL_FILTER, withPanels: true as const };

  it('has_panel の候補だけを地図へ渡し、一覧も with_panels で読む。地区の選択の件数も、その数', async () => {
    await setup({ filter: withPanels });
    expect(map()).toHaveAttribute('data-count', '3');
    expect(screen.getByRole('option', { name: /テスト地区 01/ })).toHaveTextContent('2 件');
    await userEvent.click(screen.getByText('候補を一覧で見る（面積の大きい順）'));
    await waitFor(() => expect(api.getCandidates).toHaveBeenCalledWith(expect.objectContaining({ area_id: null, with_panels: true }), expect.anything()));
  });

  it('地区を選んでも、条件を保つ', async () => {
    const onFilterChange = vi.fn();
    await setup({ filter: withPanels, onFilterChange });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '地区' }), 'z18-2-2');
    expect(onFilterChange).toHaveBeenLastCalledWith({ ...withPanels, areaId: 'z18-2-2' });
  });

  it('回答の中の図では、絞っていることを言う', async () => {
    await setup({ filter: withPanels, inline: true });
    expect(map()).toHaveAttribute('data-count', '3');
    expect(band()).toHaveTextContent('一部の候補に絞って表示しています。');
  });

  it('has_panel の無い候補データ（調べていない解析結果）では、条件に合わない 0 件でなく、調べていないと言う', async () => {
    const old = panelFeatures.map((f) => ({ ...f, properties: { ...f.properties, has_panel: undefined } }));
    await setup({ filter: withPanels, candidatesState: { status: 'ready', data: old } }, oldAreas);
    expect(map()).toHaveAttribute('data-count', '0');
    expect(band()).toHaveTextContent('この解析結果では、太陽光パネルを調べていません。');
    expect(band()).not.toHaveTextContent('条件に合う候補がありません');
  });
});
