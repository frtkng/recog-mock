# MVP2 設計と選定理由 — Cosmos 3 Nano Reasoner による環境理解の一致性評価

作成: 2026-12-12（ブランチ `feature/mvp2-cosmos3-nano`）。実測結果は [results.md](results.md)、AWS 手順は [aws.md](aws.md)。
本書の「公式」は 2026-12-12 時点で参照した NVIDIA の資料（末尾の出典）を指す。**MVP2 は技術探索であり、Cosmos の正式採用を意味しない。**

## 1. 目的とスコープ

* 実カメラ画像と再構成・生成画像（NuRec など）を、同じモデル・同じ質問・同じ推論条件で**独立に**評価し、
  2D Grounding（BBox）と VQA の回答の差を人が確認できる環境を作る。
* 対象は静止画（PNG / JPEG）。動画、マルチカメラ、自動採点、自動合否判定、NuRec との統合、Alpamayo（MVP3）は対象外。
* 回答の精度そのものは完成条件ではない。モデルの能力と制約を早く把握することを優先する。

## 2. 推論基盤の選定

### 2.1 配布形態の比較

| 候補 | 内容 | 判断 |
|---|---|---|
| **Cosmos3 統合 NIM** `nvcr.io/nim/nvidia/cosmos3:2.2.0` | 1 つのイメージに Generator と Reasoner の 2 つのランタイム。`NIM_MODEL_TYPE=reasoner`・`NIM_MODEL_VARIANT=nano` で Nano Reasoner。OpenAI 互換 `/v1/chat/completions`。資料は 2026-12-02 更新 | **採用** |
| VLM NIM 1.7.0 の Cosmos 3 Reasoner `nvcr.io/nim/nvidia/cosmos3-reasoner:1.7.0` | Nano（8B）/ Super（32B）。L40S は FP8 のみ（BF16 はメモリ不足で非対応と明記） | NGC のコンテナページに **"End of Support"** の表示があるため不採用 |
| Hugging Face `nvidia/Cosmos3-Nano` + vLLM | 公開重み（OpenMDW-1.1）。vLLM 0.21 + `vllm-cosmos3`。公式に検証された精度は BF16 のみ | NIM に技術的・ライセンス上の問題がないため不採用（代替案として保持） |

**採用理由**: 最新でサポート中の公式 NIM、Reasoner と Nano の選択が環境変数だけ、OpenAI 互換で HTTP クライアントが単純、
L40S（compute capability 8.9）で動く精度の組合せがある。

### 2.2 モデル

* Reasoner（Generator ではない）を `NIM_MODEL_TYPE=reasoner` で明示する。**イメージの既定は Generator** なので省略しない。
* 変種は `nano`（ほかに `edge`・`super`）。
* **パラメータ数の表記が資料で異なる**: VLM NIM の資料は「Cosmos3-Nano (8B)」、Hugging Face の `nvidia/Cosmos3-Nano` は
  Generator を含む Mixture-of-Transformers 全体で「16B」。Reasoner 部分が 8B であることは、
  起動した NIM の `/v1/metadata`・`/v1/manifest` で確認する（結果は results.md）。
* モデル名は固定せず、公式例と同じく `/v1/models` の先頭 ID を使う。

### 2.3 精度（BF16 / FP8）

| 項目 | BF16 | FP8 |
|---|---|---|
| 統合 NIM の下限（Nano Reasoner） | VRAM 23.1 GiB・RAM 24 GiB・CC 8.0 | VRAM 23.1 GiB・RAM 17 GiB・CC 8.9 |
| NIM の既定 | CC 8.0〜8.8 | **CC 8.9〜9.x（L40S はこちら）** |
| VLM NIM 1.7.0 の L40S | 非対応（メモリ不足と明記） | 対応 |
| Hugging Face 版 | 唯一検証済み | 公式には未検証 |

**判断**: NIM の既定（L40S では FP8）で始める。g6e.xlarge の RAM（30 GiB）は FP8 の下限 17 GiB を満たし、BF16 の 24 GiB には余裕が少ない。
微細な視覚情報（文字・点灯状態）への FP8 の影響は未知なので、FP8 で動作を確認した後、余力があれば `NIM_PRECISION` で BF16 を比較する（任意）。
選ばれたプロファイルは起動ログ・`/v1/manifest` で確認し、`cosmos_mvp/ops/nim.conf` に固定する。

### 2.4 GPU とインスタンス

