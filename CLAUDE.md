# CLAUDE.md — recog-mock 開発ガイド（Claude Code / 開発者向け）

このファイルは、新しい Claude Code セッションが**過去のチャット履歴なしで**作業を再開するための前提をまとめたものです。
現在の進捗・残課題は [HANDOVER.md](HANDOVER.md)、利用者向けの説明は [README.md](README.md)、
AWS 手順は [docs/deploy_ec2.md](docs/deploy_ec2.md)、検証結果は [docs/validation/index.html](docs/validation/index.html) を参照してください。

## 1. 目的と開発方針

* **目的**: 実カメラ映像と NuRec 生成映像に対する物体認識（`person`）の出力が、どれだけ一致するかを評価する。
  検出器は **RT-DETRv2-L**（`PekingU/rtdetr_v2_r50vd`、コミット SHA で固定）。用途は**オフライン評価**で、リアルタイム性は求めない。
* **方針**
  * PoC。不要な機能追加・過剰なインフラ（IaC など）は入れない。AWS は AWS CLI のスクリプトのみ（[scripts/aws/](scripts/aws/)）。
  * 既存の設計・テスト・検証結果を活かす。指標の意味を変える変更は、README §3 とテストを同時に更新する。
  * 結果は**実測のみ**を記録する。想定値・仮データを実測結果として書かない。未確認事項は未確認と明記する。
  * ドキュメントは日本語。UI・コード・CSV 列名は英語。

## 2. アーキテクチャ

```
ブラウザ ──(SSM ポートフォワード)──> EC2 127.0.0.1:7860 ──> Docker コンテナ (Gradio, GPU)
                                                           main.py → app/ui.py → app/pipeline.py
                                                                              ├─ app/detector.py (torch / transformers)
                                                                              ├─ app/media.py    (OpenCV / FFmpeg)
                                                                              └─ app/evaluator.py, metrics.py, alignment.py (純粋 Python)
```

* **評価ロジックは純粋 Python**（`config` / `metrics` / `evaluator` / `alignment` / `housekeeping`）。torch・Gradio なしで import / テストできる状態を保つ。
* **推論は 1 回だけ**。raw スコア下限 0.05 で推論した結果をキャッシュし、UI の Confidence 閾値はそのキャッシュへのフィルタ（再推論しない）。
* `ui.py` は Gradio の組み立てだけを行い、計算をしない。`pipeline.py` までは Gradio なしで呼べる（`scripts/smoke_test.py` が実例）。
* モデルは起動時に 1 回ロード。ロードしたスナップショットの SHA が固定値と違えば起動しない。

## 3. ディレクトリ構成

| パス | 内容 |
|---|---|
| `main.py` | エントリポイント（出力先の書込確認 → 古い出力の削除 → モデルロード → Gradio 起動） |
| `app/` | アプリ本体（上記アーキテクチャ参照）。`ui.py` の各部品には E2E 用の `elem_id` がある |
| `tests/` | pytest。`test_deploy_config.py` は Dockerfile / compose / 依存固定 / 機密情報混入の静的検査 |
| `scripts/smoke_test.py` | GPU / CPU スモークテスト（デプロイ判定） |
| `scripts/prepare_smoke_samples.py`, `make_sample_videos.py` | 固定公開画像（SHA-256 検証）からのサンプル動画生成 |
| `scripts/build_image.sh` | Docker ビルド（git SHA・uid/gid を埋め込む） |
| `scripts/ec2/` | GPU ホスト上の作業（`setup.sh` 構築・起動 / `app.sh` 起動停止 / `smoke.sh` デプロイ判定） |
| `scripts/aws/recog-aws.sh` | AWS 操作（利用者: connect / 管理者: check / up / deploy / smoke / tunnel / status / stop / start / down） |
| `scripts/ec2/autostop.sh` | 起動ごとの自動停止予約（既定 22:00 Asia/Tokyo。user-data と `setup.sh` が systemd に登録） |
| `scripts/e2e/` | E2E 入力生成・ブラウザ E2E（Playwright）・通信速度計測 |
| `docs/deploy_ec2.md` | AWS デプロイ手順・IAM・接続・トラブルシュート・課金 |
| `docs/validation/` | 検証レポート（`index.html`）と証跡（`results.json`, `assets/`） |
| `docs/aws.env.example` | 環境固有値のテンプレート。実値は git 管理外の `deploy/aws.env` |
| `constraints.txt` | イメージ内の全 Python パッケージの固定版（Dockerfile が `-c` で使用） |

## 4. 評価指標（定義の正本は README §3）

変更してはいけない約束事:

* **Ground Truth は使わない。** 「見落とし率」「誤検知率」という表現を UI・CSV・文書で使わない（`real_only` / `gen_only` と呼ぶ）。
* `neither`（両方未検出）と `out_of_range`（対応フレームなし）は**評価対象から除外**し、件数は必ず表示する。
* **Detection Retention Rate** = `both / (both + real_only)`。ほかに実・生成の検知率、評価対象率を出す。
* **Single Target Mode**（既定 ON）: 両方の検知がちょうど 1 件のフレームは、IoU 閾値に関係なく IoU（0 を含む）・中心座標差・Confidence 差を算出する。2 件以上は `ambiguous`。
* **解像度が 1 画素でも違うペアでは幾何指標（IoU・中心座標差・マッチング）を算出しない。** 正規化で比較可能に見せない。
* 符号はすべて **生成 − 実**。
* 時刻対応は CFR・同期済みを前提とし（検証しない）、前提を UI と manifest に必ず表示する。

## 5. 守るべき設計上の制約

* モデルは `app/config.py:PINNED_MODEL_REVISION`（40 桁 SHA）で固定。Dockerfile の `MODEL_REVISION` と一致させる（テストで検査）。
* 依存は `requirements*.txt`（直接依存）と `constraints.txt`（全パッケージ）で固定。ベースイメージは digest 固定。依存を変えたら GPU ホストでビルド後に `constraints.txt` を再生成する（ファイル冒頭のコメント参照）。
* Docker イメージは **GPU 必須**（`RECOG_REQUIRE_GPU=1`）。GPU がなければ終了コード 2 で止まり、**CPU にフォールバックしない**。
* コンテナは非 root、HF はオフライン（重みはイメージに焼き込み）、アプリはホストの `127.0.0.1` のみに公開。**インターネットに公開しない**（SG のインバウンド 0 件、SSM トンネルで接続）。
* イメージと `manifest.json` に app の git SHA を記録する。未コミットの変更でビルドしない（`scripts/build_image.sh`）。
* スクリプトから `docker compose run` を使うときは `-T` と `</dev/null` を付ける（付けないと標準入力を読み込み、後続のコマンドが消える）。
* **運用ルール**: インスタンスは利用者が `connect` で起動し、OS が毎日 22:00（遅い起動は 2 時間後）に自動停止する。
  自動停止は起動のたびに予約し、設定が不正でも無効にならないこと（`tests/test_autostop.py`）。
  `connect` は利用者向けの最小権限（docs/deploy_ec2.md §3.2）だけで動くこと。リモートコマンドを使わない。

## 6. テストの実行

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -c constraints.txt \
  --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple   # CPU 環境
python -m pytest -q -o addopts=""            # 全テスト（GPU 不要）
python scripts/prepare_smoke_samples.py && python scripts/smoke_test.py --device cpu   # CPU スモーク
```

GPU ホストでは `scripts/ec2/smoke.sh`（AWS からは `scripts/aws/recog-aws.sh smoke`）が、サンプル生成・GPU スモーク・イメージ内テストをまとめて実行します。
ブラウザ E2E は `scripts/e2e/browser_e2e.py`（手順は docs/deploy_ec2.md §7）。

## 7. セキュリティ上の注意

* **リポジトリは Public。** AWS 認証情報・アカウント ID・IAM ユーザー名・インスタンス ID・IP アドレス・SG/VPC/サブネット ID・社内情報・個人情報を含めない。
  環境固有値は `deploy/aws.env`（git 管理外）。`tests/test_deploy_config.py` が代表的なパターンを検査するが、画像（スクリーンショット）は目視で確認する。
* AWS 認証情報を読み出し・表示・記録しない（`~/.aws` を読まない、`aws configure list` を実行しない）。スクリプトは出力中の 12 桁の数字をマスクする。
* AWS リソースの作成・変更・削除、PC へのソフトウェア導入、`main` へのマージは**利用者の承認を得てから**行う。
* 検証データは公開ライセンスのもの（出典・ライセンスを記録）か自作のダミーに限る。識別可能な人物の顔が大きく写る画像はリポジトリに入れない。
* 画像・動画を外部 API に送信しない。

## 8. Done の基準

1. `python -m pytest -q -o addopts=""` が全件成功（新しい挙動にはテストを追加）。
2. 指標・UI・出力形式を変えた場合は README §3 / 該当文書を更新。
3. Docker / 依存 / デプロイに関わる変更は、GPU ホストで `scripts/ec2/smoke.sh` 全通過を確認（できない場合は未確認として HANDOVER.md に記載）。
4. コミット前に機密情報の混入を確認（`git diff --cached` と上記テスト）。作業ブランチにコミット・push し、`main` へのマージは承認後。
5. [HANDOVER.md](HANDOVER.md) の状況・残課題を更新。
