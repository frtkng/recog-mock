# recog-mock — RT-DETRv2-L 認識一致性評価アプリ

実カメラ映像と **NuRec 生成映像** に対する物体認識（`person` クラス）の出力が
どれだけ一致するかを評価する Web アプリです。
検出器は **RT-DETRv2-L**（`PekingU/rtdetr_v2_r50vd`）を固定で使用します。

推論・評価・描画はすべてローカルで完結し、画像や動画を外部 API に送信することはありません。

> UI・コード・CSV のカラム名は英語、ドキュメントは日本語です。

| 文書 | 内容 |
|---|---|
| **[検証レポート（docs/validation/index.html）](docs/validation/index.html)** | AWS GPU（Tesla T4）上での動作検証の結果・画面・証跡。ブラウザで直接開けます |
| [docs/deploy_ec2.md](docs/deploy_ec2.md) | AWS への構築・デプロイ・Windows からの接続・削除の手順 |
| [HANDOVER.md](HANDOVER.md) | 現在の状況・残課題・別環境での再開手順 |
| [CLAUDE.md](CLAUDE.md) | 開発方針・守るべき制約・テスト・Done 基準（Claude Code / 開発者向け） |
| **[MVP2 推論結果レポート（docs/mvp2/report/index.html）](docs/mvp2/report/index.html)** | Cosmos 3 Nano Reasoner の全ケースの入出力（画像・プロンプト・回答・比較）。ブラウザで直接開けます |
| [docs/mvp2/](docs/mvp2/) | **MVP2**（ブランチ `feature/mvp2-cosmos3-nano`）: Cosmos 3 Nano Reasoner（NIM）による Grounding・VQA の一致性評価。設計・AWS 手順・検証結果 |
| **[MVP2.1 評価器検証レポート（docs/mvp2.1/report/index.html）](docs/mvp2.1/report/index.html)** | Cosmos を評価器として使える条件と対象の検証（再現性・プロンプト・解像度・劣化感度・RT-DETRv2-L との比較）。ブラウザで直接開けます |
| [docs/mvp2.1/](docs/mvp2.1/) | **MVP2.1**（ブランチ `feature/mvp2.1-evaluator-validation`）: 実験計画・データ・結果・[推奨設定](docs/mvp2.1/recommendation.md)・正解候補の確認表 |

> **MVP2（技術探索・開発中）**: `cosmos_mvp/` は MVP1 と独立したアプリ（GPU 不要の Gradio アプリ + 別コンテナの Cosmos3 NIM）。
> GPU なしで試すには `python -m cosmos_mvp.fake_nim` と `COSMOS_NIM_URL=http://127.0.0.1:8000 python -m cosmos_mvp.main`（出力は FAKE と表示）。
> CLI は `python -m cosmos_mvp.cli --help`。詳細は [docs/mvp2/design.md](docs/mvp2/design.md)。

---

## 1. できること

| # | 要件 | 実装 |
|---|---|---|
| 1 | 静止画・MP4 のアップロード | 「Real vs generated」「Single input」両タブ。jpg/png/bmp/webp/tiff、mp4/mov/avi/mkv/webm |
| 2 | person の認識、BBox・カテゴリ・Confidence 表示 | 画像・動画に BBox と「person 0.95」形式のラベルを描画（実映像=青、生成映像=橙）。検出表に label・confidence・座標 |
| 3 | Confidence 閾値の変更 | スライダー。**再推論なし**で即時反映（§4 参照） |
| 4 | 実映像と生成映像の並列比較 | 左右 2 面の比較ビューア＋比較 MP4。相手側の BBox を細線で重畳 |
| 5 | 検知有無 / IoU / 中心座標差 / Confidence 差 | フレーム単位で算出し、系列全体を集計（§3）。**Single Target Mode**（§3.4）と IoU マッチングの両方を算出 |
| 6 | 時系列グラフ | IoU・中心座標差・Confidence の 3 段グラフ＋検知ステータスのタイムライン（Plotly） |
| 7 | CSV・BBox 付き MP4 出力 | `frames.csv` / `summary.csv` / `detections.csv` / `manifest.json` / `comparison.mp4` |
| 8 | GPU 推論・起動時ロード | サーバ起動時に 1 回だけロード（`main.py`）。`--device auto\|cuda\|cpu`。Docker（AWS 向け）は GPU 必須 |

