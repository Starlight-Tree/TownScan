'use client';

import type { ReactNode } from 'react';
import { getAreas, getMetrics } from '../lib/api';
import type { AreaSummary, MetricsResponse, Provenance } from '../lib/api-types';
import {
  DEFAULT_EVAL_YEAR,
  FEW_MATCHES,
  GROUP_LABEL,
  GROUP_SHORT,
  PER_AREA_LABEL,
  SWEEP_LABEL,
  chosenVsRunnerUp,
  evalYearOf,
  formatTenths,
  getAbsentStats,
  getBlock,
  getEdgeExcluded,
  getYearCompare,
  gridNote,
  isNum,
  matchBasis,
  metricLabel,
  metricValue,
  sweepColumns,
  type EdgeCount,
  type EdgeExcluded,
  type SplitKey,
  type YearCompare,
} from '../lib/accuracy';
import { AreasProvider, useAreas } from '../lib/areas-context';
import { formatNumber } from '../lib/format';
import { useAsync } from '../lib/use-api';
import { hasPanelReference, PANEL_REFERENCE } from '../lib/panel-reference';
import { hasValidationReference, TEST_COLUMNS, VALIDATION_COLUMNS, type MeasuredOn } from '../lib/validation-reference';
import { ProvenanceBox } from './chat/ProvenanceBox';

const loadMetrics = (signal: AbortSignal) => getMetrics(signal);
const loadAreas = (signal: AbortSignal) => getAreas(signal);
const NO_AREAS: AreaSummary[] = [];

function cell(v: unknown): string {
  return isNum(v) ? formatNumber(v) : '—';
}

export function AccuracyView() {
  // 「地区ごとの値」などで、地区の ID（z18-…）を町名で言うために、地区の一覧も読む。読めなくても数字は出す（地区は ID のまま。エラーにはしない）
  const areasQ = useAsync(loadAreas);
  const areas = areasQ.state.status === 'ready' ? areasQ.state.data : NO_AREAS;
  return (
    <AreasProvider areas={areas}>
      <AccuracyContent />
    </AreasProvider>
  );
}

function AccuracyContent() {
  const { state, reload } = useAsync(loadMetrics);

  return (
    <div className="page page--narrow">
      <h1 className="page__title">このアプリの精度</h1>
      {state.status === 'loading' && (
        <p className="empty-note" role="status">
          読み込んでいます…
        </p>
      )}
      {state.status === 'error' && (
        <div className="inline-error" role="alert">
          <p>精度の数字を読み込めませんでした（{state.error.message}）</p>
          <button type="button" className="btn btn--small" onClick={reload}>
            再試行
          </button>
        </div>
      )}
      {state.status === 'ready' && (state.data.holdout ? <MetricsSummary m={state.data} /> : <Unmeasured m={state.data} />)}
      <Limits m={state.status === 'ready' ? state.data : undefined} />
      <Sources />
      {state.status === 'ready' && <MetricsDetails m={state.data} />}
    </div>
  );
}

/** 精度をまだ測っていない解析結果（eval.json に数字が無い）。数字を作らず、未測定とだけ言う */
function Unmeasured({ m }: { m: MetricsResponse }) {
  const prov = m.provenance as Partial<Provenance> | undefined;
  return (
    <>
      <p className="page__lead" data-testid="unmeasured">
        このアプリの精度は、<b>まだ測っていません</b>。候補は機械の判定で、写真で確かめる前提です。
      </p>
      {prov?.run_kind === 'synthetic' && (
        <p className="banner banner--synthetic" role="note">
          <strong>合成データ（テスト用）</strong>
          <span>この画面は、動作確認のための合成データです。</span>
        </p>
      )}
      <ul className="metric-grid metric-grid--big">
        {['建物の抽出（物体単位 F1）', '新築の再現率'].map((label) => (
          <UnmeasuredTile key={label} label={label} />
        ))}
        {m.panels && <UnmeasuredTile label={PANEL_TILE} />}
      </ul>
      {hasValidationReference(m) && <ValidationPanel title={m.panels ? `建物と新築：${REFERENCE_TITLE}` : REFERENCE_TITLE} />}
      {hasPanelReference(m) && <PanelReferencePanel />}
      <section className="panel" aria-labelledby="h-thresholds">
        <h2 id="h-thresholds" className="panel__title">分類の閾値は、未検証の初期値です</h2>
        <p className="page__p">「2014 年は未検出」と「未判定」を分ける閾値は、このアプリの写真では正解データで確かめていません。このアプリの分類の当たり率は、まだ出せません。</p>
      </section>
    </>
  );
}

