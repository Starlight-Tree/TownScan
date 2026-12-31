'use client';

import { getAreas, getMetrics } from '../lib/api';
import type { AreaSummary, MetricsResponse, Provenance } from '../lib/api-types';
import { FEW_MATCHES, evalYearOf, getBlock, getYearCompare, matchBasis, metricValue, type YearCompare } from '../lib/accuracy';
import { AreasProvider } from '../lib/areas-context';
import { formatNumber } from '../lib/format';
import { useAsync } from '../lib/use-api';
import { hasPanelReference } from '../lib/panel-reference';
import { hasValidationReference } from '../lib/validation-reference';
import { Limits, Sources } from './accuracy/Limits';
import { MetricsDetails, cell } from './accuracy/MetricsDetails';
import { PanelReferencePanel, REFERENCE_TITLE, ValidationPanel } from './accuracy/ReferencePanels';

const loadMetrics = (signal: AbortSignal) => getMetrics(signal);
const loadAreas = (signal: AbortSignal) => getAreas(signal);
const NO_AREAS: AreaSummary[] = [];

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