---

## 2. アーキテクチャ（評価処理と UI の分離）

評価ロジックは Gradio にも PyTorch にも依存しません。これにより GPU のない環境でも
比較ロジックを pytest で検証できます。

```
app/
  config.py      固定の推論設定と実行記録（manifest）   ← 純粋（stdlib のみ）
  metrics.py     IoU・中心座標差・信頼度差・マッチング  ← 純粋
  evaluator.py   フレーム判定と系列集計                 ← 純粋
  alignment.py   時刻対応の検査と共通タイムベース生成   ← 純粋
  media.py       動画 I/O・フレーム抽出・BBox 描画       ← OpenCV / FFmpeg
  detector.py    RT-DETRv2-L ラッパ（起動時ロード）      ← PyTorch / Transformers
  plots.py       Plotly 図                              ← Plotly
  report.py      CSV / JSON 出力・Markdown 整形
  housekeeping.py 出力先の書込確認・保持期間・アップロード削除方針 ← 純粋
  pipeline.py    上記を束ねるオーケストレーション       ← UI 非依存
  ui.py          Gradio のみ（計算は一切しない）
main.py          エントリポイント（モデルロード → 起動）
```

`pipeline.py` までは Gradio なしで呼び出せます。`scripts/smoke_test.py` が実例です。

### 実行環境の構成（AWS）

```
Windows のブラウザ ─ localhost:7860 ─ Session Manager トンネル ─ EC2 g4dn.xlarge (T4) 127.0.0.1:7860 ─ Docker（GPU 必須）
```

インバウンドを開けず、アプリはホストの `127.0.0.1` のみで待ち受けます。構築・デプロイ・削除は
`scripts/aws/recog-aws.sh`（AWS CLI）、ホスト上の操作は `scripts/ec2/*.sh` です（[docs/deploy_ec2.md](docs/deploy_ec2.md)）。

---

## 3. 評価指標の定義

> **Ground Truth は使いません。** 本ツールが測るのは「同じ検出器の出力が、実映像と生成映像でどれだけ一致するか」です。
> 実映像の検出結果も正解ではないため、「見落とし率」「誤検知率」とは**表現しません**。

### 3.1 フレームごとの判定

各サンプル時刻について、実映像・生成映像それぞれの検出（閾値適用後）を分類します。

| status | 意味 | 評価対象 |
|---|---|---|
| `both` | 両方が person を検出 | ✅ |
| `real_only` | 実映像でのみ検出（生成映像では未検出） | ✅ |
| `gen_only` | 生成映像でのみ検出（実映像では未検出） | ✅ |
| `neither` | **両方とも未検出** | ❌ **除外** |
| `out_of_range` | 対応するフレームが存在しない／デコード不能 | ❌ **除外** |

**両方未検出（`neither`）を除外するのは意図的な設計です。**
人物が写っていない区間が長いほど「一致率」が水増しされてしまうため、
`neither` は一致の根拠として数えません。ただし *黙って捨てる* のではなく、
件数と除外理由を CSV・サマリ・グラフすべてに明示します。

### 3.2 検知有無の指標

| 指標 | 定義 | 分母 |
|---|---|---|
| **`detection_retention_rate`** | `both` ÷ (`both` + `real_only`)。実映像で検知できた時刻のうち、生成映像でも検知できた割合 | 実映像で検知のあったサンプル |
| `real_detection_rate` | (`both` + `real_only`) ÷ 有効サンプル。実映像の検知率 | 有効サンプル（`out_of_range` 以外。`neither` を含む） |
| `gen_detection_rate` | (`both` + `gen_only`) ÷ 有効サンプル。生成映像の検知率 | 同上 |
| `evaluable_rate` | 評価対象サンプル ÷ 全サンプル。評価対象率 | 全サンプル |
| `detection_agreement_rate` | `both` ÷ 評価対象 | 評価対象（`neither`・`out_of_range` 除外） |
| `real_only_rate` | `real_only` ÷ 評価対象（**見落とし率ではない**） | 同上 |
| `gen_only_rate` | `gen_only` ÷ 評価対象（**誤検知率ではない**） | 同上 |
| `count_agreement_rate` | 人数が一致したサンプルの割合 | 同上 |