/** 太陽光パネルを調べた解析結果の、要点の項目。このアプリの写真では測っていない */
const PANEL_TILE = '太陽光パネルのある建物';

function UnmeasuredTile({ label }: { label: string }) {
  return (
    <li className="metric-tile metric-tile--none">
      <span className="metric-tile__label">{label}</span>
      <span className="metric-tile__value metric-tile__value--none">未測定</span>
    </li>
  );
}

const REFERENCE_TITLE = '別のデータで測った参考値';

/** 割合と、その元の数 */
function ratio(matched: number, total: number, unit = '件') {
  return (
    <>
      {formatNumber(matched / total)}
      <span className="data-table__sub">
        （{formatNumber(total)} {unit}中 {formatNumber(matched)} {unit}）
      </span>
    </>
  );
}

/** 別のデータで測った参考値。このアプリの写真の精度と取り違えないよう、「未測定」の下に、断りを先に書いて出す */
function ValidationPanel({ title }: { title: string }) {
  return (
    <section className="panel" aria-labelledby="h-validation">
      <h2 id="h-validation" className="panel__title">{title}</h2>
      <p className="page__p">
        <b>このアプリの 12 地区で測った値ではありません。</b>公開データ FOTBCD（フランスの 3 つの県の写真）で、同じモデルと設定を測りました。最後の列だけは、県 92 の同じ場所を、このアプリと同じ IGN の配信の写真で測った値です。
      </p>
      <ReferenceTable caption="調整に使っていないデータの値（テスト用の場所）" columns={TEST_COLUMNS} />
      <ReferenceTable caption="調整に使ったデータの値（検証用の場所。倍率と閾値は、ここで選びました）" columns={VALIDATION_COLUMNS} />
      <p className="page__small">
        再現率は、正解の新築のうち、「前の写真では未検出」の候補が当たった割合です。精度は、その候補のうち、正解の新築だった割合です。県 92 は、正解の新築が少ない（41 件と 68 件）ので、割合は大まかな目安です。
      </p>
    </section>
  );
}

