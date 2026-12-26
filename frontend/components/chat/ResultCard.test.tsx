import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { AccuracyResult, CandidateClass, CandidateFeature, CandidateReason, CompareResult, CountResult, PanelCountResult, TableResult, ToolResult } from '../../lib/api-types';
import { CandidateFeaturesContext } from '../../lib/candidates-context';
import { ALL_RESULTS, accuracy, compare, count, countWards, countWithPanels, detectionImage, mapFocus, panelCount, panelFeatures, refusal, table } from '../../tests/fixtures';
import { ResultCard } from './ResultCard';
import type { ResultActions } from './types';

function makeActions(): ResultActions {
  return { openCandidate: vi.fn(), focusMap: vi.fn(), ask: vi.fn() };
}

describe('結果カード: 型ごとの描画', () => {
  it('count: 写真を出せないときは、見出しに聞かれた数と地区、下に全体の数。根拠の箱・未判定の説明の行・大きな数字・内訳の棒は無い', () => {
    render(<ResultCard result={count} actions={makeActions()} />);
    const card = screen.getByRole('region', { name: count.title });
    expect(within(card).getByRole('heading')).toHaveTextContent('2014 年は未検出 33 件（全地区）');
    expect(within(card).getByText('候補は全部で 102 件')).toBeInTheDocument();
    expect(card.querySelector('.uncertain-note')).toBeNull();
    expect(card).not.toHaveClass('result-card--plain');
    expect(within(card).queryByRole('list')).not.toBeInTheDocument();
    expect(card.querySelector('.bar')).toBeNull();
    expect(within(card).queryByText('根拠を見る')).not.toBeInTheDocument();
    expect(card).not.toHaveTextContent(count.provenance.model);
  });

  it('count: 分類を絞らなければ、見出しは「候補」。分類ごとの内訳は出さない', () => {
    render(<ResultCard result={{ ...count, total: 102, overall: undefined, filter: {} }} actions={makeActions()} />);
    expect(screen.getByRole('heading')).toHaveTextContent('候補 102 件（全地区）');
    expect(document.body.textContent).not.toMatch(/未検出|も検出|未判定/);
    expect(screen.queryByText(/候補は全部で/)).not.toBeInTheDocument();
  });

  it('count: 未判定で絞った回答の全体の行は、未判定を重ねて言わない。全体の件数の無い保存済みの回答は、全体の行を出さない', () => {
    const { unmount } = render(<ResultCard result={{ ...count, total: 18, filter: { cls: 'uncertain' } }} actions={makeActions()} />);
    expect(screen.getByText('候補は全部で 102 件')).toBeInTheDocument();
    unmount();
    render(<ResultCard result={{ ...count, overall: undefined, breakdown: [count.breakdown[0]!] }} actions={makeActions()} />);
    expect(screen.queryByText(/候補は全部で/)).not.toBeInTheDocument();
    expect(screen.queryByText(/未判定/)).not.toBeInTheDocument();
  });

  describe('count: 候補の写真（地図と同じ候補データから作る）', () => {
    const feature = (n: number, cls: CandidateClass, area_m2: number, area_id = 'z18-1-2', reason?: CandidateReason): CandidateFeature => ({
      type: 'Feature',
      geometry: { type: 'Polygon', coordinates: [] },
      properties: { id: `c-9-9-${n}`, class: cls, area_m2, area_id, reason },
    });
    /** 2014 年は未検出 7 件（面積は番号の順ではない）と、ほかの分類 2 件 */
    const features = [
      ...[30, 70, 10, 60, 20, 50, 40].map((a, i) => feature(i + 1, 'confirmed_new', a)),
      feature(8, 'uncertain', 999),
      feature(9, 'existing_omission', 888, 'z18-2-2'),
    ];
    const seven: CountResult = { ...count, total: 7 };
    const show = (result: CountResult, props: { staleRun?: boolean; data?: CandidateFeature[] | null } = {}) => {
      const actions = makeActions();
      const rendered = render(
        <CandidateFeaturesContext.Provider value={props.data === undefined ? features : props.data}>
          <ResultCard result={result} actions={actions} staleRun={props.staleRun} />
        </CandidateFeaturesContext.Provider>,
      );
      return { actions, ...rendered };
    };
    const photoCards = () => [...document.querySelectorAll<HTMLElement>('.photo-card')];
    const ids = () => photoCards().map((c) => c.textContent!.match(/c-9-9-\d/)![0]);
    const headings = () => screen.queryAllByRole('heading', { level: 4 }).map((h) => h.textContent);

    it('面積の大きい順に 4 件。残りは、ボタンで開き、もう一度押すと戻る。分類で絞ったときは、分類の見出しもカードの分類も無い', async () => {
      show(seven);
      expect(ids()).toEqual(['c-9-9-2', 'c-9-9-4', 'c-9-9-6', 'c-9-9-7']);
      expect(headings()).toEqual([]);
      expect(document.querySelector('.photo-card__tag')).toBeNull();
      expect(screen.queryByRole('table')).not.toBeInTheDocument();
      const more = screen.getByRole('button', { name: '全 7 件を表示' });
      expect(more).toHaveAttribute('aria-expanded', 'false');
      await userEvent.click(more);
      expect(ids()).toEqual(['c-9-9-2', 'c-9-9-4', 'c-9-9-6', 'c-9-9-7', 'c-9-9-1', 'c-9-9-5', 'c-9-9-3']);
      await userEvent.click(screen.getByRole('button', { name: '先頭の 4 件だけ表示' }));
      expect(ids()).toHaveLength(4);
    });

    it('カードは 2014 年と 2024 年の写真・地区・面積を出す。候補 ID は、読み上げの名前と写真の説明にだけある', () => {
      show(seven);
      const card = photoCards()[0]!;
      expect(within(card).getAllByRole('img').map((i) => i.getAttribute('src'))).toEqual([
        expect.stringContaining('/candidates/c-9-9-2/image?year=2014'),
        expect.stringContaining('/candidates/c-9-9-2/image?year=2024'),
      ]);
      expect(card).toHaveTextContent('70 m²');
      const visible = card.cloneNode(true) as HTMLElement;
      visible.querySelectorAll('.visually-hidden').forEach((e) => e.remove());
      expect(visible.textContent).not.toContain('c-9-9-2');
    });

    it('写真を出すときは、カードの枠を外し、見出しは読み上げだけ。全体の数・内訳の行は出さない', () => {
      show({ ...seven, filter: { cls: 'confirmed_new' }, overall: { total: 9, uncertain: 1 } });
      const card = document.querySelector('.photo-card')!.closest('section') as HTMLElement;
      expect(card).toHaveClass('result-card--plain');
      expect(within(card).getByRole('heading', { level: 3 })).toHaveClass('visually-hidden');
      expect(within(card).getByRole('heading', { level: 3 })).toHaveTextContent('2014 年は未検出 7 件（全地区）');
      expect(card.querySelector('.count-context')).toBeNull();
      expect(screen.queryByText(/候補は全部で/)).not.toBeInTheDocument();
    });

    it('分類を絞らないときは、2014 年は未検出 → 要確認 → 端のため未判定 → 2014 年も検出の順（同じ中は面積の大きい順）。分類の見出しも、カードの分類の札も出さない', async () => {
      const mixed = [
        feature(1, 'existing_omission', 900, 'z18-1-2', 'present_2014'),
        feature(2, 'uncertain', 800, 'z18-1-2', 'edge'),
        feature(3, 'uncertain', 100, 'z18-1-2', 'ambiguous'),
        feature(4, 'confirmed_new', 10, 'z18-1-2', 'new_absent_2014'),
        feature(5, 'confirmed_new', 20, 'z18-1-2', 'new_absent_2014'),
      ];
      show({ ...count, total: 5, overall: undefined, filter: {} }, { data: mixed });
      expect(headings()).toEqual([]);
      await userEvent.click(screen.getByRole('button', { name: '全 5 件を表示' }));
      expect(ids()).toEqual(['c-9-9-5', 'c-9-9-4', 'c-9-9-3', 'c-9-9-2', 'c-9-9-1']);
      expect(headings()).toEqual([]);
      for (const card of photoCards()) expect(card.textContent).not.toMatch(/未検出|も検出|未判定|要確認/);
    });

    it('写真の下に出典の 1 行（根拠の箱と「詳細」の文字のリンクは無い）。写真を含むカードを押すと、その候補を開く', async () => {
      const { actions } = show(seven);
      expect(document.querySelector('.photo-grid')!.compareDocumentPosition(screen.getByText('出典：IGN')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(screen.queryByText('根拠を見る')).not.toBeInTheDocument();
      expect(screen.queryByText('詳細', { exact: true })).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: /詳細.*c-9-9-2/ }));
      expect(actions.openCandidate).toHaveBeenCalledWith('c-9-9-2');
    });

    it('地区の条件があれば、その地区のカードだけ。4 件以下なら、開くボタンは無い', () => {
      show({ ...count, total: 1, overall: undefined, filter: { area_id: 'z18-2-2' } });
      expect(ids()).toEqual(['c-9-9-9']);
      expect(headings()).toEqual([]);
      expect(screen.queryByRole('button', { name: /件を表示/ })).not.toBeInTheDocument();
    });

    it('パネルがある候補だけに絞った件数は、パネルがある候補のカードだけを並べる（分類の順 → 面積の大きい順）', () => {
      show(countWithPanels, { data: panelFeatures });
      expect(photoCards().map((c) => c.textContent!.match(/c-\d-\d-\d/)![0])).toEqual(['c-2-2-1', 'c-1-2-1', 'c-1-2-3']);
      expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('パネルがある候補 3 件（全地区）');
    });

    it('写真を出せないとき（0 件など）の見出しも「パネルがある候補」。分類があれば、分類も言う', () => {
      const { unmount } = show({ ...countWithPanels, total: 0 }, { data: panelFeatures });
      expect(document.querySelector('.photo-card')).toBeNull();
      expect(screen.getByRole('heading')).toHaveTextContent('パネルがある候補 0 件（全地区）');
      unmount();
      show({ ...countWithPanels, total: 1, filter: { with_panels: true, cls: 'uncertain' } }, { data: null });
      expect(screen.getByRole('heading')).toHaveTextContent('「未判定」でパネルがある候補 1 件（全地区）');
    });

    it('候補の数が結果の件数と合わないとき・別の解析結果の回答・候補データが無いときは、写真を出さない（件数の文は出る）', () => {
      for (const [result, props] of [[{ ...seven, total: 8 }, {}], [seven, { staleRun: true }], [seven, { data: null }]] as const) {
        const { unmount } = show(result, props);
        expect(document.querySelector('.photo-card')).toBeNull();
        expect(screen.queryByRole('img', { name: /写真の切り出し/ })).not.toBeInTheDocument();
        expect(screen.getByRole('heading')).toHaveTextContent('件（全地区）');
        unmount();
      }
    });
  });

  it('count: 「グラフで見る」「地図で見る」のボタンは無い（グラフ・地図そのものが、回答の中の図に出る）。カードは、拡大ビューを開く操作を持たない', () => {
    const actions = makeActions();
    for (const result of [count, countWards]) {
      const { unmount } = render(<ResultCard result={result} actions={actions} />);
      const card = screen.getByRole('region', { name: result.title });
      expect(within(card).queryByRole('button', { name: 'グラフで見る' })).not.toBeInTheDocument();
      expect(within(card).queryByRole('button', { name: '地図で見る' })).not.toBeInTheDocument();
      expect(within(card).queryByText('根拠を見る')).not.toBeInTheDocument();
      unmount();
    }
    expect(actions.focusMap).not.toHaveBeenCalled();
    expect(actions.openCandidate).not.toHaveBeenCalled();
  });

  it('count: 見出しの地区。複数の地区は API の scope をそのまま、scope が無ければ「N 地区」（「全地区」とは言わない）', () => {
    const { unmount } = render(<ResultCard result={countWards} actions={makeActions()} />);
    expect(screen.getByRole('heading')).toHaveTextContent('候補 14 件（中央区）');
    unmount();
    render(<ResultCard result={{ ...countWards, filter: { ...countWards.filter, scope: null } }} actions={makeActions()} />);
    expect(screen.getByRole('heading')).toHaveTextContent('候補 14 件（2 地区）');
  });

  it('compare: 「グラフで見る」のボタンは無い（グラフが、回答の中の図に出る）。比べる地区が無いときも、ボタンは出さない', () => {
    const { unmount } = render(<ResultCard result={compare} actions={makeActions()} />);
    expect(screen.queryByRole('button', { name: 'グラフで見る' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '地図で見る' })).not.toBeInTheDocument();
    unmount();
    render(<ResultCard result={{ ...compare, items: [] }} actions={makeActions()} />);
    expect(screen.getByText('比べる地区がありません。')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'グラフで見る' })).not.toBeInTheDocument();
  });

  it('「グラフで見る」ボタンは、どの型のカードにも無い。「地図で見る」は、地図の表示（map_focus）のカードだけ', () => {
    for (const result of ALL_RESULTS) {
      const { unmount } = render(<ResultCard result={result} actions={makeActions()} />);
      expect(screen.queryByRole('button', { name: 'グラフで見る' }), result.type).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: '地図で見る' }) !== null, result.type).toBe(result.type === 'map_focus');
      unmount();
    }
  });

  it('table: 候補の一覧は、API の順の写真カード。分類は添えず、「全 N 件中、上位 M 件」を出して、カードから詳細を開く', async () => {
    const actions = makeActions();
    render(<ResultCard result={table} actions={actions} />);
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(screen.getAllByRole('listitem').filter((li) => li.classList.contains('photo-card'))).toHaveLength(2);
    for (const card of document.querySelectorAll('.photo-card')) expect(card.textContent).not.toMatch(/未検出|も検出|未判定/);
    expect(screen.getByText('全 102 件中、上位 2 件')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /詳細.*c-1-2-1/ }));
    expect(actions.openCandidate).toHaveBeenCalledWith('c-1-2-1');
  });

  it('table: 行が無いときは空の表示', () => {
    render(<ResultCard result={{ ...table, rows: [], shown: 0, total: 0 }} actions={makeActions()} />);
    expect(screen.getByText('該当する行はありません。')).toBeInTheDocument();
  });

  describe('compare: 要点だけを言う（地区ごとの数字の表は出さない。全地区は、回答の中のグラフで読める）', () => {
    /** API の並びのまま、n 地区（件数は地区ごとに違う値） */
    const many = (n: number): CompareResult => ({
      ...compare,
      items: Array.from({ length: n }, (_, i) => ({
        area_id: `z18-${i + 1}-1`,
        name: `地区 ${String(i + 1).padStart(2, '0')}`,
        counts: { confirmed_new: n - i, existing_omission: i, uncertain: 1, total: n + 1 },
      })),
    });

    it('表は出さず、全地区の合計を結果の数字から言う（内訳は言わない）。最も多い地区は、グラフが出ない回答（別の解析結果）だけで言う', () => {
      render(<ResultCard result={compare} actions={makeActions()} />);
      expect(screen.queryByRole('table')).not.toBeInTheDocument();
      const card = screen.getByRole('region', { name: compare.title });
      // テスト地区 01 が合計 6 で最多。2 地区の合計は 10 件
      expect(card).toHaveTextContent('全 2 地区の合計は 10 件。');
      expect(card).not.toHaveTextContent('最も多い');
      expect(card.textContent).not.toMatch(/未検出|も検出|未判定/);
      cleanup();
      render(<ResultCard result={compare} actions={makeActions()} staleRun />);
      expect(screen.getByRole('region', { name: compare.title })).toHaveTextContent('候補が最も多いのはテスト地区 01で、6 件です。全 2 地区の合計は 10 件。');
    });

    it('別の解析結果の回答でも、本文がもう最も多い地区と件数を言っていれば、カードは合計だけ（同じことを 2 回言わない）', () => {
      const cardText = (answerText: string) => {
        render(<ResultCard result={compare} actions={makeActions()} answerText={answerText} staleRun />);
        const text = screen.getByRole('region', { name: compare.title }).textContent;
        cleanup();
        return text;
      };
      for (const said of ['候補が最も多いのは、テスト地区 01 の 6 件です。', 'テスト地区 01 が 6件で最も多く、次がテスト地区 02 の 4 件です。']) {
        expect(cardText(said), said).not.toContain('最も多い');
        expect(cardText(said), said).toContain('全 2 地区の合計は 10 件。');
      }
      // 本文が言っていなければ（固定の文に替わった・地区か件数が欠けている）、カードが言う
      for (const unsaid of ['結果は下のカードのとおりです。数字はカードに表示された値を見てください。', 'テスト地区 01 が最も多いです。', '最も多い地区で 6 件です。', 'テスト地区 01 は 16 件です。']) {
        expect(cardText(unsaid), unsaid).toContain('候補が最も多いのはテスト地区 01で、6 件です。');
      }
    });

    it('候補が 1 件も無い比較も、本文がそう言っていれば、カードは同じ文を出さない', () => {
      const none = { ...compare, items: compare.items.map((i) => ({ ...i, counts: { confirmed_new: 0, existing_omission: 0, uncertain: 0, total: 0 } })) };
      const { container } = render(<ResultCard result={none} actions={makeActions()} answerText="候補はありません。" />);
      expect(container).not.toHaveTextContent('どの地区にも');
      cleanup();
      render(<ResultCard result={none} actions={makeActions()} answerText="結果は下のカードのとおりです。" />);
      expect(screen.getByText('どの地区にも、候補はありません。')).toBeInTheDocument();
    });

    it('地区の数が多くても、カードの大きさは同じ（地区の行を並べない。「N 地区中 5 地区を表示」とは言わない）', () => {
      render(<ResultCard result={many(12)} actions={makeActions()} />);
      expect(screen.queryByRole('row')).not.toBeInTheDocument();
      expect(screen.queryByText(/地区中 5 地区を表示/)).not.toBeInTheDocument();
      expect(screen.getByText(/全 12 地区の合計は/)).toBeInTheDocument();
    });

    it('並びの基準の分類（filter.cls）があれば、その分類で最多を言う', () => {
      render(<ResultCard result={{ ...compare, filter: { cls: 'uncertain' } }} actions={makeActions()} staleRun />);
      expect(screen.getByRole('region', { name: compare.title })).toHaveTextContent('未判定の候補が最も多いのはテスト地区 02で、2 件です。');
    });

    it('比べる地区が無いときは、その旨だけ', () => {
      render(<ResultCard result={many(0)} actions={makeActions()} />);
      expect(screen.getByText('比べる地区がありません。')).toBeInTheDocument();
    });
  });

  it('map_focus: 「地図で見る」で範囲と候補 ID を渡す', async () => {
    const actions = makeActions();
    render(<ResultCard result={mapFocus} actions={actions} />);
    await userEvent.click(screen.getByRole('button', { name: '地図で見る' }));
    expect(actions.focusMap).toHaveBeenCalledWith({ bbox: mapFocus.bbox, candidateIds: mapFocus.candidate_ids });
  });

  it('map_focus: 1 文（「地図で、候補 N 件を目立たせて表示します」。候補が無い範囲だけの表示は「この範囲を」）と、「地図で見る」。常設の結果領域は無いので、「結果領域」「右」とは言わない', () => {
    render(<ResultCard result={mapFocus} actions={makeActions()} />);
    const card = screen.getByRole('region', { name: mapFocus.title });
    expect(card).toHaveTextContent('地図で、候補 3 件を目立たせて表示します。');
    expect(card).not.toHaveTextContent('結果領域');
    expect(card).not.toHaveTextContent('地図の右側');
    expect(within(card).getByRole('button', { name: '地図で見る' })).toBeInTheDocument();
    cleanup();
    render(<ResultCard result={{ ...mapFocus, candidate_ids: [] }} actions={makeActions()} />);
    expect(screen.getByRole('region', { name: mapFocus.title })).toHaveTextContent('地図で、この範囲を表示します。');
  });

  it('detection_image: 2014・2024 の 2 枚と出典。写真を押すと詳細を開く。分類の印は無い', async () => {
    const actions = makeActions();
    render(<ResultCard result={detectionImage} actions={actions} />);
    const imgs = screen.getAllByRole('img');
    expect(imgs).toHaveLength(2);
    expect(imgs[0]).toHaveAttribute('src', '/api/candidates/c-1-2-1/image?year=2014&size=512');
    expect(imgs[1]).toHaveAccessibleName(/2024 年の写真/);
    expect(screen.getByText('輪郭が候補の位置です。')).toBeInTheDocument();
    expect(screen.getByText('出典：IGN')).toBeInTheDocument();
    expect(document.querySelector('.class-badge')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: '詳細を開く（c-1-2-1）' }));
    expect(actions.openCandidate).toHaveBeenCalledWith('c-1-2-1');
    cleanup();
    // 別の解析結果の回答は、写真も、写真を押すボタンも、写真の出典も出さない
    render(<ResultCard result={detectionImage} actions={makeActions()} staleRun />);
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByText('出典：IGN')).not.toBeInTheDocument();
  });

  it('detection_image: 画像の取得に失敗しても、理由を文字で出す', () => {
    render(<ResultCard result={detectionImage} actions={makeActions()} />);
    const [first] = screen.getAllByRole('img');
    fireEvent.error(first!);
    expect(screen.getByRole('status')).toHaveTextContent('2014 年の写真を取得できませんでした');
  });

  it('accuracy: 値が null の指標は「未測定」', () => {
    render(<ResultCard result={accuracy} actions={makeActions()} />);
    expect(screen.getByText('0.617')).toBeInTheDocument();
    expect(screen.getByText('未測定')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /精度の画面/ })).toHaveAttribute('href', '/accuracy');
  });

  it('refusal: 理由の見出し・本文・提案（押すと質問として送る）', async () => {
    const actions = makeActions();
    render(<ResultCard result={refusal} actions={actions} />);
    expect(screen.getByRole('heading', { name: 'この質問は範囲外です' })).toBeInTheDocument();
    expect(screen.getByText(refusal.message)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'このアプリの精度は？' }));
    expect(actions.ask).toHaveBeenCalledWith('このアプリの精度は？');
  });

  it('refusal: 理由ごとに見出しが変わる', () => {
    const cases = [
      ['no_photo_period', 'この期間の写真がありません'],
      ['not_implemented', 'まだ実装していない機能です'],
      ['no_data', '該当するデータがありません'],
      ['not_examined', 'この解析結果では調べていません'],
    ] as const;
    for (const [reason, heading] of cases) {
      const { unmount } = render(<ResultCard result={{ ...refusal, reason }} actions={makeActions()} />);
      expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument();
      unmount();
    }
  });

  it('合成データの結果には「合成データ」の印が付く', () => {
    const synthetic: ToolResult = { ...count, provenance: { ...count.provenance, run_kind: 'synthetic' } };
    render(<ResultCard result={synthetic} actions={makeActions()} />);
    expect(screen.getAllByText('合成データ').length).toBeGreaterThan(0);
  });

  it('どの種類も、描画で例外を出さない', () => {
    for (const result of ALL_RESULTS) {
      const { container, unmount } = render(<ResultCard result={result} actions={makeActions()} />);
      expect(container.textContent).not.toContain('この結果は表示できません');
      unmount();
    }
  });
});

