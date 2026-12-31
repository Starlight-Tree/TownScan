'use client';

import { useContext, useState } from 'react';
import { candidateImagePair, withPanelFrames } from '../../lib/api';
import { CandidateFeaturesContext } from '../../lib/candidates-context';
import { formatNumber } from '../../lib/format';
import { CandidateImage } from '../CandidateImage';
import { MSG_STALE_BUTTON, MSG_STALE_PHOTO } from './conversation';
import type { ResultActions } from './types';

/** 写真のカードで、はじめに出す件数 */
const PHOTO_FIRST = 4;

/** 写真のカード 1 枚ぶん。候補 ID は画面に出さない（読み上げの名前と写真の説明にだけ使う）。分類は回答では言わない（詳細で読める） */
export interface PhotoItem {
  id: string;
  place: string;
  areaM2: string;
}

/** 写真の出典。IGN の写真は出典の記載が利用の条件（Licence Ouverte）なので、写真を出すところに添える */
export function PhotoCredit() {
  return <p className="result-card__note">出典：IGN</p>;
}

/** 写真に重ねた水色の枠の凡例。写真を出している候補のどれかに、パネルがあるときだけ */
export function PanelKey({ ids }: { ids: string[] }) {
  const features = useContext(CandidateFeaturesContext);
  if (!features?.some((f) => f.properties.has_panel === true && ids.includes(f.properties.id))) return null;
  return (
    <p className="result-card__note frame-key">
      <span>
        <span className="line-key" aria-hidden="true" />
        モデルが見つけたパネル
      </span>
    </p>
  );
}

function PhotoCard({ item, actions, staleRun }: { item: PhotoItem; actions: ResultActions; staleRun: boolean }) {
  return (
    <li className="photo-card">
      {!staleRun && (
        <div className="image-pair">
          {candidateImagePair(item.id).map((img) => (
            <CandidateImage key={img.year} src={withPanelFrames(img).url} year={img.year} candidateId={item.id} />
          ))}
        </div>
      )}
      <button
        type="button"
        className="photo-card__open"
        disabled={staleRun}
        title={staleRun ? MSG_STALE_BUTTON : undefined}
        onClick={() => actions.openCandidate(item.id)}
      >
        <span className="photo-card__place">{item.place}</span>
        <span className="photo-card__area">{item.areaM2} m²</span>
        <span className="visually-hidden">の詳細を開く（{item.id}）</span>
      </button>
    </li>
  );
}

/** 候補を、2014 年と 2024 年の写真のカードで並べる（ほかの年は、押して開く詳細で見る） */
export function PhotoCards({ items, label, actions, staleRun = false }: { items: PhotoItem[]; label: string; actions: ResultActions; staleRun?: boolean }) {
  const [open, setOpen] = useState(false);
  const shown = open ? items : items.slice(0, PHOTO_FIRST);
  return (
    <>
      {staleRun && <p className="empty-note">{MSG_STALE_PHOTO}</p>}
      <ul className="photo-grid" aria-label={label}>
        {shown.map((item) => (
          <PhotoCard key={item.id} item={item} actions={actions} staleRun={staleRun} />
        ))}
      </ul>
      {items.length > PHOTO_FIRST && (
        <button type="button" className="count-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? `先頭の ${PHOTO_FIRST} 件だけ表示` : `全 ${formatNumber(items.length)} 件を表示`}
        </button>
      )}
      {!staleRun && <PanelKey ids={shown.map((item) => item.id)} />}
      {!staleRun && <PhotoCredit />}
    </>
  );
}
