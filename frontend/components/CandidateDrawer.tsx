'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { candidateImagePair, getCandidate, withPanelFrames } from '../lib/api';
import type { CandidateDetail } from '../lib/api-types';
import { useAreas } from '../lib/areas-context';
import { CLASS_INFO, EVIDENCE_FIELDS, isCandidateClass, reasonText } from '../lib/classes';
import { formatArea, formatLonLat, formatNumber, formatProb, formatRatio } from '../lib/format';
import { useAsync } from '../lib/use-api';
import { CandidateImage } from './CandidateImage';
import { ClassBadge } from './ClassBadge';
import { ProvenanceBox } from './chat/ProvenanceBox';

interface Props {
  candidateId: string;
  onShowOnMap: (detail: CandidateDetail) => void;
  onLoaded?: (detail: CandidateDetail) => void;
  /** 開いたとき見出しへフォーカスを移す（既定 true）。チャットの回答から自動で開くときは false（入力欄のフォーカスを奪わない） */
  autoFocus?: boolean;
  /**
   * 見出しへフォーカスを移す合図。マウントしたあとで値が増えたら（同じ候補の詳細が、見えないまま・フォーカスを移さないまま開いているときに、
   * ユーザーがボタンで「開く」をもう一度押した）、見出しへ移す。マウントしたときの値は合図に数えない（その移し方は autoFocus が決める）
   */
  focusNonce?: number;
}

/**
 * 候補の詳細。拡大ビューの「写真の比較」の中に収まる、流れの中の部品（地図に重ならない）。
 * 年ごとの写真の切り出し、モデルが最初に見つけた年、分類の説明、根拠の数字。重なりの表示（ドロワー）をやめたが、名前は変えない（差分を小さく保つ）
 */
export function CandidateDrawer({ candidateId, onShowOnMap, onLoaded, autoFocus = true, focusNonce = 0 }: Props) {
  const rootRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const openerRef = useRef<Element | null>(null);
  // 開いた時点の指定だけを使う。あとで変わっても、効果を作り直さない（作り直すと、閉じるときの戻し先の処理が走ってしまう）
  const autoFocusRef = useRef(autoFocus);
  const onLoadedRef = useRef(onLoaded);
  const { state, reload } = useAsync((signal) => getCandidate(candidateId, signal), [candidateId]);

  useEffect(() => {
    onLoadedRef.current = onLoaded;
  });

  // 見出しへフォーカスを移す。移す前にフォーカスのあった場所（詳細の外）を、閉じたときの戻し先として覚える
  const focusHeading = useCallback(() => {
    const active = document.activeElement;
    if (!rootRef.current?.contains(active)) openerRef.current = active;
    headingRef.current?.focus();
  }, []);

  // 開いたら見出しへフォーカスを移し（地図の「写真を比べる」から開いたときは、同じ更新の中で ResultArea の layout effect が、この effect より先にフォーカスを写真の比較のタブへ移す。だから覚える場所はそのタブ）、
  // 外れたとき、フォーカスを失っていれば（詳細の中にあった要素ごと消えて、body に落ちた）、覚えた場所へ戻す。
  // いまフォーカスが別の所にあるなら、動かさない: 見えない間に別の候補へ替わって外れる詳細が、地図の印やチャットの入力欄にあるフォーカスを奪わないように。
  // autoFocus が false（チャットの回答から自動で開くとき）は、開いたとき移さず、戻し先も覚えない（入力欄にあるフォーカスを奪わない）
  useEffect(() => {
    if (autoFocusRef.current) focusHeading();
    return () => {
      const active = document.activeElement;
      if (active && active !== document.body) return;
      const el = openerRef.current;
      if (el instanceof HTMLElement && document.contains(el)) el.focus();
    };
  }, [focusHeading]);

  // 開いたあとの合図（同じ候補をもう一度「開く」）。ユーザーが押したボタンが、新しい戻し先になる
  const seenFocusNonce = useRef(focusNonce);
  useEffect(() => {
    if (seenFocusNonce.current === focusNonce) return;
    seenFocusNonce.current = focusNonce;
    focusHeading();
  }, [focusNonce, focusHeading]);

  useEffect(() => {
    if (state.status === 'ready') onLoadedRef.current?.(state.data);
  }, [state]);

  return (
    <section
      ref={rootRef}
      className="drawer"
      aria-labelledby="drawer-title"
    >
      <header className="drawer__head">
        <h2 id="drawer-title" ref={headingRef} tabIndex={-1} className="drawer__title">
          候補の詳細
        </h2>
      </header>
      <div className="drawer__body">
        {state.status === 'loading' && (
          <p className="empty-note" role="status">
            読み込んでいます…
          </p>
        )}
        {state.status === 'error' && (
          <div className="inline-error" role="alert">
            <p>
              {state.error.status === 404
                ? `候補 ${candidateId} は見つかりませんでした。`
                : `詳細を読み込めませんでした（${state.error.message}）`}
            </p>
            {state.error.status !== 404 && (
              <button type="button" className="btn btn--small" onClick={reload}>
                再試行
              </button>
            )}
          </div>
        )}
        {state.status === 'ready' && <DetailBody detail={state.data} onShowOnMap={onShowOnMap} />}
      </div>
    </section>
  );
}

/** 写真の撮影の月（IGN の配信の索引で、12 地区を確かめた） */
const PHOTO_MONTHS: Record<number, string> = { 2014: '5〜6 月', 2018: '7〜8 月', 2021: '9 月', 2024: '8 月' };