describe('結果カード: 想定外の入力', () => {
  it('未知の type は、画面を壊さず「表示できません」と中身を出す', async () => {
    const heatmap = { type: 'heatmap', title: '衛星の変化', cells: [1, 2, 3] } as unknown as ToolResult;
    render(<ResultCard result={heatmap} actions={makeActions()} />);
    const note = screen.getByRole('note', { name: '表示できない結果' });
    expect(note).toHaveTextContent('type: heatmap');
    await userEvent.click(within(note).getByText('受け取った内容'));
    expect(note).toHaveTextContent('"cells"');
  });

  it('type が無い・オブジェクトでない値も落ちない', () => {
    for (const bad of [null, 'text', 42, {}]) {
      const { unmount } = render(<ResultCard result={bad as unknown as ToolResult} actions={makeActions()} />);
      expect(screen.getByRole('note', { name: '表示できない結果' })).toBeInTheDocument();
      unmount();
    }
  });

  it('範囲が壊れた地図の表示も、代わりの表示になる（押すと地図が落ちる「地図で見る」を出さない）', () => {
    const broken = { ...mapFocus, bbox: undefined } as unknown as ToolResult;
    render(<ResultCard result={broken} actions={makeActions()} />);
    expect(screen.queryByRole('button', { name: '地図で見る' })).not.toBeInTheDocument();
    expect(screen.getByText(/結果の形が正しくありません/)).toBeInTheDocument();
  });

  it('既知の type でも中身が壊れていれば、そのカードだけ代わりの表示になる', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    const broken = { type: 'count', title: '壊れた件数', total: 1, provenance: count.provenance } as unknown as ToolResult;
    render(
      <>
        <ResultCard result={broken} actions={makeActions()} />
        <ResultCard result={refusal} actions={makeActions()} />
      </>,
    );
    expect(screen.getByRole('note', { name: '表示できない結果' })).toHaveTextContent('表示中にエラーが起きました');
    expect(screen.getByRole('heading', { name: 'この質問は範囲外です' })).toBeInTheDocument();
    expect(spy).toHaveBeenCalled();
  });
});

