'use client';

import { useState } from 'react';

/** 候補の切り出し画像 1 枚 */
export function CandidateImage({ src, year, candidateId }: { src: string; year: number; candidateId: string }) {
  return <PhotoImage src={src} year={year} alt={`${year} 年の写真の切り出し。候補 ${candidateId} の輪郭を描いています`} />;
}

/** API が作った写真 1 枚。取得に失敗しても枠は崩さず、理由を文字で出す */
export function PhotoImage({ src, year, alt, className }: { src: string; year: number; alt: string; className?: string }) {
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  return (
    <figure className={className ? `cand-image ${className}` : 'cand-image'}>
      <div className="cand-image__frame" data-state={failed ? 'error' : loaded ? 'loaded' : 'loading'}>
        {!failed && (
          // eslint-disable-next-line @next/next/no-img-element -- API が作った PNG をそのまま出す（最適化の対象外）
          <img
            src={src}
            alt={alt}
            loading="lazy"
            onLoad={() => setLoaded(true)}
            onError={() => setFailed(true)}
          />
        )}
        {failed && (
          <p className="cand-image__error" role="status">
            {year} 年の写真を取得できませんでした。この年の写真が無い範囲かもしれません。
          </p>
        )}
        <span className="year-chip">{year}</span>
      </div>
      <figcaption className="visually-hidden">{year} 年</figcaption>
    </figure>
  );
}