旧名 `miss_rate` / `false_detection_rate` は Ground Truth を前提とした誤解を招く名前のため、
CSV・UI からは削除しました（Python API では `real_only_rate` / `gen_only_rate` の別名として残しています）。

### 3.3 位置・信頼度の指標

| 指標 | 定義 |
|---|---|
| `iou_*` / `single_iou_*` | IoU（mean / median / min / max / p05 / p95） |
| `center_distance_*` | BBox 中心間のユークリッド距離（px） |
| `center_distance_norm_*` | 上記をフレーム対角長で割った値（**同一解像度での単位換算のみ**。解像度差を補正するものではない） |
| `conf_diff_*` | **生成 − 実**の符号付き信頼度差 |
| `conf_abs_diff_*` | その絶対値 |

`center_dx` / `center_dy` / `conf_diff` の符号はすべて **生成 − 実** です。

### 3.4 Single Target Mode（既定 ON）

対象人物が 1 名の評価シーンを想定したモードです。

| target_case | 条件 | 扱い |
|---|---|---|
| `single` | 実・生成ともに検知が**ちょうど 1 件** | **IoU 閾値に関係なく** IoU・中心座標差・Confidence 差を算出。**IoU = 0 も集計対象** |
| `ambiguous` | 両方検知したが、どちらかが **2 件以上** | 曖昧なケースとして区別し、Single Target の集計から除外（件数は表示） |
| `n/a` | `both` 以外 | 対象外 |

IoU マッチング（§3.5）では閾値未満のペアが集計から落ちるため、大きくずれた検知が平均 IoU を
良く見せてしまいます。Single Target Mode はこれを防ぎます（`n_single_target_iou_zero` で IoU=0 の件数も出力）。
UI のチェックボックスは**どちらを主表示にするか**だけを切り替え、両モードの値は常に算出・CSV 出力されます。

### 3.5 IoU マッチング（複数人の場合）

複数人が写る場合、実映像と生成映像の検出を **IoU 降順の貪欲法で 1 対 1 に対応づけ**ます。
同点時は添字順で決めるため結果は完全に決定的です。
重なりが 0 のペアは IoU 閾値を 0 にしても対応づきません。

「両方が人物を検出したが、BBox が IoU 閾値を満たさない」ケースは
`detected_but_unmatched` として**独立に集計**します。

### 3.6 解像度が異なる映像ペア（幾何指標の評価禁止）

実映像と生成映像の解像度が 1 画素でも異なる場合、**IoU・中心座標差・`center_distance_norm`・
BBox マッチングを一切算出しません**（CSV では空欄、`geometry_comparable=false`）。

解像度が違うということは、画角・クロップ・アスペクト比が違う可能性があり、座標の拡大縮小や
対角長での正規化では正しく比較できません。誤った正規化で「比較可能」と表示することを避けるため、
アスペクト比が同じでも禁止します。この場合も**検知有無と Confidence 差は評価**されます。
比較ビューアでも相手側 BBox の重ね描きを行いません。

## 4. 信頼度閾値の扱い（重要）

推論は常に**固定の raw スコア下限 `0.05`** で後処理し、その生の検出結果をフレーム番号ごとに
キャッシュします。UI の Confidence スライダーは、このキャッシュに対する**純粋なフィルタ**です。

* スライダーを動かしても**再推論は起きません**（実測 15 サンプルで 0 ms）。
* 同じ入力に対する数値が、操作の順番で変わることがありません。
* 時刻オフセットを変えた場合も、キャッシュ済みのフレームは再利用し、
  新たに必要になったフレームだけを推論します。

`0.05` は固定の推論設定の一部として `manifest.json` に記録されます。

---

## 5. 時刻対応の確認

### 5.1 前提条件（必須・ツールでは検証しません）

動画の時刻対応は次の前提の上に成り立ちます。**満たさない入力では結果が無意味になります。**