// ---- チャットの狭い幅（340px 前後）に収める表・分類の意味・精度・同じ文の重複 ----

/** backend の list_candidates が返す形そのまま（分類は表示名。候補 ID・地区・分類・面積の 4 列） */
describe('太陽光パネルを見つけた建物の数（panel_count）', () => {
  const photo = (n: number, buildings = 1) => ({ area_id: `z18-${n}-2`, name: `地区 ${n}`, buildings, url: `/api/areas/z18-${n}-2/panels/image?size=512` });
  const show = (change: Partial<PanelCountResult> = {}, staleRun = false) => {
    const actions = makeActions();
    return { actions, ...render(<ResultCard result={{ ...panelCount, ...change }} actions={actions} staleRun={staleRun} />) };
  };
  const cards = () => [...document.querySelectorAll<HTMLElement>('.photo-card')];

  it('2 区画以上: 区画ごとの写真のカード（名前と棟数）、枠の色の説明、参考の面積、出典。枠と見出しは見せない（見出しは読み上げだけ）', () => {
    show();
    const card = screen.getByRole('region', { name: panelCount.title });
    expect(card).toHaveClass('result-card--plain');
    expect(within(card).getByRole('heading', { name: panelCount.title })).toHaveClass('visually-hidden');
    expect(cards().map((c) => c.querySelector('button')!.textContent)).toEqual(['テスト地区 012 棟（写真を大きくする）', 'テスト地区 021 棟（写真を大きくする）']);
    const images = within(card).getAllByRole('img');
    expect(images.map((i) => i.getAttribute('src'))).toEqual(panelCount.photos.map((p) => p.url));
    expect(images[0]).toHaveAccessibleName('テスト地区 01の 2024 年の写真。パネルを見つけた建物 2 棟と、パネルの形に枠を描いています');
    expect(card).toHaveTextContent('パネルを見つけた建物モデルが見つけたパネル');
    expect(card).toHaveTextContent('パネルの面積は合わせて約 1,316 m²（参考値。正しさは未測定）');
    expect(card).toHaveTextContent('出典：IGN');
    // 数の内訳・境の注記は、本文（API が作る）が言う
    expect(card).not.toHaveTextContent('区画の境');
  });

  it('写真を押すと、その場で大きくなり、もう一度押すと戻る。質問は送らず、拡大ビューも開かない', async () => {
    const { actions } = show();
    const [first, second] = cards();
    const button = within(first!).getByRole('button');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect([first!.dataset.large, second!.dataset.large]).toEqual(['true', 'false']);
    await userEvent.click(button);
    expect([button.getAttribute('aria-expanded'), first!.dataset.large]).toEqual(['false', 'false']);
    for (const f of Object.values(actions)) expect(f).not.toHaveBeenCalled();
  });

  it('はじめは 6 区画まで。7 区画からは「全 N 区画を表示」で開く', async () => {
    const { unmount } = show({ photos: [1, 2, 3, 4, 5, 6].map((n) => photo(n)) });
    expect(cards()).toHaveLength(6);
    expect(screen.queryByRole('button', { name: /区画を表示/ })).not.toBeInTheDocument();
    unmount();
    show({ photos: [1, 2, 3, 4, 5, 6, 7].map((n) => photo(n)) });
    expect(cards()).toHaveLength(6);
    await userEvent.click(screen.getByRole('button', { name: '全 7 区画を表示' }));
    expect(cards()).toHaveLength(7);
    await userEvent.click(screen.getByRole('button', { name: '先頭の 6 区画だけ表示' }));
    expect(cards()).toHaveLength(6);
  });

  it('1 区画: 写真 1 枚だけ（押すボタンは無い）。0 棟なら、枠の説明と面積を出さず、出典だけ', () => {
    const { unmount } = show({ photos: [photo(1, 2)] });
    expect(screen.getAllByRole('img')).toHaveLength(1);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(document.querySelector('.area-photo--single')).not.toBeNull();
    expect(screen.getByText('モデルが見つけたパネル')).toBeInTheDocument();
    unmount();
    show({ total: 0, areas_with_panels: 0, panel_area_m2: 0, photos: [photo(1, 0)] });
    expect(screen.getByRole('img')).toHaveAccessibleName('地区 1の 2024 年の写真。パネルを見つけた建物は無いので、枠はありません');
    expect(document.querySelector('.area-notes')!.textContent).toBe('出典：IGN');
  });

  it('2 区画以上で 0 棟: 写真も説明も出さない（本文だけ）。合成データの印は残す', () => {
    const none = { total: 0, areas_with_panels: 0, panel_area_m2: 0, photos: [] };
    const { container, unmount } = show(none);
    expect(container).toBeEmptyDOMElement();
    unmount();
    show({ ...none, provenance: { ...panelCount.provenance, run_kind: 'synthetic' } });
    expect(screen.getByText('合成データ')).toBeInTheDocument();
  });

  it('別の解析結果の回答: 写真を読み込まず、理由を出す。区画の名前と棟数は読める', () => {
    const { unmount } = show({}, true);
    expect(screen.getByText('別の解析結果の写真は表示しません')).toBeInTheDocument();
    expect(document.querySelector('img')).toBeNull();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(cards().map((c) => c.textContent)).toEqual(['テスト地区 012 棟', 'テスト地区 021 棟']);
    expect(screen.queryByText('出典：IGN')).not.toBeInTheDocument();
    unmount();
    show({ photos: [photo(1, 2)] }, true);
    expect(document.querySelector('img')).toBeNull();
  });

  it('写真を取得できないときは、理由を文字で出す。写真の一覧が無い結果は、壊れた結果として出す', () => {
    const { unmount } = show({ photos: [photo(1)] });
    fireEvent.error(screen.getByRole('img'));
    expect(screen.getByRole('status')).toHaveTextContent('2024 年の写真を取得できませんでした');
    unmount();
    show({ photos: undefined });
    expect(screen.getByText('この結果は表示できません')).toBeInTheDocument();
  });
});

