# recog-mock — RT-DETRv2-L 認識一致性評価アプリ

実カメラ映像と **NuRec 生成映像** に対する物体認識（`person` クラス）の出力が
どれだけ一致するかを評価する Web アプリです。
検出器は **RT-DETRv2-L**（`PekingU/rtdetr_v2_r50vd`）を固定で使用します。

推論・評価・描画はすべてローカルで完結し、画像や動画を外部 API に送信することはありません。

> UI・コード・CSV のカラム名は英語、ドキュメントは日本語です。

---

## 1. できること

| # | 要件 | 実装 |
|---|---|---|
| 1 | 静止画・MP4 のアップロード | 「Real vs generated」「Single input」両タブ。jpg/png/bmp/webp/tiff、mp4/mov/avi/mkv/webm |
| 2 | person の認識、BBox・Confidence 表示 | 画像・動画に BBox と信頼度を描画。実映像=青、生成映像=橙 |
| 3 | Confidence 閾値の変更 | スライダー。**再推論なし**で即時反映（§4 参照） |
| 4 | 実映像と生成映像の並列比較 | 左右 2 面の比較ビューア＋比較 MP4。相手側の BBox を細線で重畳 |
| 5 | 検知有無 / IoU / 中心座標差 / Confidence 差 | フレーム単位で算出し、系列全体を集計（§3） |
| 6 | 時系列グラフ | IoU・中心座標差・Confidence の 3 段グラフ＋検知ステータスのタイムライン（Plotly） |
| 7 | CSV・BBox 付き MP4 出力 | `frames.csv` / `summary.csv` / `detections.csv` / `manifest.json` / `comparison.mp4` |
| 8 | GPU 推論・起動時ロード | サーバ起動時に 1 回だけロード（`main.py`）。`--device auto\|cuda\|cpu` |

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
  pipeline.py    上記を束ねるオーケストレーション       ← UI 非依存
  ui.py          Gradio のみ（計算は一切しない）
main.py          エントリポイント（モデルロード → 起動）
```

`pipeline.py` までは Gradio なしで呼び出せます。`scripts/smoke_test.py` が実例です。

---

## 3. 評価指標の定義

### 3.1 フレームごとの判定

各サンプル時刻について、実映像・生成映像それぞれの検出（閾値適用後）を分類します。

| status | 意味 | 評価対象 |
|---|---|---|
| `both` | 両方が person を検出 | ✅ |
| `real_only` | 実映像のみ検出（= 生成映像が**見落とし**） | ✅ |
| `gen_only` | 生成映像のみ検出（= 生成映像の**誤検出**） | ✅ |
| `neither` | **両方とも未検出** | ❌ **除外** |
| `out_of_range` | 対応するフレームが存在しない／デコード不能 | ❌ **除外** |

**両方未検出（`neither`）を除外するのは意図的な設計です。**
人物が写っていない区間が長いほど「一致率」が水増しされてしまうため、
`neither` は一致の根拠として数えません。ただし *黙って捨てる* のではなく、
件数と除外理由を CSV・サマリ・グラフすべてに明示します。

### 3.2 指標

すべての比率の**分母は「評価対象サンプル数」**（`neither` と `out_of_range` を除いた数）です。

| 指標 | 定義 |
|---|---|
| `detection_agreement_rate` | `both` ÷ 評価対象 |
| `miss_rate` | `real_only` ÷ 評価対象（生成映像の見落とし率） |
| `false_detection_rate` | `gen_only` ÷ 評価対象（生成映像の誤検出率） |
| `count_agreement_rate` | 人数が一致したサンプルの割合 |
| `match_rate_within_both` | `both` のうち BBox が IoU 閾値以上で対応づいた割合 |
| `iou_*` | マッチしたペアの IoU（mean / median / min / max / p05 / p95） |
| `center_distance_*` | BBox 中心間のユークリッド距離（px） |
| `center_distance_norm_*` | 上記をフレーム対角長で正規化（**解像度が異なる場合はこちらを見る**） |
| `conf_diff_*` | **生成 − 実**の符号付き信頼度差 |
| `conf_abs_diff_*` | その絶対値 |

`center_dx` / `center_dy` / `conf_diff` の符号はすべて **生成 − 実** です。

### 3.3 対応づけ（マッチング）

複数人が写る場合、実映像と生成映像の検出を **IoU 降順の貪欲法で 1 対 1 に対応づけ**ます。
同点時は添字順で決めるため結果は完全に決定的です。
重なりが 0 のペアは IoU 閾値を 0 にしても対応づきません
（それは「最近傍中心でのマッチング」という別の問題だからです）。

「両方が人物を検出したが、BBox が IoU 閾値を満たさない」ケースは
`detected_but_unmatched` として**独立に集計**します。
検知有無は一致していて位置だけがずれている状態を、見落としと混同しないためです。

---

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

2 本の動画をフレーム番号で突き合わせると、fps や長さが違うだけで「別の瞬間」を
比較してしまいます。そのため本アプリは:

1. 両ストリームが実際に重なっている時間区間に、**共通タイムベース**（既定 = 2 本の fps の小さい方）を張り、
2. 各サンプル時刻に対して**各ストリームの最近傍フレーム**を選び、
3. 置いた仮定をすべて **findings** として UI に表示します。

検査項目: fps 差 / 長さ差 / フレーム数差 / 解像度差 / オフセット適用 / サブサンプリング率 /
対応フレームなしのサンプル数。警告は「Time correspondence check」パネルに出ます。

生成側の時刻ずれは **Time offset** （秒）で補正できます（正 = 生成映像が遅れている）。

> 解像度が異なる場合、px 単位の中心距離は比較できません。警告が出たら
> `center_distance_norm` 列、またはグラフの「正規化」チェックボックスを使ってください。

---

## 6. セットアップ

### 6.1 ローカル（GPU）

```bash
git clone https://github.com/frtkng/recog-mock.git
cd recog-mock
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python main.py --device cuda          # http://127.0.0.1:7860
```

### 6.2 ローカル（CPU・動作確認用）

```bash
pip install -r requirements.txt \
  --index-url https://download.pytorch.org/whl/cpu \
  --extra-index-url https://pypi.org/simple