1. **固定フレームレート（CFR）であること。** フレーム i の時刻を `i / fps` として扱います。
   可変フレームレート（VFR）の動画は検出できず、誤ったフレーム同士を比較します。
   必要なら事前に `ffmpeg -i in.mp4 -vsync cfr -r <fps> out.mp4` 等で CFR に変換してください。
2. **同期済みであること。** 両動画の t=0 が同じ瞬間であること（定数の時刻オフセットのみ補正可能）。
   時間とともに増えるずれ（ドリフト）は補正しません。
3. コンテナが報告する fps・フレーム数（OpenCV のメタデータ）を正しいものとして扱います。

これらは UI の「Time correspondence check」、`manifest.json` の `alignment.preconditions` にも常に記載されます。

### 5.2 仕組み

1. 両ストリームが実際に重なっている時間区間に、**共通タイムベース**（既定 = 2 本の fps の小さい方）を張り、
2. 各サンプル時刻に対して**各ストリームの最近傍フレーム**を選び、
3. 置いた仮定をすべて **findings** として UI に表示します。

検査項目: fps 差 / 長さ差 / フレーム数差 / 解像度差 / オフセット適用 / サブサンプリング率 /
対応フレームなしのサンプル数。生成側の時刻ずれは **Time offset**（秒）で補正できます（正 = 生成映像が遅れている）。

解像度差がある場合は警告とともに幾何指標が無効化されます（§3.6）。

## 6. セットアップ

### 6.1 ローカル（GPU）

```bash
git clone https://github.com/frtkng/recog-mock.git
cd recog-mock
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -c constraints.txt
python main.py --device cuda          # http://127.0.0.1:7860
```

### 6.2 ローカル（CPU・動作確認用）

```bash
pip install -r requirements-dev.txt -c constraints.txt \
  --index-url https://download.pytorch.org/whl/cpu \
  --extra-index-url https://pypi.org/simple
python main.py --device cpu
```

新規 clone からこの手順で単体テスト 197 件・CPU スモークテストまで通ることを確認済みです（[証跡](docs/validation/assets/logs/fresh_clone_setup.log)）。

CPU でも動作しますが、推論は 1 フレームあたり 0.6〜0.8 秒程度かかります（16 コア実測）。

### 6.3 Docker（AWS GPU 向け・GPU 必須）

```bash
scripts/build_image.sh            # GIT_COMMIT / APP_UID / APP_GID を埋め込んでビルド（未コミット変更があれば拒否）
scripts/ec2/app.sh up             # docker compose up -d → healthy まで待つ（down / restart / status / logs も可）
scripts/ec2/smoke.sh              # デプロイ判定: サンプル生成 → GPU スモーク → イメージ内テスト
```

* イメージは **GPU 必須**です（`RECOG_DEVICE=cuda` / `RECOG_REQUIRE_GPU=1`）。GPU がなければ終了コード 2 で停止します。
  CPU で試す場合は Docker ではなく §6.2 の venv を使ってください。
* モデル重みは**固定コミット SHA** でビルド時に焼き込まれ、実行時は `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` で外部通信しません。
* アプリの Git コミット SHA（完全な 40 桁）をイメージに埋め込み、すべての `manifest.json` に記録します。
  `GIT_COMMIT` なし・短縮 SHA ではビルドが失敗します。

詳細は [docs/deploy_ec2.md](docs/deploy_ec2.md)。

### 6.4 主なオプション

| オプション | 既定 | 説明 |
|---|---|---|
| `--host` | `127.0.0.1` | 待ち受けアドレス。公開は必ずリバースプロキシ／SSH トンネル経由で |
| `--port` | `7860` | |
| `--device` | `auto` | `auto` / `cpu` / `cuda` / `cuda:0` |
| `--batch-size` | `8` | 1 回の forward に渡すフレーム数 |
| `--require-gpu` | off（Docker では on） | CUDA で動かなければ起動を中止。環境変数 `RECOG_REQUIRE_GPU=1` でも有効 |
| `--auth user:pass` | なし | Basic 認証 |
| `--max-file-size` | `2gb` | アップロード上限 |