* 東京（ap-northeast-1）の g6e は 1a・1c で提供。G 系オンデマンドの vCPU 枠は東京 8、us-east-1・us-west-2 は 0（申請が必要）。
* **g6e.xlarge**（L40S 48GB・4 vCPU・RAM 32 GiB、$2.699/時）を採用。g6e.2xlarge（RAM 64 GiB、$3.252/時）は BF16 比較で RAM が足りない場合の候補。
  us-east-1 の g6e.xlarge は $1.861/時だが、枠の申請が必要で MVP1 の運用（東京）とも分かれるため見送った。
* L4（24 GB）・A10G（24 GB）は 23.1 GiB の下限を満たさない（24 GB ≒ 22.35 GiB）。
* ディスクは gp3 200 GB（DLAMI 約 50 GB、NIM イメージ 35.9 GB（実測）、モデルキャッシュ、アプリイメージ）。インスタンスストア（NVMe）は
  停止で消えるため、モデルキャッシュは EBS に置く。

## 3. アーキテクチャ

```
ブラウザ ──(SSM ポートフォワード)──> EC2 127.0.0.1:7860 ── app コンテナ（CPU、Gradio）
                                                             │ HTTP（COSMOS_NIM_URL=http://nim:8000）
                                                             └─> nim コンテナ（GPU、Cosmos3 NIM 2.2.0、127.0.0.1:8000）
                                                                   └ /opt/nim/.cache = ~/recog-mvp2/nim-cache（EBS、再利用）
```

* MVP1（`app/`）とは独立したパッケージ `cosmos_mvp/`。torch に依存しない。MVP1 からは純粋 Python の `app/metrics.py`
  （IoU・中心座標差）だけを**変更せずに**再利用する。MVP1 の Docker イメージには MVP2 を含めない。
* 層: `config`・`grounding`・`vqa`・`compare`（純粋）/ `client`（標準ライブラリの HTTP）・`images`（Pillow）・`store` /
  `evaluate`（1 枚・ペアの評価。UI 非依存）・`cli` / `ui`・`main`（Gradio のみ）/ `fake_nim`（開発用）。
* **CPU・GPU の分離**: アプリは GPU 不要。NIM の URL は `COSMOS_NIM_URL` で変えられるので、将来「CPU インスタンスのアプリ →
  別の GPU インスタンスの NIM」（構成 B）に移せる。今回は 1 台構成（A）。
* **Fake NIM**（`python -m cosmos_mvp.fake_nim`）: GPU なしでアプリを開発・テストするための標準ライブラリ製サーバ。
  モデル ID に `FAKE`、`/v1/metadata` に `"fake": true`、全回答に `[FAKE NIM]`。アプリは画面の赤帯・保存画像の赤帯・
  manifest の `"fake": true` で区別する。**Fake の結果を Cosmos の推論結果として扱わない。**

## 4. API・プロンプト・解析

### 4.1 リクエスト

* 1 リクエスト = ユーザーメッセージ 1 つ = **[画像（data URL）, テキスト]**（公式例と同じく画像が先）。会話履歴は持たない。
  実画像と生成画像は別々のリクエストで、互いの画像・回答を含まない。2 枚をまとめて比較させる方式は実装しない。
* 推論パラメータの既定は公式クックブック（`reasoner_cases.yaml` の defaults）の値:
  `max_tokens=4096, temperature=0.7, top_p=0.8, top_k=20, presence_penalty=0, repetition_penalty=1.0, seed=0`、
  `chat_template_kwargs.enable_thinking=false`（ON のとき `thinking_token_budget=512`）。UI・CLI で変更でき、manifest に記録する。
* seed を固定しても同一出力は保証されない前提で、反復実行（repeat）でばらつきを確認できるようにした。
* manifest には画像を含めない（画像はハッシュと解像度で識別）。

### 4.2 2D Grounding

* 公式のプロンプト例は "Locate the accurate bounding box of the load as a whole. Return a json."。
  既定テンプレートはこれに倣い、**対象がないときの答え方（`[]`）を追加した**:
  `Locate the accurate bounding box of every {target} in the image. Return a json. If there is no {target} in the image, return an empty json list [].`
  （UI・CLI で変更可。1 対象 = 1 リクエスト）
* 出力形式は公式 `grounding_boxes` スキーマ: `[{"bbox_2d": [x1, y1, x2, y2], "label": str}]`、整数、各軸 0〜1000 に正規化、原点は左上。
  画素への変換は `x / 1000 × 幅`、`y / 1000 × 高さ`（公式の可視化コードと同じ）。
