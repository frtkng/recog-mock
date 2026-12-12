# MVP2.1 実験計画 — Cosmos 3 Nano Reasoner の評価器としての妥当性

作成: 2026-12-12（ブランチ `feature/mvp2.1-evaluator-validation`、起点タグ `mvp2-verified`）。
目的は、NuRec の品質評価器として**どの条件で、どの評価対象に Cosmos 3 Nano Reasoner を使えるか**を実測で明らかにすること。
実験の設定はすべて機械可読なファイル（`cosmos_mvp/exp/configs/mvp2.1/*.yaml`）にあり、ここに書いた件数は
`python -m cosmos_mvp.exp plan ...` の出力から転記した。結果は [results.md](results.md)、データと正解は [dataset.md](dataset.md)。

## 1. 仮説と対応する実験

| 仮説 | 内容 | 実験 |
|---|---|---|
| H1 推論パラメータ | 評価用途に合わせた推論パラメータで、精度を大きく落とさずに再現性を改善できる | A1（temperature）、A2（実行順序）、A3（seed）、A4（再起動直後） |
| H2 プロンプト | 質問形式・選択肢・対象の限定・構造化出力で、幻覚と曖昧さを減らせる | B_vqa_formats、B_grounding |
| H3 入力解像度 | 解像度・ROI の設定で、小物体・区画線・標識・信号の認識が改善する | C_resolution、C_server_resize、C_roi |
| H4 推論方式 | Thinking・量子化・推論サーバ設定が精度と再現性に影響する | D_thinking、A4（KV キャッシュ再利用・投機的デコーディングの OFF） |
| H5 劣化感度 | 適切な条件で、画像の変化を評価器自身のばらつきと区別して検出できる | E1〜E3、E5、E6 |
| H6 専用認識器との補完 | Cosmos と RT-DETR は得意領域が異なり、併用で評価範囲と信頼性が上がる | V_coco + RT-DETRv2-L（実験 F、CPU で実行） |

## 2. 方針

* 原則として一度に 1 要因だけ変える（各実験の `conditions` / `variants` が 1 要因）。影響が大きい要因だけ組み合わせを見る。
* ベースラインは MVP2 の実測設定: temperature 0.7、top_p 0.8、top_k 20、seed 0、presence_penalty 0、repetition_penalty 1.0、
  max_tokens 4096、thinking OFF、NIM `cosmos3:2.2.0`（digest 固定）、プロファイル `9d6923ee…`（ModelOpt FP8 + DFlash）。
* B 以降の基準は temperature 0.0（A の結果で不適切と分かれば変更する）。
* 設定を選ぶ画像（tuning: MVP2 の 5 枚 + 公式サンプル）と、確認する画像（validation: COCO 16 枚）を分ける。
  反復回数と独立した画像数を区別し、少数のため結論は探索的なものとして扱う。
* 正答率は、人が確認した正解（`confirmed`）と公開アノテーション（`public`、COCO）だけで計算する。
  Claude の目視による候補（`candidate`）は採点に使わない（[dataset.md](dataset.md)）。回答不能は除外せず、
  「全件に対する正答率」と「回答できたものに限った正答率」を分けて示す。
* 自由回答は、質問ごとの回答型（選択肢・yes/no・色・数値・JSON）に正規化してから比べる（`cosmos_mvp/exp/normalize.py`）。

## 3. 実験条件とリクエスト数

| 実験 | 内容 | 件数 |
|---|---|---|
| A1_temperature | MVP2 の質問 21 件 × temperature {0.0, 0.1, 0.3, 0.7} × 5 回（同じ質問を連続） | 420 |
| A2_order | 同じ質問群 × {0.0, 0.7} × 5 回（ほかの質問を挟む順） | 210 |
| A3_seed | 同じ質問群 × seed {1〜4} × {0.7, 0.0} × 1 回 | 168 |
| A4_restart ×3 | NIM 再起動直後に 2 巡（1 巡目 = 起動後最初の要求）。NIM 設定: 既定 / KV キャッシュ再利用 OFF / 投機的デコーディング OFF | 84 × 3 |
| B_vqa_formats | 13 問 × 該当画像（計 34 組）× 形式 {b1 自由, b2 選択, b3 JSON, b3s JSON スキーマ強制, b4 根拠限定の選択} × 3 回 | 510 |
| B_grounding | 対象 7 種（不在の対象・消去した対象を含む）× テンプレート {g1, g2, g3, g3s} × 3 回 | 120 |
| C_server_resize | `mm_processor_kwargs.size` がリクエストで効くかの確認（2.2.0 の資料に記載なし） | 30 |
| C_resolution | 長辺 {原寸, 1920, 1280, 640} px × 18 組 × 3 回 | 216 |
| C_roi | 固定 ROI（路面・標識周辺・信号周辺・遠方）vs 全体 | 162 |
| D_thinking | thinking OFF / ON × 18 組 × 3 回 | 108 |
| E1_blur | ガウスぼかし σ {0, 1, 2, 4, 6, 8, 10, 16} px × 10 組 × 3 回 | 240 |
| E2_fade | 区画線・停止線のかすれ（濃度 50 / 80 / 100%、断続化、左端線、停止線） | 96 |
| E3_occlusion | 速度標識の遮蔽 {10, 25, 50, 75, 100}% × {黒塗り, 周囲色の塗り, 背景補完（inpaint）} | 96 |
| E5_color | 信号の赤→緑、左端線の白→黄、彩度 0 | 18 |
| E6_controls | 対照: 再エンコード（JPEG 95、EXIF 正規化を含む）、背景のみの変更、元画像の反復 | 90 |
| V_coco | COCO 16 枚: 人物・信号の有無 + 人物・車・信号・車両の Grounding（g1 / g3）× 3 回 | 432 |
| **合計** | | **3,168** |