| 環境変数 | 既定 | 説明 |
|---|---|---|
| `RECOG_OUTPUT_DIR` | `./outputs` | 出力先。起動時に書き込み可否を確認し、不可なら終了コード 3 |
| `RECOG_UPLOAD_TTL_SEC` | `86400` | アップロードファイルの保持秒数（Gradio キャッシュ）。0 で無効 |
| `RECOG_OUTPUT_RETENTION_DAYS` | `0` | > 0 なら起動時にそれより古い実行ディレクトリを削除。0 は保持 |
| `RECOG_MODEL_REVISION` | 固定 SHA | 上書きする場合も 40 桁のコミット SHA のみ受け付け |

---

## 7. 使い方

1. **Real vs generated** タブで実映像と生成映像を 2 本アップロードします（画像 2 枚でも可）。
   動画は**固定フレームレート・同期済み**であること（§5.1）。
2. 必要なら評価レート（fps）・評価秒数・時刻オフセットを設定し、**Run evaluation**。
3. **Time correspondence check** で時刻対応の警告を確認します。
4. Confidence / IoU スライダー、Single Target Mode の切替で調整します（即時反映・再推論なし）。
5. 時系列グラフと Side-by-side ビューアで、ずれている箇所を特定します。
6. **Export CSV + MP4** で成果物を書き出します。

### 出力ファイル（`outputs/<日時>_<タグ>/`）

| ファイル | 内容 |
|---|---|
| `frames.csv` | サンプル時刻ごとの判定と全指標（41 列。既存 30 列の後ろに `geometry_comparable`・`target_case`・`single_*` を追加） |
| `summary.csv` | 系列全体の集計値（metric / value 形式） |
| `detections.csv` | 検出 1 件 = 1 行の生データ |
| `manifest.json` | アプリの Git コミット SHA・モデルのリビジョン SHA・推論設定・評価設定・入力の SHA-256・ライブラリ版数・オフライン設定・時刻対応の記録と前提条件 |
| `comparison.mp4` | BBox 付き左右比較動画（静止画入力時は `comparison.png`） |

---

## 8. 再現性

`manifest.json` に以下を固定・記録します。

* モデル ID と **Hugging Face リビジョン（コミット SHA `282494075698cab9faa1096ae26856890030c817` に固定）**。
  `main` などのブランチ名は拒否します。ロード後、実際に読み込んだスナップショットの SHA が一致することを検証し、
  `resolved.model_revision_loaded` に記録します。Dockerfile の `MODEL_REVISION` も同じ値で、単体テストが一致を保証します
* **アプリの Git コミット SHA**（`app_git_commit`）。Docker ではビルド時に埋め込んだ値、それ以外では
  `git rev-parse HEAD` と未コミット変更の有無（`runtime.git.dirty`）
* `RT-DETRv2-L` の別名、クラス名から解決した `person` のラベル ID
* 入力解像度・前処理設定・デコーダクエリ数
* 固定 raw スコア下限（`0.05`）、dtype（fp32）、デバイス名
* 乱数シード、`cudnn.deterministic=True` / `cudnn.benchmark=False`
* torch / transformers / gradio / numpy などの版数、`HF_HUB_OFFLINE` 等のオフライン設定
* 入力ファイルの SHA-256、解像度、fps、フレーム数、長さ
* 評価設定（閾値・IoU 閾値・サンプリング fps・オフセット）と時刻対応の findings

* **依存ライブラリ**: 直接依存は `requirements*.txt`、間接依存を含む全 87 パッケージは `constraints.txt` で固定。
  Docker のベースイメージは digest で固定し、イメージ内テストがインストール済みの版と `constraints.txt` の一致を検査します

`person` のラベル ID はマジックナンバーではなく、チェックポイントの `id2label` から
**クラス名で逆引き**しています（本モデルでは 80 クラス中 id=0）。

---

## 9. テスト

```bash
pip install -r requirements-dev.txt
python -m pytest -q -o addopts=""   # 197 件成功・1 件スキップ（環境依存の 1 件。イメージ内でも同数）
```

比較ロジックのテストは **torch も OpenCV も Gradio も必要としません**（実行 ~1.5 秒）。

