# 証跡画像の出典とライセンス

このフォルダの `.jpg` は、下記の写真に MVP2 アプリが BBox とラベルを描画し縮小したもの（改変物）で、元の写真と同じライセンスで提供する。
元の写真はリポジトリに含めない（`python -m cosmos_mvp.samples fetch` が SHA-256 を検証して取得する）。

| 画像 | 元の写真 | 作者（表示） | ライセンス |
|---|---|---|---|
| `official_grounding__single.jpg` | [cosmos-framework cookbook asset grounding_2d.png](https://github.com/NVIDIA/cosmos-framework/blob/main/.agents/skills/cookbooks/cosmos3/reasoner/assets/grounding_2d.png) | NVIDIA | [OpenMDW-1.1](https://github.com/NVIDIA/cosmos-framework/blob/main/LICENSE) |
| `grounding_niigata_road__single.jpg`, `degrade_niigata_road_cover_full__generated.jpg` | [Niigata Prefectural Road 35](https://commons.wikimedia.org/wiki/File:Niigata_Prefectural_Road_35.JPG) | Altomarina | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| `grounding_seattle_street__single.jpg` | [More Door-Zone Sharrows, Seattle](https://commons.wikimedia.org/wiki/File:More_Door-Zone_Sharrows,_Seattle.jpg) | joshua_putnam from Pacific, WA, USA | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/) |
| `grounding_speed35__single.jpg`, `degrade_speed35_cover_full__generated.jpg`, `e2e_pair_screen.jpg` | [Speed 35 Sign (31131310246)](https://commons.wikimedia.org/wiki/File:Speed_35_Sign_(31131310246).jpg) | formulanone from Huntsville, United States | [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/) |
| `orientation_before_fix.jpg`, `orientation_after_fix.jpg` | [Intersection-at-night](https://commons.wikimedia.org/wiki/File:Intersection-at-night.jpg) | 些細な日常 (nagahitoyuki.com) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |

`degrade_*` は元の写真の一部を塗りつぶした加工画像に BBox を描いたもの。`e2e_pair_screen.jpg` は MVP2 の画面のスクリーンショット（右の画像はぼかし加工）。

JSON / Markdown:
`verify_summary.*` は `python -m cosmos_mvp.verify` の出力（実 NIM、2026-12-12、35 ケース・324 リクエスト）。
`e2e_real.json`（改善後）・`e2e_real_before_fix.json`（改善前）は実 NIM に対するブラウザ E2E、`e2e_fake_local.json` は Fake NIM に対するローカル E2E の結果。
渋谷の写真（shibuya_crossing）の画像は屋外広告の人物の顔が写るため含めない（数値は verify_summary に記録）。