## 4. GPU 時間・費用・中断条件

* 推論時間の見積もり（MVP2 の中央値: Grounding 1.47 秒、VQA 0.21 秒）: 約 34 分。NIM の起動（約 5 分）・再起動 4 回（各約 4〜5 分）・
  結果の取得を含めて **GPU 稼働は約 1.5 時間**（目標 2 時間以内）。
* 費用: g6e.xlarge $2.699/時 × 約 1.5 時間 ≈ **$4**（EBS は停止中も約 $19.2/月）。既存の環境を再利用し、新しいリソースは作らない。
* **中断条件**: GPU 稼働が 2 時間を超える見込みになったとき（残りは次回）、1 つの実験で API エラーが 5% を超えたとき、
  NIM が起動・再起動後 15 分で準備完了にならないとき、認証情報の漏れの兆候があったとき。
* 実験 D の BF16 プロファイルは今回の初期実験に含めない（新しいモデルのダウンロード約 16 GB と RAM 24 GiB の下限があり、
  必要性を A〜E の結果で判断する）。RT-DETR（実験 F）は手元の CPU で実行し、GPU 時間を使わない。

## 5. 実行手順（GPU ホスト）

```bash
export RECOG_AWS_ENV=deploy/aws-mvp2.env
scripts/aws/recog-aws.sh start && scripts/aws/recog-aws.sh deploy     # 停止中のインスタンスを起動し、最新版を配置
scripts/aws/recog-aws.sh run -c 'cd ~/recog-mock && S=cosmos_mvp/ops/ec2/stack.sh &&
  $S run python -m cosmos_mvp.samples fetch --dir /app/outputs/samples && $S run python -m cosmos_mvp.exp fetch'
# 例: 1 実験（中断しても同じコマンドで続きから）
scripts/aws/recog-aws.sh run -c 'cd ~/recog-mock && cosmos_mvp/ops/ec2/stack.sh run python -m cosmos_mvp.exp run A1_temperature --label default'
# NIM 設定の切り替え（A4）
scripts/aws/recog-aws.sh run -c 'cd ~/recog-mock && S=cosmos_mvp/ops/ec2/stack.sh &&
  $S nim-env NIM_ENABLE_KV_CACHE_REUSE=false && $S up && $S wait-nim 1200'
```

結果は `~/recog-mvp2/outputs/exp/<実験>/<ラベル>/`（`results.jsonl` は 1 リクエストごとに追記。停止しても残る）。

## 6. 実施時の変更（2026-12-12）

* **追加した実験**: A5_reppen（temperature 0.0 で見つかった列挙の繰り返しへの対策、96 件）、D2_think_prompt（ネイティブの Thinking 指定が
  効かなかったため、プロンプトでの指示を確認、42 件）、E1b_blur_g1（E1 の Grounding を g3 から g1 に替えて再実施、72 件）。合計 3,378 件。
* **Grounding のテンプレート**: E1 で g3 が元画像の速度標識・横断歩道に [] を返したため、E3・E6・C・D の Grounding を MVP2 の g1 に替えた。
* **GPU 時間**: 22:00 の自動停止を利用者の指示で取り消し、2 時間 3 分（目標 2 時間を約 3 分超過）で全実験を終えて停止した。
* **E2 の中央線の入力が不完全**だったことを集計後に発見した（[results.md](results.md) §6.2）。修正した入力 `center2_*` を `E2_fade.yaml` に追加した（未実行）。
  同じラベルで `run` すると未実行の `center2_*` だけが走る（48 件）。
* **解析の修正**: 打ち切りの応答を IoU の比較から除外した（results §8）。
