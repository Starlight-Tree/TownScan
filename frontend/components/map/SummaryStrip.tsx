'use client';

import { useRef } from 'react';
import type { AreaSummary } from '../../lib/api-types';
import { CLASS_INFO, CLASS_ORDER } from '../../lib/classes';
import { formatNumber } from '../../lib/format';
import { ALL_FILTER, areaScopeIds, isAllFilter, multiAreaName, toggleClass, togglePanels, type MapFilter } from '../../lib/result-view';
import { allClassesShown, panelsExamined, sumCounts, sumShown } from '../chart/area-stats';
import { ClassSwatch } from '../ClassBadge';

interface Props {
  areas: AreaSummary[];
  /** 地図・グラフ・チャットと共有する絞り込み。地区があればその地区（複数なら、それらの和）だけの件数を出す */
  filter: MapFilter;
  onFilterChange: (next: MapFilter) => void;
}

/**
 * 地図の上の集計の帯。「対象 | 2014 年は未検出 n | 2014 年も検出 n | 未判定 n」を、質問しなくても常に見せる。
 * 分類ごとの件数は、そのまま表示の切り替え（チェックボックス）を兼ねる。地図に重ねる凡例をやめ、
 * 同じ内容（分類の印・名前・件数）を 2 か所に出さないため。押すと filter.classes だけを切り替え、地区・複数の地区の条件は保つ。
 * 数字は /api/areas の counts を足したもの（推測しない）。分類の一部だけを表示しているときは、
 * 3 分類の数字は「対象の全体」のまま、表示中の件数との差を「対象」の行で言う（全体と絞り込み後を取り違えないように）。
 * パネルを調べた解析結果では、分類の前に「パネルがある候補だけ」を置く。付けると、分類の数字もパネルがある候補の数になり、m はパネルで絞る前の件数。
 * 「全 m 件のうち…」と「条件を解除」は、「対象」と同じ行（分類の件数より前）に、いつも場所を取って置く。出入りで帯の高さが変わらない。
 */
export function SummaryStrip({ areas, filter, onFilterChange }: Props) {
  const { areaId, classes } = filter;
  const scope = areaScopeIds(filter);
  const whole = sumCounts(areas, scope);
  const panels = panelsExamined(areas) ? sumCounts(areas, scope, true) : null;
  const sums = filter.withPanels ? sumCounts(areas, scope, true) : whole;
  const area = areaId === '' ? null : areas.find((a) => a.id === areaId);
  // 複数の地区（区など）なら、API の表示用の名前（無ければ「N 地区」）。名前は作らない
  const multiName = multiAreaName(filter);
  // 対象の地区が一覧に無い（一覧が届く前・知らない地区の条件）ときは、数字を作らず「—」を出す
  const target =
    multiName ??
    (areaId === '' ? (areas.length === 0 ? '地区の情報がありません' : `全 ${formatNumber(areas.length)} 地区`) : (area?.name ?? areaId));
  const num = (n: number) => (sums.found ? formatNumber(n) : '—');
  const count = (n: number) => (sums.found ? `${formatNumber(n)} 件` : '件数不明');
  const partial = !allClassesShown(classes) || filter.withPanels;
  // 「全 m 件のうち…」と「条件を解除」は、出ないときも場所を取る（hidden でも visibility で場所を保つ。globals.css）。
  // 分類のチェックを 1 つ外した・地区を選んだ直後に、帯の行が増えて、地図の高さと中身が動かないように
  const showScope = partial && sums.found;
  const showReset = !isAllFilter(filter);
  // 「条件を解除」を押すと、そのボタン自身が消える。フォーカスが <body> へ落ちないよう、帯の見出し（対象）へ移す
  const targetRef = useRef<HTMLParagraphElement>(null);

  return (
    <div className="summary-strip" role="group" aria-label="件数の集計">
      <div className="summary-strip__head">
        <p className="summary-strip__target" ref={targetRef} tabIndex={-1}>
          <span className="summary-strip__key">対象</span>
          <strong>{target}</strong>
        </p>
        <p className="summary-strip__scope" hidden={!showScope}>
          {showScope && (
            <>
              全 <strong>{formatNumber(whole.total)}</strong> 件のうち、表示中 <strong>{formatNumber(sumShown(sums.byClass, classes))}</strong> 件
            </>
          )}
        </p>
        <button
          type="button"
          className="btn btn--small summary-strip__reset"
          hidden={!showReset}
          onClick={() => {
            targetRef.current?.focus();
            onFilterChange(ALL_FILTER);
          }}
        >
          条件を解除
        </button>
      </div>
      <div role="group" aria-label="表示する分類（色・線・形で区別）">
        <ul className="summary-strip__counts">
          {panels && (
            <li data-shown={filter.withPanels === true}>
              <label className="summary-strip__opt">
                <input
                  type="checkbox"
                  checked={filter.withPanels === true}
                  aria-label={`パネルがある候補だけ、${count(panels.total)}`}
                  onChange={() => onFilterChange(togglePanels(filter))}
                />
                <span className="line-key" aria-hidden="true" />
                <span className="summary-strip__key">パネルがある候補だけ</span>
                <strong>{num(panels.total)}</strong>
              </label>
            </li>
          )}
          {CLASS_ORDER.map((c) => {
            const on = classes.has(c);
            return (
              <li key={c} data-class={c} data-shown={on}>
                {/* 見た目の名前は短く（全文は title）。選んでいるかは、色だけでなく、チェックの印と枠の太さで見分ける（globals.css）。
                    読み上げの名前は、分類の全文と件数（見えている文字「2014 年は未検出」「9」を含む） */}
                <label className="summary-strip__opt" title={CLASS_INFO[c].label}>
                  <input
                    type="checkbox"
                    checked={on}
                    aria-label={`${CLASS_INFO[c].label}、${count(sums.byClass[c])}`}
                    onChange={() => onFilterChange(toggleClass(filter, c))}
                  />
                  <ClassSwatch cls={c} size={14} />
                  <span className="summary-strip__key">{CLASS_INFO[c].short}</span>
                  <strong>{num(sums.byClass[c])}</strong>
                  {/* チェックが外れていることは、チェックボックスの状態が伝える。読み上げでは重ねない */}
                  {!on && (
                    <span className="summary-strip__off" aria-hidden="true">
                      （非表示）
                    </span>
                  )}
                </label>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
