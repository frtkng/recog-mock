# 事例画像の出典とライセンス

`docs/mvp2.1/evidence/cases/*.jpg`（とレポートの `report/cases/`）は、下の公開画像を
`python -m cosmos_mvp.exp.cases` で加工したものです。加工内容は、実験の入力の再生成（ぼかし・遮蔽・背景補完・
線の消去・色の変更・縮小。`cosmos_mvp/exp/configs/mvp2.1/` の各実験設定）、モデルが返した箱の描画、縮小、
拡大図の追加です。各画像のライセンスに従い、CC BY-SA の画像を元にした事例画像は同じライセンス（CC BY-SA）で提供します。

| 事例 | 元画像 | 作者 | ライセンス |
|---|---|---|---|
| 01 | [More Door-Zone Sharrows, Seattle](https://commons.wikimedia.org/wiki/File:More_Door-Zone_Sharrows,_Seattle.jpg) | joshua_putnam | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) |
| 02, 04, 07, 08a, 08b | [Niigata Prefectural Road 35](https://commons.wikimedia.org/wiki/File:Niigata_Prefectural_Road_35.JPG) | Altomarina | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| 03 | [Speed 35 Sign](https://commons.wikimedia.org/wiki/File:Speed_35_Sign_(31131310246).jpg) | formulanone | [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/) |
| 05a, 05b, 06 | [Intersection-at-night](https://commons.wikimedia.org/wiki/File:Intersection-at-night.jpg) | 些細な日常 (nagahitoyuki.com) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| 09 | COCO 2017 val 28993（[Flickr の写真](http://farm6.staticflickr.com/5006/5355925412_5e33918131_z.jpg)） | Flickr の投稿者（COCO の記録に作者名はない。写真 ID 5355925412） | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) |

COCO のアノテーションは CC BY 4.0（COCO Consortium）。箱はモデル（Cosmos 3 Nano Reasoner）の出力で、正解ではありません。
