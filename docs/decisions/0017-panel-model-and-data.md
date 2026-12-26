# 0017 パネルの検出は、公開の学習済みモデルで試す

状態: **承認（2026-12-26）**。試しに使うモデル・写真と、1 回だけの取得・推論をユーザーが承認した。

「パネルがある建物の数を数え、面積は参考として添える」は、ユーザーが決めた（2026-12-26。[plan の §4.2](../plan.md)）。ここで決めるのは、試しに使うモデルと、モデル・データの利用条件の読み方。

**今と違う点（2026-12-26）:** 段 2 で測るデータは、下の表の Zenodo の `bdappv.zip` でなく、同じ作者が Hugging Face に置いた [`gabrielkasmi/bdappv`](https://huggingface.co/datasets/gabrielkasmi/bdappv) の `ign/`（検証用とテスト用だけ。1.57 GB）から取る。ページの表示は CC BY 4.0、IGN の写真は Etalab Open License 2.0 で、Zenodo と同じ。下の「未確認」のうち、IGN の写真の解像度は 0.2 m/px（[論文](https://arxiv.org/abs/2209.03726)）、検証用とテスト用の県は[仕様 §6.3](../spec-prototype.md) に書いた。

## 背景

- 新築の候補に、屋根の太陽光パネルを数える機能を足す（[ADR 0015](0015-move-to-france.md) の「後の拡張」）。
- 建物のモデル（[ADR 0016](0016-flair-hub-model.md)）は、パネルを区別しない。
- フランスの写真とパネルの正解を組にした公開データ BDAPPV があり、その作者が、学習済みのモデルを配っている。学習し直す前に、今の 12 地区の写真で見つかるかを目で確かめる。

## 決定

- **試しに使うのは [`gabrielkasmi/bdappv-models`](https://huggingface.co/gabrielkasmi/bdappv-models) の `deeplab_ign_best.pth`。** IGN の写真で学習した分割のモデルで、学習と評価のコードも公開されている。
  - 版 `06f6e5e82b4a0b46a484e71b7131f5400864fa24`・244,619,441 バイト・SHA-256 `bd31838b45f0b9cbb635c5e8cbd3546b76b8bee117f8f9dc11421de11ad8f431`（Hugging Face の API の値）。取得のときに照合する。
- **写真は、IGN の公開タイル配信の 2024 年・z19**（約 0.2 m/px）。今のアプリの写真（z18・約 0.4 m/px）では、パネルの列がぼやける。
- **BDAPPV は、IGN の分だけを使う**（ADR 0015 のまま）。使うのは、測る段か、学習する案に替えたとき。
- **Google の写真で学習した重みは使わない。** 配布ページが、非商用（CC BY-NC 4.0）の写真から作ったと書いている。
- 出来が悪ければ、BDAPPV の IGN の分で学習する案に替える。決めるのは、画像を見たユーザー。

## 利用条件（2026-12-26 に配布元のページを読んだ）

ページは、取得用の道具の要約で読んだ。原文の逐語の照合はしていない。

| もの | 確かめた内容 |
|---|---|
| [モデルのページ](https://huggingface.co/gabrielkasmi/bdappv-models) | 表示は CC BY 4.0。申請なしで取得できる設定。最終更新 2026-12-16 |
| 基にした重み（Mayer ら 2022） | モデルのページは「基のモデルの条件は、その repo を見よ」と書く。[その repo](https://github.com/kdmayer/3D-PV-Locator) の表示は MIT。**重みそのものの条件は書かれていない。** 学習の写真はドイツの openNRW（10 cm/px）で、その条件の記載も無い |
| [BDAPPV（Zenodo 7358126）](https://zenodo.org/records/7358126) | CC BY 4.0。IGN の写真は「open license 2.0」（Etalab）、Google の写真は Google の規約。IGN の分は写真 17,325 枚・マスク 7,686 枚。`bdappv.zip` は 8.2 GB（MD5 `45f99b4964b0e0e756c7d25c2ae52740`） |
| [IGN の配信の規約](https://cartes.gouv.fr/cgu/)（2024-10-15 版） | 提供元の定めが無ければ Licence Ouverte。WMTS は回数の上限なし。機械学習の記載なし。ADR 0015 の確認から変わっていない |

**読み方:**

- 手元の試しに使うことを妨げる条件は、読んだ範囲では見つからなかった。
- アプリに入れて見せるときは、モデルの作者・BDAPPV の作者・IGN の出典を書く（CC BY 4.0 と Licence Ouverte 2.0）。
- 重み・写真・推論の出力は `data/` に置き、Git に入れない（再配布しない）。

**食い違い:** IGN の写真の条件を、モデルのページは「CC-BY 4.0 imagery」、Zenodo は「open license 2.0」と書く。写真の提供元の条件に合う Zenodo の記載に従う。どちらも、出典を書けば使える。

## 読み込みに要るもの

配布元の [`model.py`](https://huggingface.co/gabrielkasmi/bdappv-models/blob/main/model.py)・[`train/dataset.py`](https://huggingface.co/gabrielkasmi/bdappv-models/blob/main/train/dataset.py)・[`train/evaluate.py`](https://huggingface.co/gabrielkasmi/bdappv-models/blob/main/train/evaluate.py) を読み、同じ形を作る。コードは写していない。

- 形: torchvision の DeepLabV3-ResNet101（出力 1 チャンネル。sigmoid がパネルの確率）。足す依存は無い（Colab に入っている torch と torchvision）。
- 入力: RGB。0〜1 にして、ImageNet の平均と標準偏差で正規化する。閾値は 0.5 の固定。
- 配布元の学習は 400×400 px。ここでは、建物の確率と同じ升目にするため 512×512 px にする。
- 配布元の読み込みは、名前か形が合わない重みを黙って飛ばす。ここでは、使わない補助の層のほかは、合わなければ止める。
- `.pth` は、読み込むとコードを動かせる形式。`weights_only=True` で読み、読めなければ止める。

## 配布ページの値の読み方

| モデル | IGN の test の値 |
|---|---|
| `deeplab_ign_best.pth`（分割） | IoU 0.735・F1 0.844 |
| `inception_ign_best.pth`（パネルの有無の分類。使わない） | 正解率 0.640・F1 0.451 |

- **分割の値は、パネルがある写真だけの値**（1,239 枚。`dataset.py` が、マスクのある写真だけを残す）。パネルの無い屋根を間違える割合は、この値からは分からない。
- 分割の値は、8 枚ごとの束の値の平均（`evaluate.py`）。全部の画素で 1 回に計算した値とは、少し違いうる。
- **有無の判定は、分割より難しい可能性がある**（上の分類のモデルの値が低い。別のモデルなので、分割のモデルの値ではない）。数えるのは「パネルがある建物」なので、段 2 で有無の正しさも測る。
- test は、学習と別の県で分けてある（`train/README.md`）。県の名前は確かめていない。

## 未確認

- 基にした重み（Mayer ら 2022）と、openNRW の写真の条件。**アプリに入れる前に確かめる。** 確かめた範囲は、下の「アプリに入れる前の確認」。
- BDAPPV の IGN の写真の解像度。Zenodo に記載が無く、[論文](https://www.nature.com/articles/s41597-023-01951-4)は読めなかった（503）。モデルのページは、同じ作者の実運用のモデルを「IGN の 20 cm/px」で使うと書く。
- 2024 年の z19 の写真の、実際の細かさ。z19 までの配信があることは、2026-11-27 に配信の説明で確かめた（`pipeline/colab/infer.py`）。
- BDAPPV の IGN の写真に、12 地区と同じ場所があるか。
- **このアプリの写真でのパネルの精度。** 12 地区の正解データが見つかっていないので、測れない見込み。

## アプリに入れる前の確認（2026-12-26）

使うことを妨げる条件は、読んだ範囲では見つからなかった。

| もの | 確かめた内容 | 確かめ方 |
|---|---|---|
| 基にした重み（Mayer ら 2022） | [repo の LICENSE](https://github.com/kdmayer/3D-PV-Locator/blob/master/LICENSE) は MIT。重みだけの条件は書かれていない。README は、使うときに論文を引用するよう求める | ページを読んだ |
| 学習の写真（openNRW） | 今は Datenlizenz Deutschland – Zero – Version 2.0。以前は、出典の表示が要る Datenlizenz Deutschland 2.0 だった | 今の条件は、ドイツ連邦の公式カタログ GovData にある[同じデータの登録](https://ckan.govdata.de/api/3/action/package_show?id=digitale-orthophotos-nwadd54)で読んだ（2026-12-27。Open.NRW から取り込まれたもので、番号は `56fb584b-10cf-4009-a405-0bef06bb3e00`、発行者は Geobasis NRW。配布物 11 件のライセンスは、すべて `dl-zero-de/2.0`）。以前の条件は**検索結果の要約だけ**。[州のデータのページ](https://ckan.open.nrw.de/dataset/56fb584b-10cf-4009-a405-0bef06bb3e00)と[州の発表](https://www.land.nrw/pressemitteilung/amtliche-daten-koennen-ohne-einschraenkungen-genutzt-werden)は、接続できず読めていない |
| そのライセンスの文 | 商用も含めて、条件なしで使える（[govdata.de](https://www.govdata.de/dl-de/zero-2-0)） | ページを読んだ |

- 学習に使った写真を取った時期は分からない。以前の条件にも合うように、画面の出典に、重みの作者（Mayer ら 2022「3D-PV-Locator」）と、写真の提供元（Geobasis NRW・openNRW）を書く。
- **残り:** なし。openNRW の今の条件は、2026-12-27 に GovData の登録で確かめた（上の表）。
