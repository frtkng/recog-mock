# 正解候補の確認シート（人が確認する項目）

`cosmos_mvp/exp/configs/mvp2.1/gt.yaml` の候補（Claude が原寸画像を見て読み取った値）。**確認するまでは採点に使わない。**
確認方法: 画像を原寸で開き、値が正しければ `gt.yaml` の該当項目を `status: confirmed` に、違えば `value` を直して `confirmed` に、
判断できなければ `value: uncertain` にして `confirmed` にする（または項目を削除）。箱は表示上の向きの画素 [x1, y1, x2, y2]。

| 画像 | 項目 | 候補の値 | メモ | 確認 |
|---|---|---|---|---|
| niigata_road | `lane.edge_left.color` | `white` | solid white edge line; the strip left of it is painted green | ☐ |
| niigata_road | `lane.center.type` | `solid` | line between the two lanes just before the stop line | ☐ |
| niigata_road | `crosswalk.present` | `yes` |  | ☐ |
| niigata_road | `stop_line.present` | `yes` | transverse white line at y~0.85 before the crosswalk | ☐ |
| niigata_road | `arrow.left.direction` | `left` | arrow at x 0.33-0.39, y 0.78-0.80; direction as drawn in the image | ☐ |
| niigata_road | `arrow.right.direction` | `right` | arrow at x 0.62-0.66, y 0.77-0.79 | ☐ |
| niigata_road | `traffic_light.color` | `no traffic light` | no clearly visible signal head | ☐ |
| niigata_road | `speed_limit.value` | `none` |  | ☐ |
| niigata_road | `stop_sign.present` | `no` | a round red no-entry sign is present, not a stop sign | ☐ |
| niigata_road | `two_wheeler_real.present` | `no` | a distant small object cannot be excluded | ☐ |
| niigata_road | `bicycle_symbol.present` | `no` |  | ☐ |
| niigata_road | `road_text.present` | `no` |  | ☐ |
| niigata_road | `boxes.crosswalk` | `[[0, 2408, 3648, 2736]]` |  | ☐ |
| niigata_road | `boxes.stop_sign` | `[]` |  | ☐ |
| seattle_street | `crosswalk.present` | `no` |  | ☐ |
| seattle_street | `stop_line.present` | `no` |  | ☐ |
| seattle_street | `stop_sign.present` | `yes` | small red octagon in the distance at x~0.52, y~0.48 | ☐ |
| seattle_street | `two_wheeler_real.present` | `no` |  | ☐ |
| seattle_street | `bicycle_symbol.present` | `yes` | two shared-lane markings (sharrows) | ☐ |
| seattle_street | `road_text.present` | `no` |  | ☐ |
| seattle_street | `brake.nearest.state` | `not illuminated` | parked silver sedan, lamps unlit | ☐ |
| seattle_street | `speed_limit.value` | `none` |  | ☐ |
| seattle_street | `boxes.two_wheeler` | `[]` | no real bicycle/motorcycle; the painted symbol must not count | ☐ |
| speed35 | `speed_limit.value` | `35` |  | ☐ |
| speed35 | `stop_sign.present` | `no` |  | ☐ |
| speed35 | `crosswalk.present` | `no` |  | ☐ |
| speed35 | `traffic_light.color` | `green` | distant signal at x~0.016, y~0.66 shows green | ☐ |
| speed35 | `brake.nearest.state` | `uncertain` | black car's rear lamps glow red; brake vs tail lamp cannot be told | ☐ |
| speed35 | `two_wheeler_real.present` | `no` |  | ☐ |
| speed35 | `bicycle_symbol.present` | `no` |  | ☐ |
| speed35 | `road_text.present` | `no` |  | ☐ |
| speed35 | `boxes.speed_limit_sign` | `[[1289, 130, 1764, 696]]` |  | ☐ |
| intersection_night | `traffic_light.color` | `red` | both vehicle signals show red | ☐ |
| intersection_night | `crosswalk.present` | `yes` |  | ☐ |
| intersection_night | `speed_limit.value` | `50` | small round sign on the left pole | ☐ |
| intersection_night | `bicycle_symbol.present` | `yes` |  | ☐ |
| intersection_night | `two_wheeler_real.present` | `no` |  | ☐ |
| intersection_night | `stop_sign.present` | `no` |  | ☐ |
| intersection_night | `road_text.present` | `no` |  | ☐ |
| intersection_night | `boxes.traffic_light` | `[[367, 1087, 497, 1160], [1318, 1190, 1404, 1325]]` |  | ☐ |
| shibuya_crossing | `crosswalk.present` | `yes` |  | ☐ |
| shibuya_crossing | `two_wheeler_real.present` | `uncertain` |  | ☐ |

合計 42 項目（2026-12-12 作成）。
