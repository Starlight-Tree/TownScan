'use client';

import { useEffect, useRef, useState } from 'react';
import type { PanelCountResult } from '../../lib/api-types';
import { formatNumber } from '../../lib/format';
import { PhotoImage } from '../CandidateImage';
import { CardFrame, SyntheticChip } from './card-frame';
import { MSG_STALE_PHOTO } from './conversation';
import { PhotoCredit } from './PhotoCards';

/** 地区の写真のカードで、はじめに出す数（3 列なので 2 段） */
const AREA_PHOTO_FIRST = 6;

type AreaPhoto = PanelCountResult['photos'][number];

/** 地区 1 つの写真。枠は API が描く */
function AreaPhotoImage({ photo, year, className = 'area-photo' }: { photo: AreaPhoto; year: number; className?: string }) {
  const frames =
    photo.buildings > 0
      ? `パネルを見つけた建物 ${formatNumber(photo.buildings)} 棟と、パネルの形に枠を描いています`
      : 'パネルを見つけた建物は無いので、枠はありません';
  return <PhotoImage src={photo.url} year={year} className={className} alt={`${photo.name}の ${year} 年の写真。${frames}`} />;
}

/** 写真を押すと、その場で列の幅まで大きくなる。もう一度押すと戻る（質問は送らず、拡大ビューも開かない） */
function AreaPhotoCard({ photo, year, staleRun }: { photo: AreaPhoto; year: number; staleRun: boolean }) {
  const [large, setLarge] = useState(false);
  const ref = useRef<HTMLLIElement>(null);
  // 大きくすると行が替わるので、見えている範囲から外れたら追う
  useEffect(() => {
    if (large) ref.current?.scrollIntoView?.({ block: 'nearest' });
  }, [large]);
  const label = (
    <>
      <span className="photo-card__place">{photo.name}</span>
      <span className="photo-card__area">{formatNumber(photo.buildings)} 棟</span>
    </>
  );
  if (staleRun) return <li className="photo-card photo-card--text">{label}</li>;
  return (
    <li ref={ref} className="photo-card" data-large={large}>
      <AreaPhotoImage photo={photo} year={year} />
      <button type="button" className="photo-card__open" aria-expanded={large} onClick={() => setLarge(!large)}>
        {label}
        <span className="visually-hidden">（写真を大きくする）</span>
      </button>
    </li>
  );
}

/** 本文（API が作る）が数と注意を言うので、カードは写真と枠の説明・参考の面積・出典だけを出す */
export function PanelCountCard({ result, staleRun = false }: { result: PanelCountResult; staleRun?: boolean }) {
  const [open, setOpen] = useState(false);
  const { photos } = result;
  if (!Array.isArray(photos)) throw new Error('壊れたパネルの結果（photos が無い）');
  const [single] = photos;
  // 2 地区以上を聞いて 0 棟のときは、本文だけ
  if (!single) return <SyntheticChip kind={result.provenance.run_kind} />;
  const shown = open ? photos : photos.slice(0, AREA_PHOTO_FIRST);
  return (
    <CardFrame result={result} plain quiet>
      {staleRun && <p className="empty-note">{MSG_STALE_PHOTO}</p>}
      {photos.length === 1 ? (
        !staleRun && <AreaPhotoImage photo={single} year={result.photo_year} className="area-photo area-photo--single" />
      ) : (
        <ul className="photo-grid photo-grid--areas" aria-label="パネルを見つけた区画の写真">
          {shown.map((photo) => (
            <AreaPhotoCard key={photo.area_id} photo={photo} year={result.photo_year} staleRun={staleRun} />
          ))}
        </ul>
      )}
      {photos.length > AREA_PHOTO_FIRST && (
        <button type="button" className="count-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? `先頭の ${AREA_PHOTO_FIRST} 区画だけ表示` : `全 ${formatNumber(photos.length)} 区画を表示`}
        </button>
      )}
      <div className="area-notes">
        {result.total > 0 && !staleRun && (
          <p className="result-card__note frame-key">
            <span>
              <i className="key-building" aria-hidden="true" />
              パネルを見つけた建物
            </span>
            <span>
              <i className="key-panel" aria-hidden="true" />
              モデルが見つけたパネル
            </span>
          </p>
        )}
        {result.total > 0 && (
          <p className="result-card__note">パネルの面積は合わせて約 {formatNumber(result.panel_area_m2)} m²（参考値。正しさは未測定）</p>
        )}
        {!staleRun && <PhotoCredit />}
      </div>
    </CardFrame>
  );
}