* 解析は公式の規則: 最後の `</think>` より後ろで、最初の `[` / `{` から完結する JSON を取り出す。`bbox`・`box` などの別名と、
  リストを包んだオブジェクトも受け付ける。
* 0〜1000 の範囲外の座標は変換せず無効（画素座標の可能性があっても推測しない）。x1 ≥ x2 などは入れ替えず無効。
* **Confidence はモデルが返さないので作らない。**
* 状態の区別: `detected` / `none_detected`（有効な JSON で 0 件 = 正常な未検出）/ `absent_answer`（JSON なしで「ない」と答えた。キーワード判定）/
  `unable`（JSON なしで「判断できない」。キーワード判定）/ `parse_error` / `truncated`（出力が max_tokens に達し JSON が不完全。
  途中の箱は確認用に残し、件数に数えない。検証で箱の列挙が繰り返しになり上限に達した例があったため追加）/ `api_error`。
* 画像の向き: NIM は EXIF の向きを適用して推論する（検証で確認）。座標の変換・描画・サイズは表示上の向きで扱い、送るバイト列は変えない。
* 構造化出力（guided decoding）は選択式: `prompt`（既定、公式ノートブックと同じ）/ `schema`（公式スキーマ。**`minItems: 1` のため
  「ない」と答えられない**）/ `schema_allow_empty`（`minItems: 0` にした独自の変種）。

### 4.3 VQA

* 質問プリセットは `cosmos_mvp/presets/*.yaml`（仕様書 §8 の 8 カテゴリ・64 問）。ファイルを追加すればカテゴリが増え、コード変更は不要。
* 全質問に共通指示（見えないこと・判断できないことは推測せずそう答える、観察と推測を分ける）を付ける。
  ウインカー・ブレーキランプは「静止画で見える点灯状態のみ。illuminated / not illuminated / not visible / uncertain を使い、
  not visible・uncertain を not illuminated と書かない」、距離は「目安であり計測値ではない」を付ける。
* 編集したプリセットは自由質問として扱い（ID なし）、共通指示は付ける。回答は人が左右比較する。自動採点はしない。

## 5. 比較（実 vs 生成）

MVP1 の README §3 の約束を引き継ぎ、`app/metrics.py` をそのまま使う。

* Ground Truth は使わない。対象ごとの結果は `both` / `real_only` / `gen_only` / `neither`。エラー・回答不能・解析エラーは `excluded`（件数は表示）。
* **解像度が 1 画素でも違えば幾何指標を出さない**（`resolution_mismatch`）。拡大縮小・正規化で比較可能に見せない。
* 両方ちょうど 1 件のときだけ IoU（0 を含む）・中心座標差・面積比を出す。2 件以上は `ambiguous`。符号は**生成 − 実**。
* ペアは同じシーン・カメラ・時刻を写している前提（検証しない）。前提は画面と manifest に表示する。

## 6. 保存と再現性

1 回の実行 = `outputs/<run_id>/`（コンテナ内 `/app/outputs`、ホスト `~/recog-mvp2/outputs`）:
`manifest.json`（実行 ID・日時、入力の名前・SHA-256・解像度・任意メタデータ（Scene / Camera / Timestamp）、
NIM の URL・モデル ID・`/v1/metadata`・`/v1/manifest`・`/v1/version`、NIM イメージのタグと digest、推論パラメータ、
プロンプトとプリセット ID、全リクエスト（画像はハッシュに置換）と生レスポンス、解析済み BBox、回答、処理時間、エラー、
アプリの git SHA、GPU 情報、前提）、`boxes.csv`・`vqa.csv`・`comparison.csv`・`raw_responses.jsonl`、BBox 描画画像、zip。
「Saved runs」タブは保存済みの結果を**推論せずに**再表示する（`"source": "saved"`）。新規の推論とは表示で区別する。

## 7. ライセンス（区別して記録）

| 対象 | 条件 | 出典 |
|---|---|---|
| Cosmos3 NIM コンテナ | NVIDIA Software License Agreement と Product-Specific Terms for NVIDIA AI Products | NIM 資料 license.html、NGC コンテナページ |
| Cosmos 3 モデル | OpenMDW-1.1（商用・非商用とも可） | NIM 資料 license.html、Hugging Face モデルカード |
| cosmos-framework のソース | OpenMDW-1.1（リポジトリの LICENSE） | github.com/NVIDIA/cosmos-framework |
| セルフホスト | NVIDIA Developer Program で GPU 16 台まで無料（開発・研究・テスト）。本番は NVIDIA AI Enterprise | NIM 資料 overview.html |

