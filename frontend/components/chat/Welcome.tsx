'use client';

import { useAreas } from '../../lib/areas-context';
import { TILE_SIDE_TEXT } from './area-scale';
import { ClassDefinitions } from './ClassGuide';
import { IN_SCOPE_SUGGESTIONS, OUT_OF_SCOPE_SUGGESTIONS } from './suggestions';

export function Welcome({ onPick, onShowMap }: { onPick: (text: string) => void; onShowMap: (opener: HTMLElement) => void }) {
  // 地区の数は、読み込んだ地区の一覧から出す（読み込めていない間は、数を伏せる）
  const { areas } = useAreas();
  return (
    <div className="welcome">
      <h2 className="welcome__title">パリ近郊の街の変化を、写真と会話で調べる</h2>
      <p className="welcome__lead">
        フランスのパリ南西の近郊の航空写真（2014 年と 2024 年）から、<b>2024 年に現れた建物の候補</b>を棟ごとに見つけています（新築と断定するものではありません）。質問すると、短い文と、写真・グラフ・地図で答えます。
      </p>
      <div className="welcome__actions">
        <button type="button" className="btn" onClick={(e) => onShowMap(e.currentTarget)}>
          解析した地区を地図で見る
        </button>
      </div>
      <div className="suggest-block">
        <span className="suggest-block__label">まず、こんな質問から</span>
        <div className="example-chips" role="group" aria-label="質問の例">
          {IN_SCOPE_SUGGESTIONS.map((s) => (
            <button key={s} type="button" className="example-chip" onClick={() => onPick(s)}>
              {s}
            </button>
          ))}
        </div>
      </div>
      <details className="welcome__more">
        <summary>くわしく（対象・分類・出典・範囲外の質問）</summary>
        <dl className="welcome__facts">
          <div>
            <dt>対象</dt>
            <dd>
              {areas.length > 0
                ? `パリ南西の近郊の ${areas.length} 地区（1 地区 = 地図タイル 1 枚 = ${TILE_SIDE_TEXT}）`
                : `パリ南西の近郊の地区（1 地区 = 地図タイル 1 枚 = ${TILE_SIDE_TEXT}）`}
            </dd>
          </div>
          <div>
            <dt>地区の名前</dt>
            <dd>タイルの中心にある住所の通り名と市町村です。通りや市町村の全体を数えた値ではありません。</dd>
          </div>
          <div>
            <dt>比較</dt>
            <dd>2014 年と 2024 年の航空写真</dd>
          </div>
          <div>
            <dt>出典</dt>
            <dd>IGN（フランス国土地理院）の航空写真と地図</dd>
          </div>
        </dl>
        <div className="welcome__classes">
          <span className="suggest-block__label">見つけた候補は、次の 3 つの分類に分けています（3 つの合計が、候補の数です）</span>
          <ClassDefinitions />
        </div>
        <div className="suggest-block suggest-block--refuse">
          <span className="suggest-block__label">範囲外の質問は、断って理由を返します</span>
          <div className="example-chips" role="group" aria-label="範囲外の質問の例">
            {OUT_OF_SCOPE_SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="example-chip" onClick={() => onPick(s)}>
                {s}
              </button>
            ))}
          </div>
        </div>
      </details>
    </div>
  );
}