| ファイル | 対象 |
|---|---|
| `tests/test_metrics.py` | IoU（同一・接触・包含・退化）、中心座標差の符号、マッチングの 1 対 1 性・決定性・ゼロ重なり拒否、閾値フィルタ |
| `tests/test_evaluator.py` | 5 種の status 判定、**両方未検出の除外**、位置不一致の独立集計、パーセンタイル、CSV スキーマ |
| `tests/test_alignment.py` | fps / 長さ / 解像度 / フレーム数の不一致検出、オフセット、最終フレーム境界、サンプル数上限 |
| `tests/test_pipeline.py` | キャッシュからの再閾値化、デコード不能フレームの除外、短い生成映像での区間切り詰め |
| `tests/test_report.py` | CSV スキーマ、`None` の空セル化、manifest 往復、Markdown 整形 |
| `tests/test_single_target.py` | Single Target Mode：IoU 閾値未満・IoU=0 の算入、複数検知の `ambiguous` 区別、CSV 列 |
| `tests/test_resolution_guard.py` | 解像度差での幾何指標の禁止（同アスペクト比も含む）、重ね描きなし、警告文言 |
| `tests/test_rates.py` | Detection Retention Rate・各検知率・評価対象率、Ground Truth を前提とした文言の排除、時刻対応の前提条件 |
| `tests/test_provenance.py` | モデルリビジョンの SHA 固定と検証、アプリ Git SHA の取得元、manifest への記録 |
| `tests/test_housekeeping.py` | 出力先の書込確認、保持期間による削除、アップロード TTL、中間ファイル削除、サンプル画像の SHA-256 検証 |
| `tests/test_deploy_config.py` | Dockerfile/compose の静的検査（SHA 一致・GPU 必須・オフライン・権限）、依存の固定（`constraints.txt`・digest）、E2E 用 `elem_id`、AWS アカウント固有値の混入検出 |

既存 98 件のうち `test_normalised_distance_uses_the_real_stream_frame_size` は、実 300×400 と生成 640×480
という**解像度の異なる**ペアで幾何指標が出ることを前提にしており、要件「解像度差での幾何評価禁止」と矛盾するため、
生成側も 300×400 にする fixture の修正のみ行いました（検証内容＝正規化は実映像サイズ基準、は不変）。

### 動作確認スクリプト

```bash
python scripts/prepare_smoke_samples.py      # 固定 URL の公開画像を取得・SHA-256 検証し samples/ に動画ペアを生成
python scripts/prepare_smoke_samples.py --image <承認済みの人物写真>.jpg   # 閉域ではこちら
python scripts/smoke_test.py                 # CPU
python scripts/smoke_test.py --device cuda   # AWS での GPU 確認（GPU でなければ FAIL）
```

ブラウザでの E2E（Playwright）・通信速度の計測・検証レポートの生成は `scripts/e2e/` にあります
（`make_inputs.py` / `browser_e2e.py` / `tunnel_speed.py` / `sanitize_evidence.py` / `build_report.py`。手順は docs/deploy_ec2.md §7.4）。

`smoke_test.py` はモデルロードから CSV/MP4 出力までを通しで実行し、
21 項目（GPU 指定時 22 項目）のアサーションを検証して失敗時に非ゼロ終了します（デプロイのゲートに使えます）。

---

## 10. セキュリティ / プライバシー / データの取り扱い

* **画像・動画は外部に送信しません。** Docker イメージはモデル重みを焼き込み、`HF_HUB_OFFLINE=1` /
  `TRANSFORMERS_OFFLINE=1` で実行時の外部通信を行いません。venv 運用では初回のみ重みを取得します。
* **Gradio の公開共有は無効**です（`share=False`、`GRADIO_ANALYTICS_ENABLED=False`、`HF_HUB_DISABLE_TELEMETRY=1`）。
* 既定の待ち受けは `127.0.0.1` です。AWS ではポートフォワード経由で利用します。
* **アップロードファイル**: Gradio キャッシュ（Docker では `/tmp/gradio`）に置かれ、`RECOG_UPLOAD_TTL_SEC`
  （既定 24 時間）経過で自動削除、サーバ停止時にも削除されます。
