'use client';

import { useId } from 'react';
import type { AreaSummary } from '../../lib/api-types';
import { formatNumber } from '../../lib/format';
import { areaScopeIds, multiAreaName, selectAreaIn, type MapFilter } from '../../lib/result-view';
import { buildPanelRows, panelsExamined } from './area-stats';
import { ChartRow } from './ChartRow';

interface Props {
  areas: AreaSummary[];
  /** 地図・候補のグラフ・チャットと共有する絞り込み。効くのは地区の条件だけ（数えているのは建物で、候補の分類を持たない） */
  filter: MapFilter;
  onFilterChange: (next: MapFilter) => void;
}

/**
 * 拡大ビューの「グラフ」画面の、太陽光パネルを見つけた建物の数。候補のグラフ（AreaChartView）と縦に並べる。
 * 候補でない建物も数えるので、候補の棒には積まず、別のグラフにする。パネルを調べていない解析結果では、何も出さない
 */
export function PanelChartView({ areas, filter, onFilterChange }: Props) {
  const titleId = useId();
  if (!panelsExamined(areas)) return null;
  const { areaId } = filter;
  // 行の出し方は、候補のグラフと同じ: 複数の地区の条件なら、その地区だけ。1 つの地区なら、全行を出して、選んだ行を目立たせる
  const multiName = multiAreaName(filter);
  const multiIds = multiName === null ? null : areaScopeIds(filter);
  const rows = buildPanelRows(areas).filter((r) => multiIds === null || multiIds.has(r.area.id));
  const scale = Math.max(1, ...rows.map((r) => r.total));
  const barRows = rows.filter((r) => r.total > 0 || r.area.id === areaId);
  const zeroRows = rows.filter((r) => r.total === 0 && r.area.id !== areaId);
  const total = rows.reduce((sum, r) => sum + r.total, 0);

  return (
    <section className="chart-view area-chart" aria-labelledby={titleId}>
      <header className="area-chart__head">
        <h2 id={titleId} className="area-chart__title">
          地区ごとの、パネルを見つけた建物の数
        </h2>
        {multiName !== null && (
          <p className="area-chart__scope">
            <span className="area-chart__scope-key">対象:</span> <strong>{multiName}</strong>
          </p>
        )}
        <p className="area-chart__hint">
          モデルが 2024 年の写真でパネルを見つけた建物です。候補でない、前からある建物も入ります。見まちがいや見落としがありえます（検出の正しさは測っていません）。
        </p>
      </header>
      {barRows.length > 0 ? (
        <ol className="area-chart__rows">
          {barRows.map(({ area, total: n }) => (
            <ChartRow
              key={area.id}
              area={area}
              total={n}
              unit="棟"
              selected={area.id === areaId}
              label={`${area.name}（${area.ward}）、${formatNumber(n)} 棟`}
              onClick={() => onFilterChange(selectAreaIn(filter, areaId === area.id ? '' : area.id))}
            >
              {n > 0 && <span className="area-chart__seg area-chart__seg--panel" style={{ width: `${(n * 100) / scale}%` }} />}
            </ChartRow>
          ))}
        </ol>
      ) : (
        <p className="empty-note">モデルがパネルを見つけた建物は、どの地区にもありません。</p>
      )}
      {zeroRows.length > 0 && (
        <p className="area-chart__zero">
          <strong>0 棟の地区（{formatNumber(zeroRows.length)}）</strong> {zeroRows.map((r) => r.area.name).join('、')}
        </p>
      )}
      <p className="area-chart__zero">合計 {formatNumber(total)} 棟。区画の境で切れた建物は、両方の区画で数えています。</p>
    </section>
  );
}