const realTable: TableResult = {
  ...table,
  title: '2014 年は未検出候補の一覧（全地区・面積の大きい順）',
  columns: [
    { key: 'id', label: '候補 ID' },
    { key: 'area', label: '地区' },
    { key: 'class', label: '分類' },
    { key: 'area_m2', label: '面積（m²）' },
  ],
  rows: [
    { id: 'c-226274-105752-9', area: '薄場一丁目', class: '2014 年は未検出', area_m2: 232.4 },
    { id: 'c-226266-105755-3', area: '本荘五丁目', class: '未判定', area_m2: 180 },
    { id: 'c-226258-105756-1', area: '本荘五丁目', class: '2014 年も検出', area_m2: 96.5 },
  ],
};

describe('結果カード: 候補の一覧と、使い方の表', () => {
  it('一覧: 地区と面積を出す（分類は添えない）。全件を返したときは「上位」の行を出さない', async () => {
    const actions = makeActions();
    render(<ResultCard result={{ ...realTable, total: 3, shown: 3 }} actions={actions} />);
    const cards = [...document.querySelectorAll<HTMLElement>('.photo-card')];
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveTextContent('薄場一丁目');
    expect(cards[0]).toHaveTextContent('232.4 m²');
    for (const card of cards) expect(card.textContent).not.toMatch(/未検出|も検出|未判定/);
    expect(screen.queryByText(/上位/)).not.toBeInTheDocument();
    await userEvent.click(within(cards[0]!).getByRole('button', { name: /詳細.*c-226274-105752-9/ }));
    expect(actions.openCandidate).toHaveBeenCalledWith('c-226274-105752-9');
  });

  it('一覧: 知らない分類の値でも、カードは出る（分類は添えない）', () => {
    const odd: TableResult = { ...realTable, rows: [{ id: 'c-1-2-1', area: '地区', class: 'まだ無い分類', area_m2: 1 }] };
    render(<ResultCard result={odd} actions={makeActions()} />);
    expect(screen.getByRole('button', { name: /詳細.*c-1-2-1/ })).toBeInTheDocument();
    expect(document.querySelector('.photo-card__tag')).toBeNull();
  });

  it('一覧: 別の解析結果の回答は、写真を読み込まず、詳細を開くボタンを押せない', () => {
    render(<ResultCard result={realTable} actions={makeActions()} staleRun />);
    expect(document.querySelector('img')).toBeNull();
    const buttons = screen.getAllByRole('button', { name: /詳細を開く（c-/ });
    expect(buttons).toHaveLength(3);
    for (const button of buttons) expect(button).toBeDisabled();
    expect(screen.queryByText('出典：IGN')).not.toBeInTheDocument();
  });

  it('一覧: 「詳細」のボタンが無い表（候補 ID の無い行）は、列をそのまま出す', () => {
    const plain: TableResult = {
      ...table,
      columns: [
        { key: 'id', label: '項目' },
        { key: 'note', label: '説明' },
      ],
      rows: [{ id: '件数', note: '候補の数を聞けます' }],
    };
    render(<ResultCard result={plain} actions={makeActions()} />);
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['項目', '説明']);
    expect(screen.queryByRole('button', { name: /詳細/ })).not.toBeInTheDocument();
  });

  it('使い方の表は、チャット用の表のクラスと、横にスクロールできる枠（フォーカスできる）に入る', () => {
    const help: TableResult = { ...table, title: '聞き方の例', columns: [{ key: 'example', label: '質問の例' }], rows: [{ example: '候補は何件ありますか？' }], total: 1, shown: 1 };
    render(<ResultCard result={help} actions={makeActions()} />);
    const region = screen.getByRole('region', { name: '聞き方の例（横にスクロールできます）' });
    expect(region).toHaveAttribute('tabindex', '0');
    expect(region.querySelector('table')).toHaveClass('data-table--chat');
    expect(region.parentElement).toHaveClass('table-scroll-wrap');
  });
});