/** モデルが最初に見つけた年。間の年を調べていない解析結果では出さない */
function FirstYear({ detail }: { detail: CandidateDetail }) {
  const year = detail.evidence?.first_year;
  if (year === undefined) return null;
  return (
    <section aria-label="モデルが最初に見つけた年">
      <h3 className="drawer__h">モデルが最初に見つけた年</h3>
      <p className="drawer__p">
        {year !== null
          ? `${year} 年の写真です。建った年ではありません。`
          : detail.reason === 'rebuilt'
            ? '決められません。途中の写真に写るのが、建て替わる前の建物かもしれないためです。'
            : '決められません。途中の写真で見つけていない年があるためです。'}
      </p>
      <p className="drawer__small">見まちがいや見落としがありえます（途中の年の写真では、検出の正しさを測っていません）。</p>
    </section>
  );
}

function DetailBody({ detail, onShowOnMap }: { detail: CandidateDetail; onShowOnMap: (d: CandidateDetail) => void }) {
  const { nameOf } = useAreas();
  // 2024 年の写真に、パネルの枠を重ねるか（重ねた写真は API が作る）
  const [showPanel, setShowPanel] = useState(true);
  const cls = isCandidateClass(detail.class) ? detail.class : null;
  const images =
    detail.images && detail.images.length > 0
      ? detail.images
      : candidateImagePair(detail.id);
  const years = images.map((img) => img.year);
  const months = years.filter((y) => PHOTO_MONTHS[y]).map((y) => `${y} 年が ${PHOTO_MONTHS[y]}`);
  const reason = reasonText(detail.reason) ?? reasonText(detail.explanation_key) ?? detail.explanation ?? null;
  return (
    <>
      <div className="drawer__summary">
        {cls ? <ClassBadge cls={cls} reason={detail.reason} /> : <span className="pill">{String(detail.class)}</span>}
        <p className="drawer__meta">
          {detail.area_name ?? nameOf(detail.area_id)}・{formatArea(detail.area_m2)}
          <br />
          <span className="drawer__id">{detail.id}</span>
        </p>
      </div>

      <section className="drawer__photos" aria-label={`${years.join('・')} 年の写真`}>
        <h3 className="drawer__h">同じ場所の写真（輪郭が、この候補）</h3>
        <div className="image-pair" data-count={images.length}>
          {images.map((img) => (
            <CandidateImage key={img.year} src={showPanel ? withPanelFrames(img).url : img.url} year={img.year} candidateId={detail.id} />
          ))}
        </div>
        {detail.panel && (
          <div className="drawer__small frame-key">
            <span>
              <span className="line-key" data-class={cls ?? undefined} aria-hidden="true" />
              この候補
            </span>
            <label className="check">
              <input type="checkbox" checked={showPanel} onChange={(e) => setShowPanel(e.target.checked)} />
              <span className="line-key" aria-hidden="true" />
              モデルが見つけたパネル（2024 年の写真だけ）
            </label>
          </div>
        )}
        <p className="drawer__small">
          出典：IGN（フランス国土地理院）。{months.length > 0 && `撮影は ${months.join('、')}です。`}
        </p>
      </section>

      <FirstYear detail={detail} />

      <section aria-label="屋根の太陽光パネル">
        <h3 className="drawer__h">屋根の太陽光パネル</h3>
        {detail.panel === undefined ? (
          <p className="drawer__p">この解析結果では調べていません。</p>
        ) : (
          <>
            <p className="drawer__p">
              {detail.panel
                ? `モデルが 2024 年の写真から見つけました。面積は約 ${formatNumber(Math.round(detail.panel.area_m2))} m²（参考値）。`
                : 'モデルは 2024 年の写真から見つけていません。'}
            </p>
            <p className="drawer__small">見まちがいや見落としがありえます（検出の正しさは測っていません）。</p>
          </>
        )}
      </section>

      <section aria-label="分類の説明">
        <h3 className="drawer__h">どう判定したか</h3>
        {cls && <p className="drawer__p">{CLASS_INFO[cls].description}</p>}
        {reason && <p className="drawer__p drawer__p--reason">{reason}</p>}
      </section>

      <section aria-label="根拠の数字">
        <h3 className="drawer__h">根拠の数字</h3>
        <dl className="evidence">
          {EVIDENCE_FIELDS.map((f) => {
            const raw = detail.evidence ? detail.evidence[f.key] : undefined;
            if (raw === undefined || raw === null) return null;
            const text =
              f.kind === 'bool'
                ? raw
                  ? 'はい'
                  : 'いいえ'
                : f.kind === 'ratio'
                  ? formatRatio(Number(raw))
                  : formatProb(Number(raw));
            return (
              <div key={f.key} className="evidence__row">
                <dt>
                  {f.label}
                  <span className="evidence__hint">{f.hint}</span>
                </dt>
                <dd>
                  {text}
                  {f.kind !== 'bool' && (
                    <span className="bar bar--mini evidence__bar" aria-hidden="true">
                      <span className="bar__fill" style={{ width: `${Math.min(100, Math.max(0, Number(raw) * 100))}%`, background: 'var(--primary)' }} />
                    </span>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
        <p className="drawer__small">
          分類の閾値は未検証の初期値です（このアプリの写真では、正解データで確かめていません）。数字は、ツールの結果をそのまま出しています。
        </p>
      </section>

      <section aria-label="位置">
        <h3 className="drawer__h">位置</h3>
        <p className="drawer__p">{formatLonLat(detail.centroid)}</p>
      </section>

      <div className="button-row">
        <button type="button" className="btn btn--primary" onClick={() => onShowOnMap(detail)}>
          地図で見る
        </button>
      </div>
      {detail.provenance && <ProvenanceBox provenance={detail.provenance} />}
    </>
  );
}
