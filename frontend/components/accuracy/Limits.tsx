import type { MetricsResponse } from '../../lib/api-types';
import { DEFAULT_EVAL_YEAR, evalYearOf, formatTenths, getAbsentStats, getYearCompare, metricValue, type SplitKey } from '../../lib/accuracy';
import { formatNumber } from '../../lib/format';

/** 出典と規約（このアプリのデータの出どころ。地図の出典表示とあわせて、ここにまとめる） */
export function Sources() {
  return (
    <section className="panel" aria-labelledby="h-sources">
      <h2 id="h-sources" className="panel__title">出典と規約</h2>
      <ul className="plain-list">
        <li><b>地図・写真</b>: IGN（フランス国土地理院）の公開タイル配信（地図 Plan IGN、航空写真 BD ORTHO の 2014・2018・2021・2024 年）。ライセンスは Licence Ouverte 2.0。出典を地図に表示しています。</li>
        <li>
          <b>建物抽出モデル</b>: IGN の <a href="https://huggingface.co/IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet" target="_blank" rel="noopener noreferrer"><code>IGNF/FLAIR-HUB_LC-A_RGB_swinbase-upernet</code></a>（Licence Ouverte 2.0〔Etalab 2.0〕。最終更新 2026-04-28）。土地の種類を分けるモデルの、建物の出力を使っています。
        </li>
        <li>
          <b>建て替えの候補のモデル</b>: <a href="https://github.com/abdelpy/FOTBCD-datasets" target="_blank" rel="noopener noreferrer">FOTBCD の作者の HybridSiam-CD</a>（作者: Abdelrrahman Moubane。コードは MIT。学習データの FOTBCD は CC BY 4.0）。土台に Meta の DINOv3 を含みます。前後の写真を見比べて、変わった所を出します。
        </li>
        <li>
          <b>太陽光パネルのモデル</b>: <a href="https://huggingface.co/gabrielkasmi/bdappv-models" target="_blank" rel="noopener noreferrer"><code>gabrielkasmi/bdappv-models</code></a>（CC BY 4.0）。学習データは <a href="https://zenodo.org/records/7358126" target="_blank" rel="noopener noreferrer">BDAPPV</a>（作者: Gabriel Kasmi ら。CC BY 4.0。写真は IGN）。基にした重みは Mayer ら 2022「<a href="https://github.com/kdmayer/3D-PV-Locator" target="_blank" rel="noopener noreferrer">3D-PV-Locator</a>」（MIT）で、その学習に使われた写真の提供元は Geobasis NRW（openNRW）です。
        </li>
        <li>
          <b>地区の選び方</b>: 公開データ <a href="https://huggingface.co/datasets/abdevd/FOTBCD" target="_blank" rel="noopener noreferrer">FOTBCD</a>（作者: Abdelrrahman Moubane。<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>。IGN の BD ORTHO・BD TOPO が元）の検証用データを使い、新築の多い場所を選びました。FOTBCD の画像と建物の枠は、このアプリに入れていません。
        </li>
        <li>写真を機械学習に使うことは、利用規約に記載がありません。公開する前に、規約を確かめます。</li>
      </ul>
    </section>
  );
}

export function Limits({ m }: { m?: MetricsResponse }) {
  return (
    <section className="panel" aria-labelledby="h-limits">
      <h2 id="h-limits" className="panel__title">既知の限界</h2>
      <div className="limits-grid">
        <div>
          <b>写真が無い期間</b>
          <br />
          地図の背景に選べる写真は、2014・2018・2021・2024 年です。2024 年の撮影より後に建った建物は、写真が無いので確かめられません。
        </div>
        <div>
          <b>比べるのは 2 時点</b>
          <br />
          候補は、2014 年 5〜6 月と 2024 年 8 月の写真だけで決めています。2018・2021 年の写真で分かるのは、モデルが最初に見つけた年までです。建った年は分かりません。
        </div>
        <div>
          <b>地区は新築の多い場所</b>
          <br />
          12 地区は、データ上の新築が多い場所を選んでいます。件数は、地域全体の様子ではありません。
        </div>
        <div>
          <b>タイルの縁</b>
          <br />
          地区の縁で切れた建物は、見えている部分だけで分類します。面積は、実際より小さい場合があります。{m?.holdout && '精度の測定では、縁に接する建物を外しています。'}
        </div>
        <div>
          <b>誤検出の可能性</b>
          <br />
          モデルの判定には、誤りがあります。目で見た確認では、道路の上を建物と判定した例がありました。隣り合う建物が、1 つの大きな形にまとまることもあります。見落としもあります。
        </div>
        {m && !m.holdout && (
          <div>
            <b>正解が無い</b>
            <br />
            このアプリの写真では、{m.panels ? '建物の抽出・新築・太陽光パネルの' : '建物の抽出と新築の'}精度を、まだ測っていません。
          </div>
        )}
        <div>
          <b>対象範囲</b>
          <br />
          パリ南西の近郊の 12 地区と、上の年の写真だけです。
        </div>
        <div>
          <b>未実装のもの</b>
          <br />
          衛星の「変化の当たり」（Google Earth Engine）、人による確認・確定、公開は、まだありません。
        </div>
        {m?.holdout && <AbsentLimit m={m} />}
        {m?.reference && <ReferenceLimit />}
        <HazeLimit m={m} />
      </div>
    </section>
  );
}