describe('結果カード: 分類の説明', () => {
  const note = '未判定: 2014 年の写真で検出したとも、していないとも言い切れないもの（要確認）です。';

  it('どの型のカードにも、分類の説明の行・「分類の意味」の折りたたみ・「根拠を見る」は無い', () => {
    for (const result of [compare, count, realTable, detectionImage, accuracy]) {
      const { unmount } = render(<ResultCard result={result} actions={makeActions()} />);
      expect(screen.queryByText(note)).not.toBeInTheDocument();
      expect(screen.queryByText('分類の意味')).not.toBeInTheDocument();
      expect(screen.queryByText('根拠を見る'), result.type).not.toBeInTheDocument();
      unmount();
    }
  });

  it('候補の一覧は枠を重ねない。詳細のボタンが無い表（使い方の表）は、枠を残す', () => {
    const listed = render(<ResultCard result={realTable} actions={makeActions()} />);
    expect(screen.getByRole('region', { name: realTable.title })).toHaveClass('result-card--plain');
    listed.unmount();
    const help: TableResult = { ...table, columns: [{ key: 'example', label: '質問の例' }], rows: [{ example: '候補は何件ありますか？' }], total: 1, shown: 1 };
    render(<ResultCard result={help} actions={makeActions()} />);
    expect(screen.getByRole('region', { name: help.title })).not.toHaveClass('result-card--plain');
  });

  it('未判定を含まない結果・分類の列が無い一覧・地図の表示・精度・お断りには、出さない', () => {
    const noClass: TableResult = { ...table, columns: [{ key: 'id', label: '候補 ID' }, { key: 'area_m2', label: '面積（m²）' }] };
    const newOnly: TableResult = { ...table, rows: [table.rows[0]!], shown: 1 };
    const noHeld: CompareResult = { ...compare, items: compare.items.map((i) => ({ ...i, counts: { ...i.counts, uncertain: 0 } })) };
    for (const result of [noClass, newOnly, noHeld, mapFocus, accuracy, refusal, { ...compare, items: [] }]) {
      const { unmount } = render(<ResultCard result={result} actions={makeActions()} />);
      expect(screen.queryByText(note)).not.toBeInTheDocument();
      expect(screen.queryByText('分類の意味')).not.toBeInTheDocument();
      unmount();
    }
  });
});

