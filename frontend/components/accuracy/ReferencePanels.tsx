import type { ReactNode } from 'react';
import { formatNumber } from '../../lib/format';
import { PANEL_REFERENCE } from '../../lib/panel-reference';
import { TEST_COLUMNS, VALIDATION_COLUMNS, type MeasuredOn } from '../../lib/validation-reference';

export const REFERENCE_TITLE = '別のデータで測った参考値';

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
export function ValidationPanel({ title }: { title: string }) {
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
export function PanelReferencePanel() {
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