* **中間ファイル**: MP4 書き出し時の一時ファイルは成否にかかわらず書き出し完了時に削除します。
* **出力**: `outputs/` は成果物として保持します。`RECOG_OUTPUT_RETENTION_DAYS` を設定すると起動時に古い実行ディレクトリ
  （`YYYYMMDD-HHMMSS_*` のみ）を削除します。起動時に書き込み権限を確認し、不可なら推論前に終了します。
* **AWS アカウント固有の情報はリポジトリに含めません**（`docs/aws.env.example` のプレースホルダのみ）。
  単体テストがアカウント ID・アクセスキー ID などの混入を検出します。

## 11. AWS EC2 へのデプロイ

```bash
cp docs/aws.env.example deploy/aws.env && $EDITOR deploy/aws.env   # 環境固有値（git 管理外）
scripts/aws/recog-aws.sh check            # 読み取りのみの事前確認
scripts/aws/recog-aws.sh up --yes         # IAM / SG（インバウンド 0 件）/ g4dn.xlarge を作成
scripts/aws/recog-aws.sh deploy && scripts/aws/recog-aws.sh smoke
scripts/aws/recog-aws.sh connect          # 停止中なら起動して接続。Windows のブラウザで http://localhost:7860
scripts/aws/recog-aws.sh down --yes       # 削除と残存確認
```

**運用ルール**: インスタンスは普段は停止。使う人が `connect` で起動・接続し（停止中からでもコマンド 1 回）、
**毎日 22:00（日本時間）に自動停止**します（21:30 以降・早朝の起動は 2 時間後）。画面上部に停止予定時刻を表示します。

手順・IAM 権限（管理者／利用者）・ネットワーク・Windows からの接続・トラブルシュート・課金は **[docs/deploy_ec2.md](docs/deploy_ec2.md)**。

> **社内 AWS の認証・接続方法は未確定です。** スクリプトは認証を扱わず、環境固有値は `deploy/aws.env` に分離しています。

---

## 12. 検証状況と既知の制約

**2026-12-02、個人 AWS アカウントの g4dn.xlarge（Tesla T4）で検証済み**（[検証レポート](docs/validation/index.html)）:
Windows の Edge からの静止画・MP4 のアップロード → GPU 推論 → BBox・カテゴリ・Confidence の表示、動画・画像ペアの一致性評価、
閾値変更（再推論なし）、CSV・manifest・BBox 付き MP4 のダウンロードまで、ブラウザ E2E 64/64・GPU スモーク 22/22。
1080p・30 fps・20 秒の推論は約 38 秒（59 ms/フレーム）。

**2026-12-03、運用ルール（`connect` で起動・22:00 に自動停止）も同じ環境で確認済み**（レポート §20）:
停止中から `connect` 1 回で利用可能、停止予定時刻の画面表示、予定時刻での自動停止と次回起動時の再予約、
利用者用の最小権限ポリシー（IAM ポリシーシミュレータ）、起動直後の推論の遅さの解消（起動時のウォームアップ）。

**主な未確認事項**（全体はレポート §18 と [HANDOVER.md](HANDOVER.md)）: 実際の NuRec 生成映像・長尺・高解像度の入力、
人が画面を操作する確認（今回は Edge の自動操作）、社内 AWS の認証・ネットワーク（Session Manager が使えるか）、
利用者用の最小権限ポリシーを付けた実ユーザーでの `connect`、Linux 版 Session Manager plugin の署名検証。

### 設計上の制約

* 評価対象は `person` クラスのみです（`InferenceConfig.target_class` で変更可）。
* 人物の**同一性追跡（tracking）は行いません**。対応づけはフレームごとに独立です。
* 時刻オフセットは**定数**です。ドリフトには対応しません。
* 解像度の異なるペアでは幾何指標を算出しません（§3.6）。比較したい場合は、生成側を実映像と**同じ解像度・同じ画角**で出力してください。
* Ground Truth がないため、検知の正否（見落とし・誤検知）は判定しません。
* UI はライトテーマ固定です（グラフの配色と背景を一致させるため）。