describe('結果カード: 精度（平易な一言）', () => {
  const withRates: AccuracyResult = {
    ...accuracy,
    metrics: [
      { key: 'holdout_object_f1', label: '物体単位 F1（評価用・2014 年の写真）', value: 0.123, note: '評価用 6 地区' },
      { key: 'holdout_object_precision', label: '建物の抽出の適合率・物体単位', value: 0.163, note: '評価用 6 地区' },
      { key: 'holdout_object_recall', label: '建物の抽出の再現率・物体単位', value: 0.098, note: '評価用 6 地区' },
      { key: 'new_building_recall', label: '新築の再現率', value: null, note: '未測定（正解になる新築のデータが無いため）' },
    ],
  };

  it('適合率と再現率が届いたら、専門の数字の前に、% に直した 1 文を出す。専門の指標は、折りたたみの中', () => {
    render(<ResultCard result={withRates} actions={makeActions()} />);
    const plain = document.querySelector('.accuracy-plain') as HTMLElement;
    expect(plain).toHaveTextContent('機械が見つけた建物のうち、正解の建物データと一致したのは約 16 %');
    expect(plain).toHaveTextContent('機械が見つけられたのは約 10 %');
    expect(plain).toHaveTextContent('結果は目で確かめる前提の「候補」です');
    const details = screen.getByText('くわしい指標（専門の数字）を見る').closest('details') as HTMLElement;
    expect(details).not.toHaveAttribute('open');
    expect(within(details).getByText('0.123')).toBeInTheDocument();
    expect(within(details).getByText('未測定')).toBeInTheDocument();
    // 一言は、折りたたみより前
    expect(plain.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // 精度の画面への道は、そのまま
    expect(screen.getByRole('link', { name: /精度の画面/ })).toHaveAttribute('href', '/accuracy');
  });

  it('適合率か再現率が無い（未測定・古い評価ファイル）ときは、一言を作らず、指標をこれまでどおり並べる', () => {
    for (const result of [accuracy, { ...withRates, metrics: withRates.metrics.filter((m) => m.key !== 'holdout_object_recall') }]) {
      const { container, unmount } = render(<ResultCard result={result} actions={makeActions()} />);
      expect(container.querySelector('.accuracy-plain')).toBeNull();
      expect(screen.queryByText('くわしい指標（専門の数字）を見る')).not.toBeInTheDocument();
      expect(container.querySelector('.metric-grid')).not.toBeNull();
      unmount();
    }
  });

  it('値は 0〜100 % に収める（想定外の値で、画面に変な数を出さない）', () => {
    const odd: AccuracyResult = {
      ...withRates,
      metrics: withRates.metrics.map((m) => (m.key === 'holdout_object_precision' ? { ...m, value: 1.4 } : m.key === 'holdout_object_recall' ? { ...m, value: 0 } : m)),
    };
    render(<ResultCard result={odd} actions={makeActions()} />);
    const plain = document.querySelector('.accuracy-plain') as HTMLElement;
    expect(plain).toHaveTextContent('約 100 %');
    expect(plain).toHaveTextContent('約 0 %');
  });
});

describe('結果カード: 回答の本文と同じ文は、カードで繰り返さない', () => {
  it('お断り: 理由の文が本文にすでにあれば、カードには出さない（見出しと「代わりの質問」は残す）', () => {
    render(<ResultCard result={refusal} actions={makeActions()} answerText={refusal.message} />);
    expect(screen.queryByText(refusal.message)).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'この質問は範囲外です' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'このアプリの精度は？' })).toBeInTheDocument();
  });

  it('お断り: 本文に理由の文が無ければ（本文が別の言い方）、カードに出す。本文を渡さなければ、これまでどおり出す', () => {
    const { unmount } = render(<ResultCard result={refusal} actions={makeActions()} answerText="お答えできません。" />);
    expect(screen.getByText(refusal.message)).toBeInTheDocument();
    unmount();
    render(<ResultCard result={refusal} actions={makeActions()} />);
    expect(screen.getByText(refusal.message)).toBeInTheDocument();
  });

  it('お断り: 本文が、理由の文の前後に別の文を足していても、含んでいれば出さない', () => {
    render(<ResultCard result={refusal} actions={makeActions()} answerText={`先に一言。${refusal.message}あとに一言。`} />);
    expect(screen.queryByText(refusal.message)).not.toBeInTheDocument();
  });

  it('検出画像: 写真の説明が本文にすでにあれば、カードには出さない（写真と、写真を押して詳細を開く操作は残す）', () => {
    render(<ResultCard result={detectionImage} actions={makeActions()} answerText={`候補 c-1-2-1 の写真を、2014 年と 2024 年で並べます。${detectionImage.caption}`} />);
    expect(screen.queryByText(detectionImage.caption)).not.toBeInTheDocument();
    expect(screen.getAllByRole('img')).toHaveLength(2);
    expect(screen.getByRole('button', { name: '詳細を開く（c-1-2-1）' })).toBeInTheDocument();
  });

  it('検出画像: 本文に説明が無ければ、カードに出す', () => {
    render(<ResultCard result={detectionImage} actions={makeActions()} answerText="写真です。" />);
    expect(screen.getByText(detectionImage.caption)).toBeInTheDocument();
  });
});