/** (a) 2014 年の抽出の見落としは、既存の建物が「2014 年は未検出」に入る向きの誤り。実測の割合はデータから描く */
function AbsentLimit({ m }: { m?: MetricsResponse }) {
  const year = m ? evalYearOf(m) : DEFAULT_EVAL_YEAR;
  const all = m ? getAbsentStats(m, 'overall') : null;
  const holdout = m ? getAbsentStats(m, 'holdout') : null;
  return (
    <div data-testid="limit-absent">
      <b>{year} 年の写真での見落とし（既存の建物が「2014 年は未検出」に入る）</b>
      <br />
      {year} 年の抽出が既存の建物を見落とすと、その建物は旧写真に無いものとして「2014 年は未検出」に入ります。
      {all ? (
        <>
          実測では、正解の建物データにある既存の建物{all.minAreaM2 !== undefined ? `（${formatNumber(all.minAreaM2)} m² 以上・縁に接しない）` : ' '}{formatNumber(all.n)} 棟のうち、
          <b>{formatTenths(all.absent / all.n)}（{formatNumber(all.absent)} 棟）</b>で、{year} 年の抽出が何も見ていません。
          {all.present !== undefined && <>半分以上を覆っているのは {formatTenths(all.present / all.n)}（{formatNumber(all.present)} 棟）です。</>}
          {holdout && <>評価用の地区だけでは {formatNumber(holdout.n)} 棟のうち {formatNumber(holdout.absent)} 棟（{formatTenths(holdout.absent / holdout.n)}）です。</>}
          これは正解データの代わりにはなりません。「何も見ていない」には、モデルの見落としと、写真の時点で既に取り壊されていた参照の建物が混ざり、分けられないためです。
        </>
      ) : m ? (
        <>この割合は、評価ファイルに無く、測れていません。</>
      ) : (
        <>この割合は、評価の数字を読み込めていないため、出していません。</>
      )}
    </div>
  );
}

/** (b) 参照は写真より古い可能性がある。物体単位の適合率は、参照の完全性との合成値 */
function ReferenceLimit() {
  return (
    <div data-testid="limit-reference">
      <b>参照の建物データと、写真の時期のずれ</b>
      <br />
      参照の建物データは、写真と時期が一致しないことがあります。写真にあって参照に無い建物は「余分（FP）」に、参照に残る取り壊し済みの建物は「見逃し（FN）」に数えられます。このため、<b>物体単位の適合率は、モデルの適合率ではなく、モデルの精度と参照の完全性が混ざった値</b>です。
    </div>
  );
}

/** (c) 写真の年で、建物の抽出の出来が違う（数字だけを書く）。year_compare が無いときは、何も出さない。暗さなど原因は書かない（確かめていない） */
function HazeLimit({ m }: { m?: MetricsResponse }) {
  const yc = m ? getYearCompare(m) : null;
  const split: SplitKey | undefined = yc ? (['overall', 'holdout'] as const).find((k) => metricValue(yc.base[k], 'pixel', 'recall') !== undefined && metricValue(yc.other[k], 'pixel', 'recall') !== undefined) : undefined;
  const base = yc && split ? metricValue(yc.base[split], 'pixel', 'recall') : undefined;
  const other = yc && split ? metricValue(yc.other[split], 'pixel', 'recall') : undefined;
  if (!yc || !split || base === undefined || other === undefined) return null;
  return (
    <div data-testid="limit-haze">
      <b>写真の年で、建物の抽出の出来が違う</b>
      <br />
      建物の抽出の画素の再現率（{split === 'overall' ? '12 地区全体' : '評価用の地区'}・同じ設定）は、{yc.baseYear} 年の写真で {formatNumber(base)}、{yc.compareYear} 年の写真で {formatNumber(other)} です。
      年によって抽出の出来が違うので、2 つの年の差分には、モデルの見落としが「2014 年は未検出」として混ざります。違いの原因（写真の暗さ・撮影条件など）は確かめていません。
    </div>
  );
}