モデルが商用利用可であっても、NIM コンテナの利用条件は別（上記の契約）。本 MVP は個人 AWS 上の技術検証で、本番・商用運用はしない。
起動した NIM は `/v1/license` とイメージ内の `/opt/nim/LICENSE`・`MODEL_LICENSE`・`NOTICE` を持つ。

## 8. セキュリティ

* NGC API キーは利用者が `recog-aws.sh ngc-key` で入力（非表示）し、SSM Parameter Store の SecureString に保存する。
  インスタンスロールはそのパラメータの `ssm:GetParameter` だけを持つ。ホストではイメージ取得時に `docker login --password-stdin` →
  取得後に `docker logout`。NIM 起動時は compose プロセスの環境変数で渡す。キーはチャット・Git・ログ・コマンド引数に出さない。
* アプリと NIM はホストの 127.0.0.1 のみに公開。SG のインバウンドは 0 件。Gradio の share は無効、テレメトリ無効。
* 入力画像は自分の NIM 以外に送らない（クライアントはプロキシを使わない）。
* NIM の外部通信: 公式資料では、通常の初回起動で nvcr.io と NGC のモデルストレージに接続する。テレメトリの記載は見当たらない。
  実測は results.md。
* 検証画像は公開ライセンスのもの（`cosmos_mvp/samples.py`、出典・ライセンスを記録）を実行時に取得し、リポジトリには入れない。

## 9. 判断の記録

| 日付 | 判断 | 理由 |
|---|---|---|
| 2026-12-12 | 統合 NIM 2.2.0 を採用、VLM NIM 1.7.0 は不採用 | 後者は NGC で End of Support 表示 |
| 2026-12-12 | 精度は NIM 既定（L40S で FP8） | L40S での BF16 は VLM NIM で非対応、RAM の余裕 |
| 2026-12-12 | 東京・g6e.xlarge・gp3 200 GB | G 系の枠が東京にのみある、最小構成、利用者の承認 |
| 2026-12-12 | Grounding は 1 対象 1 リクエスト、既定はプロンプト方式 + `[]` の指示 | 公式スキーマは「なし」を表せない。未検出と強制回答を区別するため |
| 2026-12-12 | 既定の推論パラメータは公式クックブックの値 | 公式の検証値に合わせる。ばらつきは反復で測る |
| 2026-12-12 | `recog-aws.sh` を設定で再利用（MVP1 の既定は不変） | 運用ルール（自動停止・SSM・connect）を共有し、重複を避ける |
| 2026-12-12 | 運用ファイルは `cosmos_mvp/ops/`（`deploy/` 名を避けた） | 機密情報検査（`tests/test_deploy_config.py`）が `deploy` を含むパスを対象外にするため |
| 2026-12-12 | `/v1/manifest` は全文を保存せず、選ばれたプロファイルのタグと SHA-256・サイズのみ | 全文 9.2 MB を毎回保存・表示して画面が 100 秒遅れた |
| 2026-12-12 | 出力が上限に達した Grounding は `truncated`（比較から除外） | 途中までの JSON から 1 件だけ取り出され、件数の差に見えた |
| 2026-12-12 | 画面には縮小 JPEG、zip には原寸 PNG | SSM トンネル経由の表示を軽くする |

## 出典（2026-12-12 参照）

* NIM for Cosmos: https://docs.nvidia.com/nim/cosmos/latest/ （overview / support-matrix / deployment / reasoning / api-reference /
  configuration / operations / release-notes / license）
* VLM NIM 1.7.0: https://docs.nvidia.com/nim/vision-language-models/1.7.0/ （support-matrix、release-notes、examples/cosmos-reason3/api）
* NGC: https://catalog.ngc.nvidia.com/orgs/nim/teams/nvidia/containers/cosmos3-reasoner
* cosmos-framework: https://github.com/NVIDIA/cosmos-framework （LICENSE、`.agents/skills/cookbooks/cosmos3/nim/examples/reasoner.py`・`reasoner_cases.yaml`）
* vLLM ノートブック: https://github.com/NVIDIA/cosmos/blob/main/skills/cosmos3-inference-reasoning/references/vllm.md
* Hugging Face: https://huggingface.co/nvidia/Cosmos3-Nano
* build.nvidia.com のモデルカード・デプロイページは JavaScript 描画で本文を取得できなかった（未確認）。