describe('候補の写真に重ねるパネルの枠と凡例', () => {
  const KEY = 'モデルが見つけたパネル';
  const show = (result: ToolResult, data: CandidateFeature[] | null = panelFeatures, staleRun = false) =>
    render(
      <CandidateFeaturesContext.Provider value={data}>
        <ResultCard result={result} actions={makeActions()} staleRun={staleRun} />
      </CandidateFeaturesContext.Provider>,
    );
  const urls = () => screen.getAllByRole('img').map((i) => i.getAttribute('src')!);
  const rows = (...ids: string[]) => ({ ...table, total: ids.length, shown: ids.length, rows: ids.map((id) => ({ id, class: 'confirmed_new', area_m2: 100 })) });

  it('件数・一覧・検出画像の、2024 年の写真の URL にだけ panels=true を付ける。調べていない解析結果でも同じ', () => {
    for (const [result, data] of [[countWithPanels, panelFeatures], [table, panelFeatures], [detectionImage, panelFeatures], [detectionImage, null]] as const) {
      const { unmount } = show(result, data);
      expect(urls().length).toBeGreaterThan(0);
      for (const url of urls()) expect(url.includes('panels=true'), url).toBe(url.includes('year=2024'));
      unmount();
    }
  });

  it('凡例は、カードの並びの下、出典の前に 1 行（水色の線の印つき）', () => {
    show(countWithPanels);
    const key = screen.getByText(KEY);
    expect(key.querySelector('.line-key')).not.toBeNull();
    const after = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(after(document.querySelector('.photo-grid')!, key)).toBe(true);
    expect(after(key, screen.getByText('出典：IGN'))).toBe(true);
  });

  it('凡例は、出ているカードのどれかにパネルがあるときだけ。5 件目が隠れているあいだは出さず、開くと出す', async () => {
    const extra = [...panelFeatures, ...[1, 2].map((n) => ({ ...panelFeatures[1]!, properties: { ...panelFeatures[1]!.properties, id: `c-5-5-${n}` } }))];
    show(rows('c-1-2-2', 'c-2-2-2', 'c-5-5-1', 'c-5-5-2', 'c-1-2-1'), extra);
    expect(screen.queryByText(KEY)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '全 5 件を表示' }));
    expect(screen.getByText(KEY)).toBeInTheDocument();
  });

  it('検出画像も、その候補にパネルがあるときだけ凡例を出す', () => {
    const { unmount } = show(detectionImage);
    expect(screen.getByText(KEY)).toBeInTheDocument();
    unmount();
    show({ ...detectionImage, candidate_id: 'c-1-2-2' });
    expect(screen.queryByText(KEY)).not.toBeInTheDocument();
  });

  it('調べていない解析結果・候補データが無い・別の解析結果の回答では、凡例を出さない', () => {
    const old = panelFeatures.map((f) => ({ ...f, properties: { ...f.properties, has_panel: undefined } }));
    for (const [data, stale] of [[old, false], [null, false], [panelFeatures, true]] as const) {
      const { unmount } = show(rows('c-1-2-1'), data, stale);
      expect(screen.queryByText(KEY)).not.toBeInTheDocument();
      unmount();
    }
  });
});
