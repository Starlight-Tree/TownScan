import type { ReactNode } from 'react';
import type { AreaSummary } from '../../lib/api-types';
import { formatNumber } from '../../lib/format';

interface Props {
  area: AreaSummary;
  total: number;
  /** 数の単位（候補は「件」、建物は「棟」） */
  unit: string;
  /** この地区に絞り込んでいるか */
  selected: boolean;
  /** 読み上げの名前。棒の長さや色を見られない人にも、数が伝わるようにする */
  label: string;
  onClick: () => void;
  /** 棒の中身 */
  children: ReactNode;
}

/** グラフの 1 行（1 地区）。候補のグラフとパネルのグラフで共通。押すと、その地区に絞り込む */
export function ChartRow({ area, total, unit, selected, label, onClick, children }: Props) {
  return (
    <li>
      <button type="button" className="area-chart__row" aria-pressed={selected} aria-label={label} onClick={onClick}>
        <span className="area-chart__name">
          {area.name}
          <span className="area-chart__ward">（{area.ward}）</span>
        </span>
        <span className="area-chart__bar" aria-hidden="true">
          {children}
        </span>
        <span className="area-chart__total">
          <strong>{formatNumber(total)}</strong> {unit}
        </span>
      </button>
    </li>
  );
}
