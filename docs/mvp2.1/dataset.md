# MVP2.1 評価データと正解情報

## 1. 画像

| 区分 | 画像 | 用途 | 出典・ライセンス |
|---|---|---|---|
| tuning（設定探索） | niigata_road, seattle_street, speed35, shibuya_crossing, intersection_night | 実験 A〜E | Wikimedia Commons（CC BY / CC BY-SA）。`cosmos_mvp/samples.py` が SHA-256 を検証して取得 |
| baseline | official_grounding_2d | MVP2 の再現 | NVIDIA cosmos-framework のクックブック（OpenMDW-1.1） |
| validation（未使用画像） | COCO 2017 val の 16 枚（`coco_<id>`） | V_coco、RT-DETR 比較 | 画像: CC BY 2.0 / CC BY-SA 2.0（画像ごとに `coco_dataset.yaml`）。アノテーション: CC BY 4.0 |

* 画像はリポジトリに含めない（`python -m cosmos_mvp.samples fetch` と `python -m cosmos_mvp.exp fetch`）。例外はレポートの事例画像（縮小・加工してモデルの箱を描いたもの）で、`docs/mvp2.1/evidence/cases/` に置く（出典とライセンスは同じ場所の `ATTRIBUTION.md`。CC BY-SA の画像を元にしたものは CC BY-SA）。渋谷の画像と、識別できる顔が大きく写る COCO の画像は使わない。
* COCO は街頭の写真（多くは歩行者目線）で、解像度は幅 640 px。運転視点の高解像度画像とは条件が異なる。
* COCO の選定条件: ライセンスが CC BY / CC BY-SA / 著作権なし / 米国政府、群衆領域（iscrowd）のアノテーションなし、
  道路の対象（車・バス・トラック・信号・一時停止標識・二輪車）が 3 件以上。信号あり 8 枚・一時停止標識 1 枚・人物 2〜15 人 8 枚を乱数（seed 21）で抽出。
* 優先対象のうち、ウインカー・ブレーキランプの点灯が明確な公開画像は見つかっていない（MVP2 と同じ）。

## 2. 正解情報の区分

| status | 意味 | 採点に使うか |
|---|---|---|
| `public` | 公開アノテーション（COCO の BBox・個数・有無） | 使う |
| `confirmed` | 人が画像を見て確認した値 | 使う |
| `candidate` | Claude が原寸画像を見て読み取った候補 | **使わない** |

* 正解を Cosmos 自身に作らせていない。Claude の目視による候補は `cosmos_mvp/exp/configs/mvp2.1/gt.yaml` にあり、すべて `candidate`。
* 人が確認する項目は [gt_review.md](gt_review.md) に一覧化した。確認したら `gt.yaml` の該当項目を `status: confirmed`（値が違えば値も修正）にする。
* 距離は信頼できる物理的な正解値がないため、定量評価から除外する。
* COCO の正解は COCO のアノテーションそのもの（小さい物体の付け漏れなど、アノテーション自体の誤りはありうる）。実際に、注釈のない遠くの小さい人物らしき像に Cosmos が箱を返した例があった（coco_326627、目視）。