python main.py --device cpu
```

CPU でも動作しますが、推論は 1 フレームあたり 0.6〜0.8 秒程度かかります（16 コア実測）。

### 6.3 Docker

```bash
docker build -t recog-mock .
docker run --gpus all -p 127.0.0.1:7860:7860 -v "$PWD/outputs:/app/outputs" recog-mock
# または
docker compose up --build
```

モデル重みはビルド時にイメージへ焼き込まれるため、実行時はネットワーク不要です
（`HF_HUB_OFFLINE=1` で完全に遮断できます）。

### 6.4 主なオプション

| オプション | 既定 | 説明 |
|---|---|---|
| `--host` | `127.0.0.1` | 待ち受けアドレス。公開は必ずリバースプロキシ／SSH トンネル経由で |
| `--port` | `7860` | |
| `--device` | `auto` | `auto` / `cpu` / `cuda` / `cuda:0` |
| `--batch-size` | `8` | 1 回の forward に渡すフレーム数 |
| `--require-gpu` | off | CPU にフォールバックしたら起動を中止（本番用） |
| `--auth user:pass` | なし | Basic 認証 |
| `--max-file-size` | `2gb` | アップロード上限 |

---

## 7. 使い方

1. **Real vs generated** タブで実映像と生成映像を 2 本アップロードします（画像 2 枚でも可）。
2. 必要なら評価レート（fps）・評価秒数・時刻オフセットを設定し、**Run evaluation**。
3. **Time correspondence check** で時刻対応の警告を確認します。
4. Confidence / IoU スライダーで閾値を調整します（即時反映）。
5. 時系列グラフと Side-by-side ビューアで、ずれている箇所を特定します。
6. **Export CSV + MP4** で成果物を書き出します。

### 出力ファイル（`outputs/<日時>_<タグ>/`）

| ファイル | 内容 |
|---|---|
| `frames.csv` | サンプル時刻ごとの判定と全指標（30 列） |
| `summary.csv` | 系列全体の集計値（metric / value 形式） |
| `detections.csv` | 検出 1 件 = 1 行の生データ |
| `manifest.json` | モデル・推論設定・評価設定・入力の SHA-256・ライブラリ版数・時刻対応の記録 |
| `comparison.mp4` | BBox 付き左右比較動画（静止画入力時は `comparison.png`） |

---

## 8. 再現性

`manifest.json` に以下を固定・記録します。

* モデル ID とリビジョン、`RT-DETRv2-L` の別名、クラス名から解決した `person` のラベル ID
* 入力解像度・前処理設定・デコーダクエリ数
* 固定 raw スコア下限（`0.05`）、dtype（fp32）、デバイス名
* 乱数シード、`cudnn.deterministic=True` / `cudnn.benchmark=False`
* torch / transformers / gradio / numpy などの版数、git コミット
* 入力ファイルの SHA-256、解像度、fps、フレーム数、長さ
* 評価設定（閾値・IoU 閾値・サンプリング fps・オフセット）と時刻対応の findings

`person` のラベル ID はマジックナンバーではなく、チェックポイントの `id2label` から
**クラス名で逆引き**しています（本モデルでは 80 クラス中 id=0）。

---

## 9. テスト

```bash
pip install -r requirements-dev.txt
pytest                      # 98 tests
```

比較ロジックのテストは **torch も OpenCV も Gradio も必要としません**（実行 ~1.5 秒）。

| ファイル | 対象 |
|---|---|
| `tests/test_metrics.py` | IoU（同一・接触・包含・退化）、中心座標差の符号、マッチングの 1 対 1 性・決定性・ゼロ重なり拒否、閾値フィルタ |
| `tests/test_evaluator.py` | 5 種の status 判定、**両方未検出の除外**、位置不一致の独立集計、パーセンタイル、CSV スキーマ |
| `tests/test_alignment.py` | fps / 長さ / 解像度 / フレーム数の不一致検出、オフセット、最終フレーム境界、サンプル数上限 |
| `tests/test_pipeline.py` | キャッシュからの再閾値化、デコード不能フレームの除外、短い生成映像での区間切り詰め |
| `tests/test_report.py` | CSV スキーマ、`None` の空セル化、manifest 往復、Markdown 整形 |

### 動作確認スクリプト

```bash
python scripts/make_sample_videos.py --image <人物が写った写真>.jpg --outdir samples
python scripts/smoke_test.py                 # CPU
python scripts/smoke_test.py --device cuda   # EC2 での GPU 確認
```

`smoke_test.py` はモデルロードから CSV/MP4 出力までを通しで実行し、
15 項目のアサーションを検証して失敗時に非ゼロ終了します（デプロイのゲートに使えます）。

---

## 10. セキュリティ / プライバシー

* **画像・動画は外部に送信しません。** 外向き通信はモデル重みの初回ダウンロードのみで、
  Docker ではビルド時に完了します。`HF_HUB_OFFLINE=1` で以後の通信を禁止できます。
* **Gradio の公開共有は無効**です。`share=False` を明示し、`GRADIO_ANALYTICS_ENABLED=False` と
  `HF_HUB_DISABLE_TELEMETRY=1` を import 前に設定してテレメトリも止めています。
* 既定の待ち受けは `127.0.0.1` です。EC2 では SSH トンネル経由での利用を推奨します（§ `docs/deploy_ec2.md`）。
* 認証が必要なら `--auth user:password`。ただし平文 HTTP では TLS 終端を必ず前段に置いてください。

---

## 11. AWS EC2 へのデプロイ

→ **[docs/deploy_ec2.md](docs/deploy_ec2.md)**（インスタンス選定、ドライバ、Docker、SSH トンネル、コスト、停止手順）

---

## 12. 既知の制約・未確認事項

本 MVP で **確認済み**のことと **未確認**のことを明示します。

### 確認済み（CPU 実機 / Python 3.12 / torch 2.15.0+cpu）

* RT-DETRv2-L のロードと `person` 検出、同一入力に対する出力の一致（決定性）
* 動画ペアの通し評価: 15 サンプル × 2 系統、一致率 80%、平均 IoU 0.981、見落とし 3 サンプル
* 閾値 0.5 → 0.3 の再評価が**再推論ゼロ・0 ms**で完了すること
* CSV 4 種・`manifest.json`・比較 MP4・左右比較 PNG の生成
* Gradio サーバの起動（モデルは待ち受け開始前にロード）と、HTTP 経由での
  動画比較／静止画比較／単体解析／エラー処理の各ハンドラ
* 98 件の pytest

### 未確認（この環境では検証できていません）

1. **GPU 推論** — 本機に NVIDIA GPU がなく、`--device cuda` 経路は未実行です。
   コードパスは `resolve_device()` と `--require-gpu` で明示していますが、
   EC2 上で `python scripts/smoke_test.py --device cuda` による確認が必要です。
2. **Docker イメージのビルド・実行** — 本機に Docker がないため未ビルドです。
   `Dockerfile` / `docker-compose.yml` はレビュー済みですが実行検証はしていません。
3. **FFmpeg による H.264 変換** — 本機に FFmpeg がなく、出力 MP4 は mp4v のままです
   （ブラウザ内プレビューで再生できない可能性があります。ダウンロードすれば再生可）。
   Docker イメージには FFmpeg を同梱しているため、そちらでの確認が必要です。
4. **AWS へのデプロイ実行** — 手順書は作成しましたが、実際の起動・課金は行っていません。
5. **ブラウザ上での操作** — ハンドラは HTTP API 経由で検証しましたが、
   実ブラウザでのスライダー操作・`gr.State` のセッション挙動は未確認です。
6. **実際の NuRec 生成映像** — 入手していないため、COCO 写真をパン＋劣化処理した
   合成ペアで検証しています。実データでの閾値や IoU 閾値の妥当性は再調整が必要です。
7. **長尺動画** — 検証は 3 秒・60 フレームです。フレーム書き出しはストリーミングで
   メモリ一定ですが、検出キャッシュはサンプル数に比例して増えます。

### 設計上の制約

* 評価対象は `person` クラスのみです（`InferenceConfig.target_class` で変更可）。
* 人物の**同一性追跡（tracking）は行いません**。対応づけはフレームごとに独立した IoU マッチングです。
* 時刻オフセットは**定数**です。ドリフト（時間とともに増えるずれ）には対応しません。
* UI はライトテーマ固定です（グラフの配色と背景を一致させるため）。