function ReferenceTable({ caption, columns }: { caption: string; columns: readonly MeasuredOn[] }) {
  return (
    <div className="table-block">
      <div className="table-scroll" role="region" aria-label={`${caption}（横にスクロールできます）`} tabIndex={0}>
        <table className="data-table">
          <caption>{caption}</caption>
          <thead>
            <tr>
              <th scope="col">指標</th>
              {columns.map((c) => (
                <th key={c.label} scope="col">{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">建物の抽出（後の写真・物体単位 F1）</th>
              {columns.map((c) => (
                <td key={c.label}>{formatNumber(c.f1)}</td>
              ))}
            </tr>
            <tr>
              <th scope="row">新築の再現率</th>
              {columns.map((c) => (
                <td key={c.label}>{ratio(c.matched, c.references)}</td>
              ))}
            </tr>
            <tr>
              <th scope="row">新築の精度</th>
              {columns.map((c) => (
                <td key={c.label}>{ratio(c.matched, c.candidates)}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** 太陽光パネルのモデルを、別のデータで測った参考値（lib/panel-reference.ts）。断りを先に書いて出す */
function PanelReferencePanel() {
  const p = PANEL_REFERENCE;
  const rows: Array<[label: string, value: ReactNode]> = [
    ['パネルの有無（F1）', formatNumber(p.f1)],
    ['パネルがある写真で「ある」と答えた割合', ratio(p.found, p.withPanels, '枚')],
    ['「ある」と答えた写真に、本当にあった割合', ratio(p.found, p.answered, '枚')],
    ['パネルが無い写真で「ある」と答えた割合', ratio(p.falseAlarms, p.withoutPanels, '枚')],
  ];
  return (
    <section className="panel" aria-labelledby="h-panel-reference">
      <h2 id="h-panel-reference" className="panel__title">太陽光パネル：{REFERENCE_TITLE}</h2>
      <p className="page__p">
        <b>このアプリの写真での値ではありません。</b>公開データ BDAPPV のテスト用の写真 {formatNumber(p.photos)} 枚（IGN の写真。調整には使っていません）で、同じモデルと設定を測りました。写真 1 枚ごとに「パネルがあるか」を当てた値で、建物ごとに数えた値ではありません。
      </p>
      <div className="table-scroll" role="region" aria-label="太陽光パネルの参考値の表（横にスクロールできます）" tabIndex={0}>
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">指標</th>
              <th scope="col">BDAPPV のテスト用の写真</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, value]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td>{value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="page__small">無いのに「ある」と答えることが、4 枚に 1 枚ほどあります。</p>
    </section>
  );
}

function MetricsSummary({ m }: { m: MetricsResponse }) {
  const holdoutObj = getBlock(m.holdout, 'object');
  const holdoutPix = getBlock(m.holdout, 'pixel');
  const recall = m.new_building_recall;
  const prov = m.provenance as Partial<Provenance> | undefined;
  const year = evalYearOf(m);
  const yc = getYearCompare(m);
  const basis = matchBasis(m.holdout);

  return (
    <>
      <p className="page__lead">
        実測した数字です。ただし <b>限られた地区・初期値の閾値</b> という限定つきで、ほかの地域や条件には当てはまりません。
      </p>
      {prov?.run_kind === 'synthetic' && (
        <p className="banner banner--synthetic" role="note">
          <strong>合成データ（テスト用）</strong>
          <span>この画面の数字は、動作確認のための合成データです。実際の写真の精度ではありません。</span>
        </p>
      )}

      <p className="page__small" data-testid="eval-year-note">
        建物の抽出の 2 つの数字（物体単位 F1 と画素 IoU）は、<b>{year} 年の写真</b>から建物を抽出して測った値です。
        {yc && (
          <>
            「2014 年は未検出」の候補は {yc.compareYear} 年の写真の抽出にも依るので、<b>{yc.compareYear} 年の写真での値</b>も並べています（同じ参照・同じ設定）。
          </>
        )}
      </p>

      <ul className="metric-grid metric-grid--big">
        <li className="metric-tile">
          <span className="metric-tile__label">建物の抽出（評価用の地区・物体単位 F1）</span>
          <span className="metric-tile__value">{cell(holdoutObj?.f1)}</span>
          <YearLine year={year} yc={yc} value={metricValue(yc?.other.holdout, 'object', 'f1')} />
          <span className="metric-tile__note">正解の建物データに対する、評価用の地区での値。</span>
          {basis && (
            <span className="metric-tile__note" data-testid="f1-basis">
              根拠の件数: 評価用の参照 {formatNumber(basis.nRef)} 棟（縁を除く）のうち、一致は {formatNumber(basis.tp)} 棟。
              {basis.tp < FEW_MATCHES && '少数の棟の上の値なので、地区の取り方で大きく動きます。'}
            </span>
          )}
        </li>
        <li className="metric-tile">
          <span className="metric-tile__label">建物の抽出（評価用の地区・画素 IoU）</span>
          <span className="metric-tile__value">{cell(holdoutPix?.iou)}</span>
          <YearLine year={year} yc={yc} value={metricValue(yc?.other.holdout, 'pixel', 'iou')} />
          <span className="metric-tile__note">予測と正解の面積の重なり。</span>
        </li>
        <li className="metric-tile metric-tile--none">
          <span className="metric-tile__label">新築の再現率</span>
          {recall === null || recall === undefined ? (
            <span className="metric-tile__value metric-tile__value--none">未測定</span>
          ) : (
            <span className="metric-tile__value">{formatNumber(recall)}</span>
          )}
          <span className="metric-tile__note">
            正解になる新築のデータで測るまで、分かりません。「2014 年は未検出」の候補が実際に新築かどうかは、確かめていません。
          </span>
          <span className="metric-tile__note">
            「詳しい測定」の表の「建物の抽出の再現率」とは別の値です。
          </span>
        </li>
        {m.panels && <UnmeasuredTile label={PANEL_TILE} />}
      </ul>
      {hasPanelReference(m) && <PanelReferencePanel />}

      <section className="panel" aria-labelledby="h-thresholds">
        <h2 id="h-thresholds" className="panel__title">分類の閾値は、未検証の初期値です</h2>
        <p className="page__p">
          「2014 年は未検出」と「未判定」を分ける閾値（旧写真の抽出が覆う割合 0.5・0.10 など）は、正解データで確かめていません。「建て替えの候補」に入れる値（建物の面積の 3 割以上が変わったと見たとき）も、12 地区の結果を見て決めた値です。分類の当たり率は、まだ出せません。
        </p>
      </section>
    </>
  );
}

/** 詳しい測定（開発者向け）。畳んでおく。見出しの数字・限界・出典は、これより上に出す */
function MetricsDetails({ m }: { m: MetricsResponse }) {
  const { nameOf } = useAreas();
  const groups = ['pixel', 'object'].filter((g) => getBlock(m.tune, g) || getBlock(m.holdout, g));
  const prov = m.provenance as Partial<Provenance> | undefined;
  const fullProv = prov && prov.source && prov.model && prov.run_id && prov.run_kind && Array.isArray(prov.photo_years);
  const year = evalYearOf(m);
  const yc = getYearCompare(m);
  const stability = chosenVsRunnerUp(m);
  const tuneBasis = matchBasis(m.tune);

  return (
    <details className="provenance accuracy-more" data-testid="accuracy-more">
      <summary>詳しい測定を見る（開発者向け）</summary>
      <div className="accuracy-more__body">
          {m.reference && <ReferenceNote reference={m.reference} edge={getEdgeExcluded(m)} />}

          {groups.length > 0 && (
            <section className="panel" aria-labelledby="h-split">
              <h2 id="h-split" className="panel__title">調整用と評価用（地区を 2 つに分けて測っています）</h2>
              <p className="page__small">
                倍率と閾値は<b>調整用の地区だけ</b>で選び、評価用の地区には使っていません。評価用の値が、初めて見る地区での目安です。表の数字はすべて、{year} 年の写真での値です。
              </p>
              {m.split && (
                <p className="page__small">
                  調整用: {(m.split.tune ?? []).map(nameOf).join('、') || '—'}
                  <br />
                  評価用: {(m.split.holdout ?? []).map(nameOf).join('、') || '—'}
                </p>
              )}
              {groups.map((g) => {
                const keys = [...new Set([...Object.keys(getBlock(m.tune, g) ?? {}), ...Object.keys(getBlock(m.holdout, g) ?? {})])];
                return (
                  <div key={g} className="table-block">
                    <div className="table-scroll" role="region" aria-label={`${GROUP_LABEL[g] ?? g}（横にスクロールできます）`} tabIndex={0}>
                      <table className="data-table">
                        <caption>{GROUP_LABEL[g] ?? g}</caption>
                        <thead>
                          <tr>
                            <th scope="col">指標</th>
                            <th scope="col">調整用</th>
                            <th scope="col">評価用</th>
                          </tr>
                        </thead>
                        <tbody>
                          {keys.map((k) => (
                            <tr key={k}>
                              <th scope="row">{metricLabel(k)}</th>
                              <td>{cell(getBlock(m.tune, g)?.[k])}</td>
                              <td>{cell(getBlock(m.holdout, g)?.[k])}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="page__small" data-testid={`note-${g}`}>
                      {g === 'pixel'
                        ? gridNote(m.chosen?.scale, formatNumber)
                        : '参照・予測の物体数は、縁で外した物体を除いた数です。'}
                    </p>
                  </div>
                );
              })}
            </section>
          )}

          {yc && <YearComparePanel yc={yc} />}

          {(m.chosen || (m.sweep && m.sweep.length > 0)) && (
            <section className="panel" aria-labelledby="h-chosen">
              <h2 id="h-chosen" className="panel__title">選んだ設定</h2>
              {m.chosen && (
                <p className="page__p">
                  推論の倍率 <b>{cell(m.chosen.scale)}</b>・建物とみなす確率の閾値 <b>{cell(m.chosen.threshold)}</b>
                  {m.chosen.selected_by === 'fixed'
                    ? '（固定の値。このアプリの写真では、確かめていません）。'
                    : '（調整用の地区の物体単位 F1 がいちばん高かった組）。'}
                </p>
              )}
              {(stability || tuneBasis) && (
                <p className="page__small" data-testid="choice-stability">
                  {tuneBasis && <>調整用の地区で一致した棟は {formatNumber(tuneBasis.tp)} 棟（縁を除く参照 {formatNumber(tuneBasis.nRef)} 棟中）。</>}
                  {stability && (
                    <>
                      選んだ組の F1 は {formatNumber(stability.chosen)}、次に高い組は {formatNumber(stability.runnerUp)}（差 {formatNumber(stability.chosen - stability.runnerUp)}）。
                    </>
                  )}
                  {tuneBasis && tuneBasis.tp < FEW_MATCHES && '一致が少ないので、この差で選んだ設定の優位は確かではありません。'}
                </p>
              )}
              {m.sweep && m.sweep.length > 0 && <SweepTable sweep={m.sweep} chosen={m.chosen} year={year} />}
            </section>
          )}

          {m.per_area && m.per_area.length > 0 && <PerAreaTable rows={m.per_area} year={year} />}

          {m.notes && m.notes.length > 0 && (
            <section className="panel" aria-labelledby="h-notes">
              <h2 id="h-notes" className="panel__title">評価の注記</h2>
              {/* 評価の元データ（eval.json）に付いた注記は、項目名・ファイル名・条件式がそのまま書いてある開発者向けの文。ふだんは畳み、この画面の説明は、上の文と「既知の限界」に書く */}
              <p className="page__small">評価の元データに付いている注記です。項目名やファイル名がそのまま書いてあるので、開発者向けです。この画面の説明は、上の文と「既知の限界」にあります。</p>
              <details className="provenance" data-testid="eval-notes">
                <summary>注記をすべて見る（開発者向け）</summary>
                <ul className="plain-list">
                  {m.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ul>
              </details>
            </section>
          )}

          {fullProv && <ProvenanceBox provenance={prov as Provenance} />}
      </div>
    </details>
  );
}

/** 見出しの数字の、どの年の写真での値か。year_compare があれば、もう一方の年の値も並べる */
function YearLine({ year, yc, value }: { year: number; yc: YearCompare | null; value: number | undefined }) {
  return (
    <span className="metric-tile__years">
      <span className="pill pill--year">{year} 年の写真での値</span>
      {yc && value !== undefined && (
        <span className="metric-tile__other">
          {yc.compareYear} 年の写真での値: <b>{formatNumber(value)}</b>
        </span>
      )}
    </span>
  );
}

function countText(c: EdgeCount): string {
  const d = c.detail;
  return d
    ? `参照 ${formatNumber(c.reference)}（縁に接する ${formatNumber(d.refTouch)}・重なりで外した ${formatNumber(d.refOverlap)}）・予測 ${formatNumber(c.prediction)}（縁に接する ${formatNumber(d.predTouch)}・重なりで外した ${formatNumber(d.predOverlap)}）`
    : `参照 ${formatNumber(c.reference)}・予測 ${formatNumber(c.prediction)}`;
}

function ReferenceNote({ reference, edge }: { reference: string; edge: EdgeExcluded }) {
  const { holdout, tune, total, totalNumber, overlapMin } = edge;
  return (
    <p className="page__small" data-testid="reference-note">
      正解（参照）: {reference}。タイルの縁に接する物体は、参照・予測の両方から外しています。
      {overlapMin !== undefined && <>さらに、外した物体と面積の {formatNumber(overlapMin * 100)} % 以上が重なる反対側の物体も外しています。</>}
      {holdout ? (
        <>
          外した数は、評価用の地区で {countText(holdout)}
          {tune && <>、調整用の地区で {countText(tune)}</>}
          {total && <>（12 地区の合計は 参照 {formatNumber(total.reference)}・予測 {formatNumber(total.prediction)}）</>}。
        </>
      ) : total ? (
        <>外した数は、12 地区の合計で {countText(total)}です（評価用の地区だけの数は、評価ファイルにありません）。</>
      ) : totalNumber !== undefined ? (
        <>外した数は、12 地区の合計で {formatNumber(totalNumber)} です。</>
      ) : null}
    </p>
  );
}

const YEAR_ROWS: Array<{ group: 'object' | 'pixel'; key: string }> = [
  { group: 'object', key: 'f1' },
  { group: 'object', key: 'precision' },
  { group: 'object', key: 'recall' },
  { group: 'object', key: 'tp' },
  { group: 'pixel', key: 'iou' },
  { group: 'pixel', key: 'precision' },
  { group: 'pixel', key: 'recall' },
];

const YEAR_SPLITS: Array<{ key: SplitKey; label: string }> = [
  { key: 'holdout', label: '評価用' },
  { key: 'overall', label: '12 地区全体' },
];

/** 同じ参照・同じ設定で、評価した年と比べる年の写真の抽出を並べる（year_compare があるときだけ） */
function YearComparePanel({ yc }: { yc: YearCompare }) {
  const splits = YEAR_SPLITS.filter((s) => yc.base[s.key] || yc.other[s.key]);
  const rows = YEAR_ROWS.filter((r) => splits.some((s) => metricValue(yc.base[s.key], r.group, r.key) !== undefined || metricValue(yc.other[s.key], r.group, r.key) !== undefined));
  if (splits.length === 0 || rows.length === 0) return null;
  const { scale, threshold } = yc.setting;
  return (
    <section className="panel" aria-labelledby="h-year-compare">
      <h2 id="h-year-compare" className="panel__title">写真の年で比べる（{yc.baseYear} 年と {yc.compareYear} 年）</h2>
      <p className="page__small">
        {yc.baseYear} 年の調整用の地区で選んだ設定{isNum(scale) && isNum(threshold) ? `（倍率 ${formatNumber(scale)}・閾値 ${formatNumber(threshold)}）` : ''}のまま、{yc.compareYear} 年の写真でも建物を抽出し、同じ参照と比べた値です。設定の選択には使っていません。
      </p>
      <p className="page__small">
        「2014 年は未検出」の候補は {yc.compareYear} 年の抽出にも依るので、こちらも見てください。参照は古いままなので、{yc.compareYear} 年の写真にだけ写る新しい建物は「余分（FP）」に数えられ、値が低く出る一因になりえます。写真の撮影条件・季節・モデルの得意不得意も混ざり、原因は分けられません。
      </p>
      <div className="table-scroll" role="region" aria-label="写真の年ごとの指標（横にスクロールできます）" tabIndex={0}>
        <table className="data-table data-table--dense">
          <caption>写真の年ごとの、建物の抽出の指標（正解の建物データに対して）</caption>
          <thead>
            <tr>
              <th scope="col">指標</th>
              {splits.flatMap((s) => [
                <th key={`${s.key}-a`} scope="col">{s.label}・{yc.baseYear} 年の写真</th>,
                <th key={`${s.key}-b`} scope="col">{s.label}・{yc.compareYear} 年の写真</th>,
              ])}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.group}-${r.key}`}>
                <th scope="row">{GROUP_SHORT[r.group]}・{metricLabel(r.key)}</th>
                {splits.flatMap((s) => [
                  <td key={`${s.key}-a`}>{cell(metricValue(yc.base[s.key], r.group, r.key))}</td>,
                  <td key={`${s.key}-b`}>{cell(metricValue(yc.other[s.key], r.group, r.key))}</td>,
                ])}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function SweepTable({ sweep, chosen, year }: { sweep: Array<Record<string, number | null | undefined>>; chosen: MetricsResponse['chosen']; year: number }) {
  const keys = sweepColumns(sweep);
  const label = (k: string) => SWEEP_LABEL[k] ?? k;
  return (
    <div className="table-scroll" role="region" aria-label="倍率と閾値ごとの調整用の指標（横にスクロールできます）" tabIndex={0}>
      <table className="data-table data-table--dense">
        <caption>倍率と閾値ごとの、調整用の地区での指標（{year} 年の写真。「選択」の印の行が、選んだ設定）</caption>
        <thead>
          <tr>
            <th scope="col">
              <span className="visually-hidden">選んだ組</span>
            </th>
            {keys.map((k) => (
              <th key={k} scope="col">
                {label(k)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sweep.map((r, i) => {
            const isChosen = chosen && r.scale === chosen.scale && r.threshold === chosen.threshold;
            return (
              <tr key={i} className={isChosen ? 'is-chosen' : undefined} aria-current={isChosen ? 'true' : undefined}>
                {/* 印は倍率の数字と別のセルに置く（数字に「選択」が貼り付いて読まれないように） */}
                <td className="cell-mark">{isChosen && <span className="pill pill--mark">選択</span>}</td>
                {keys.map((k) => (
                  <td key={k}>{cell(r[k])}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PerAreaTable({ rows, year }: { rows: Array<Record<string, unknown>>; year: number }) {
  const { nameOf } = useAreas();
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const label = (k: string) => PER_AREA_LABEL[k] ?? k.replace(/_/g, ' ');
  const show = (k: string, v: unknown): ReactNode => {
    if (k === 'area_id' && typeof v === 'string') {
      const name = nameOf(v);
      // 町名が分かるときは、町名を主にして、タイル ID を下に小さく添える（地図・チャットの地区の呼び方と、評価ファイルの ID を突き合わせられる）
      return name === v ? v : (
        <>
          {name}
          <span className="data-table__sub">{v}</span>
        </>
      );
    }
    if (k === 'split') return v === 'tune' ? '調整用' : v === 'holdout' ? '評価用' : String(v ?? '—');
    return isNum(v) ? formatNumber(v) : v === null || v === undefined ? '—' : String(v);
  };
  return (
    <section className="panel" aria-labelledby="h-per-area">
      <h2 id="h-per-area" className="panel__title">地区ごとの値</h2>
      <p className="page__small">
        {year} 年の写真での値です。物体の数は、縁に接する物体（と、それと重なる反対側の物体）を除いた数です。{keys.includes('excluded_ref') && '外した数は「縁で外した…」の列にあります。'}「—」は、値が定義できないこと（縁を除いた参照の建物が無い、など）を表します。
      </p>
      <div className="table-scroll" role="region" aria-label="地区ごとの指標（横にスクロールできます）" tabIndex={0}>
        <table className="data-table data-table--dense">
          <thead>
            <tr>
              {keys.map((k) => (
                <th key={k} scope="col">
                  {label(k)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {keys.map((k) => (
                  <td key={k}>{show(k, r[k])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** 出典と規約（このアプリのデータの出どころ。地図の出典表示とあわせて、ここにまとめる） */
function Sources() {
  return (
    <section className="panel" aria-labelledby="h-sources">
      <h2 id="h-sources" className="panel__title">出典と規約</h2>
      <ul className="plain-list">
        <li><b>地図・写真</b>: IGN（フランス国土地理院）の公開タイル配信（地図 Plan IGN、航空写真 BD ORTHO の 2014・2018・2021・2024 年）。ライセンスは Licence Ouverte 2.0。出典を地図に表示しています。</li>
        <li>
          <b>建物抽出モデル</b>: IGN の <a href="https://huggingface.co/IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet" target="_blank" rel="noopener noreferrer"><code>IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet</code></a>（Licence Ouverte 2.0〔Etalab 2.0〕。最終更新 2026-04-28）。土地の種類を分けるモデルの、建物の出力を使っています。
        </li>
        <li>
          <b>建て替えの候補のモデル</b>: <a href="https://github.com/abdelpy/FOTBCD-datasets" target="_blank" rel="noopener noreferrer">FOTBCD の作者の HybridSiam-CD</a>（作者: Abdelrrahman Moubane。コードは MIT。学習データの FOTBCD は CC BY 4.0）。土台に Meta の DINOv3 を含みます。前後の写真を見比べて、変わった所を出します。
        </li>
        <li>
          <b>太陽光パネルのモデル</b>: <a href="https://huggingface.co/gabrielkasmi/bdappv-models" target="_blank" rel="noopener noreferrer"><code>gabrielkasmi/bdappv-models</code></a>（CC BY 4.0）。学習データは <a href="https://zenodo.org/records/7358126" target="_blank" rel="noopener noreferrer">BDAPPV</a>（作者: Gabriel Kasmi ら。CC BY 4.0。写真は IGN）。基にした重みは Mayer ら 2022「<a href="https://github.com/kdmayer/3D-PV-Locator" target="_blank" rel="noopener noreferrer">3D-PV-Locator</a>」（MIT）で、その学習に使われた写真の提供元は Geobasis NRW（openNRW）です。
        </li>
        <li>
          <b>地区の選び方</b>: 公開データ <a href="https://huggingface.co/datasets/abdevd/FOTBCD" target="_blank" rel="noopener noreferrer">FOTBCD</a>（作者: Abdelrrahman Moubane。<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>。IGN の BD ORTHO・BD TOPO が元）の検証用データを使い、新築の多い場所を選びました。FOTBCD の画像と建物の枠は、このアプリに入れていません。
        </li>
        <li>写真を機械学習に使うことは、利用規約に記載がありません。公開する前に、規約を確かめます。</li>
      </ul>
    </section>
  );
}

function Limits({ m }: { m?: MetricsResponse }) {
  return (
    <section className="panel" aria-labelledby="h-limits">
      <h2 id="h-limits" className="panel__title">既知の限界</h2>
      <div className="limits-grid">
        <div>
          <b>写真が無い期間</b>
          <br />
          地図の背景に選べる写真は、2014・2018・2021・2024 年です。2024 年の撮影より後に建った建物は、写真が無いので確かめられません。
        </div>
        <div>
          <b>比べるのは 2 時点</b>
          <br />
          候補は、2014 年 5〜6 月と 2024 年 8 月の写真だけで決めています。2018・2021 年の写真で分かるのは、モデルが最初に見つけた年までです。建った年は分かりません。
        </div>
        <div>
          <b>地区は新築の多い場所</b>
          <br />
          12 地区は、データ上の新築が多い場所を選んでいます。件数は、地域全体の様子ではありません。
        </div>
        <div>
          <b>タイルの縁</b>
          <br />
          地区の縁で切れた建物は、見えている部分だけで分類します。面積は、実際より小さい場合があります。{m?.holdout && '精度の測定では、縁に接する建物を外しています。'}
        </div>
        <div>
          <b>誤検出の可能性</b>
          <br />
          モデルの判定には、誤りがあります。目で見た確認では、道路の上を建物と判定した例がありました。隣り合う建物が、1 つの大きな形にまとまることもあります。見落としもあります。
        </div>
        {m && !m.holdout && (
          <div>
            <b>正解が無い</b>
            <br />
            このアプリの写真では、{m.panels ? '建物の抽出・新築・太陽光パネルの' : '建物の抽出と新築の'}精度を、まだ測っていません。
          </div>
        )}
        <div>
          <b>対象範囲</b>
          <br />
          パリ南西の近郊の 12 地区と、上の年の写真だけです。
        </div>
        <div>
          <b>未実装のもの</b>
          <br />
          衛星の「変化の当たり」（Google Earth Engine）、人による確認・確定、公開は、まだありません。
        </div>
        {m?.holdout && <AbsentLimit m={m} />}
        {m?.reference && <ReferenceLimit />}
        <HazeLimit m={m} />
      </div>
    </section>
  );
}

/** (a) 2014 年の抽出の見落としは、既存の建物が「2014 年は未検出」に入る向きの誤り。実測の割合はデータから描く */
function AbsentLimit({ m }: { m?: MetricsResponse }) {
  const year = m ? evalYearOf(m) : DEFAULT_EVAL_YEAR;
  const all = m ? getAbsentStats(m, 'overall') : null;
  const holdout = m ? getAbsentStats(m, 'holdout') : null;
  return (
    <div data-testid="limit-absent">
      <b>{year} 年の写真での見落とし（既存の建物が「2014 年は未検出」に入る）</b>
      <br />
      {year} 年の抽出が既存の建物を見落とすと、その建物は旧写真に無いものとして「2014 年は未検出」に入ります。
      {all ? (
        <>
          実測では、正解の建物データにある既存の建物{all.minAreaM2 !== undefined ? `（${formatNumber(all.minAreaM2)} m² 以上・縁に接しない）` : ' '}{formatNumber(all.n)} 棟のうち、
          <b>{formatTenths(all.absent / all.n)}（{formatNumber(all.absent)} 棟）</b>で、{year} 年の抽出が何も見ていません。
          {all.present !== undefined && <>半分以上を覆っているのは {formatTenths(all.present / all.n)}（{formatNumber(all.present)} 棟）です。</>}
          {holdout && <>評価用の地区だけでは {formatNumber(holdout.n)} 棟のうち {formatNumber(holdout.absent)} 棟（{formatTenths(holdout.absent / holdout.n)}）です。</>}
          これは正解データの代わりにはなりません。「何も見ていない」には、モデルの見落としと、写真の時点で既に取り壊されていた参照の建物が混ざり、分けられないためです。
        </>
      ) : m ? (
        <>この割合は、評価ファイルに無く、測れていません。</>
      ) : (
        <>この割合は、評価の数字を読み込めていないため、出していません。</>
      )}
    </div>
  );
}

/** (b) 参照は写真より古い可能性がある。物体単位の適合率は、参照の完全性との合成値 */
function ReferenceLimit() {
  return (
    <div data-testid="limit-reference">
      <b>参照の建物データと、写真の時期のずれ</b>
      <br />
      参照の建物データは、写真と時期が一致しないことがあります。写真にあって参照に無い建物は「余分（FP）」に、参照に残る取り壊し済みの建物は「見逃し（FN）」に数えられます。このため、<b>物体単位の適合率は、モデルの適合率ではなく、モデルの精度と参照の完全性が混ざった値</b>です。
    </div>
  );
}

/** (c) 写真の年で、建物の抽出の出来が違う（数字だけを書く）。year_compare が無いときは、何も出さない。暗さなど原因は書かない（確かめていない） */
function HazeLimit({ m }: { m?: MetricsResponse }) {
  const yc = m ? getYearCompare(m) : null;
  const split: SplitKey | undefined = yc ? (['overall', 'holdout'] as const).find((k) => metricValue(yc.base[k], 'pixel', 'recall') !== undefined && metricValue(yc.other[k], 'pixel', 'recall') !== undefined) : undefined;
  const base = yc && split ? metricValue(yc.base[split], 'pixel', 'recall') : undefined;
  const other = yc && split ? metricValue(yc.other[split], 'pixel', 'recall') : undefined;
  if (!yc || !split || base === undefined || other === undefined) return null;
  return (
    <div data-testid="limit-haze">
      <b>写真の年で、建物の抽出の出来が違う</b>
      <br />
      建物の抽出の画素の再現率（{split === 'overall' ? '12 地区全体' : '評価用の地区'}・同じ設定）は、{yc.baseYear} 年の写真で {formatNumber(base)}、{yc.compareYear} 年の写真で {formatNumber(other)} です。
      年によって抽出の出来が違うので、2 つの年の差分には、モデルの見落としが「2014 年は未検出」として混ざります。違いの原因（写真の暗さ・撮影条件など）は確かめていません。
    </div>
  );
}
