# AWS EC2 GPU 環境へのデプロイ手順

`recog-mock` を AWS EC2 の GPU インスタンスで動かす手順です。

> ⚠️ **この手順は AWS 上では未実行です。** 実際の AWS リソース作成・課金は行っていません。
> ローカル（CPU / Docker なし）で確認済みの範囲は §11 に明記しています。
> 初回デプロイ時は §6 のスモークテスト（`--device cuda`）まで必ず通してください。

---

## 0. 認証・接続方法（社内 AWS：未確定）

**社内 AWS 環境における認証方式と、インスタンスへの接続方式は未確定です。**
本リポジトリでは特定の方式を前提にせず、**社内標準に従う**構成にしています。

| 項目 | 状態 | 本書での扱い |
|---|---|---|
| AWS への認証（SSO / IAM Identity Center / 一時クレデンシャル等） | **未確定** | 社内標準に従う。本書のコマンドは `AWS_PROFILE` が設定済みである前提 |
| インスタンスへの接続（SSH / SSM Session Manager / 踏み台等） | **未確定** | §7 に SSH と SSM の両例を記載。どちらを使うかは社内標準に従う |
| アカウント ID・サインイン URL・VPC/サブネット・SG ID | 環境固有 | **リポジトリに書かない。** `docs/aws.env.example` をコピーした `deploy/aws.env`（git 管理外）に記入 |
| IAM 権限（EC2 起動・SG 作成など） | **未確定** | 社内の権限申請手順に従う |

### 認証情報の取り扱いルール

* **アクセスキー・パスワード・アカウント ID をリポジトリ、チャット、チケットに書かないでください。**
  本リポジトリは public です。
* 長期アクセスキー（`AKIA...`）は使わず、社内標準が許す範囲で **SSO などの一時クレデンシャル**を使ってください。
* 過去に平文で共有された認証情報があれば、使用有無にかかわらずローテーションしてください。
* `.gitignore` で `*.env` / `.aws/` / `*.pem` / `*.tfvars` / `credentials*` / `secrets*` を除外し、
  `tests/test_deploy_config.py` がアカウント ID・アクセスキー ID・インスタンス ID らしき値の混入を検出します
  （仕組みは補助で、最終的には運用で守ります）。

```bash
mkdir -p deploy && cp docs/aws.env.example deploy/aws.env   # 値を記入（git 管理外）
set -a && . deploy/aws.env && set +a
aws sts get-caller-identity          # 社内標準の方法でログイン済みであることを確認
```

---

## 1. インスタンス選定

RT-DETRv2-L（ResNet-50-vd、約 4,200 万パラメータ）の**推論のみ**です。fp32 でも VRAM 数 GB で足ります。

| インスタンス | GPU | VRAM | 用途 |
|---|---|---|---|
| **`g4dn.xlarge`** | NVIDIA T4 | 16 GB | **推奨。** 本用途には十分で最も安価 |
| `g5.xlarge` | NVIDIA A10G | 24 GB | 長尺動画を速く回したい場合 |
| `g6.xlarge` | NVIDIA L4 | 24 GB | A10G 同等〜上、世代が新しい |

* **ストレージ**: gp3 **100 GB** 以上（イメージ約 10 GB ＋アップロード動画・出力）。
* **リージョン**: 社内標準に従う。
* **料金**: 時間課金です（§9）。正確な金額は [料金ページ](https://aws.amazon.com/ec2/pricing/on-demand/) で確認してください。
* **AMI**: NVIDIA ドライバ・Docker・NVIDIA Container Toolkit 導入済みの
  「Deep Learning OSS Nvidia Driver AMI GPU (Ubuntu)」系を推奨（社内で指定 AMI があればそちら）。

---

## 2. ネットワーク

| 方向 | ポート | ソース | 用途 |
|---|---|---|---|
| Inbound | 22 (TCP) | 社内標準で許可された接続元のみ（SSM を使う場合は不要） | SSH |
| Outbound | 443 | 社内標準に従う | イメージビルド時のパッケージ・モデル取得 |

> 🔒 **7860 番を Inbound で開けないでください。** アプリはホストの `127.0.0.1` にのみ公開されます。
> アクセスは §7 のポートフォワード経由です。
>
> 実行時（コンテナ起動後）は外向き通信を必要としません（`HF_HUB_OFFLINE=1`、重みはイメージに焼き込み済み）。

---

## 3. インスタンスの起動（参考）

> 起動方法（コンソール / CLI / IaC）と承認フローは社内標準に従ってください。
> 以下は **値をすべてプレースホルダにした参考例**で、本リポジトリの作業では実行していません。

```bash
set -a && . deploy/aws.env && set +a
aws ec2 run-instances --region "$AWS_REGION" \
  --image-id <AMI_ID> \
  --instance-type "$INSTANCE_TYPE" \
  --subnet-id "$SUBNET_ID" \
  --security-group-ids "$SECURITY_GROUP_ID" \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":100,"VolumeType":"gp3"}}]' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=recog-mock}]'
# SSH を使う場合のみ --key-name "$KEY_NAME"
```

---

## 4. ホストの確認

```bash
nvidia-smi                                   # GPU が見えること
docker --version
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi   # コンテナから GPU が見えること
```

素の Ubuntu の場合は NVIDIA ドライバ・Docker・NVIDIA Container Toolkit を社内標準の手順で導入してください。

---

## 5. ビルドと起動（Docker、GPU 必須）

```bash
git clone https://github.com/frtkng/recog-mock.git
cd recog-mock
git checkout <デプロイするコミット SHA>      # タグ/ブランチではなく SHA を推奨

scripts/build_image.sh                        # 初回はモデル取得込みで 10〜20 分程度
```

`scripts/build_image.sh` が行うこと:

| 項目 | 内容 |
|---|---|
| `GIT_COMMIT` | `git rev-parse HEAD` の**完全な SHA** をイメージに埋め込む（`RECOG_GIT_COMMIT` 環境変数と OCI ラベル）。すべての `manifest.json` の `app_git_commit` に記録される。未指定・短縮 SHA ならビルド失敗 |
| 未コミット変更 | 作業ツリーが dirty ならビルドを拒否（`ALLOW_DIRTY=1` で強行可、ただし再現性なし） |
| モデル | `PekingU/rtdetr_v2_r50vd` を**コミット SHA `282494075698cab9faa1096ae26856890030c817`** で取得しイメージに焼き込む。コード側の固定値と一致することを単体テストで保証 |
| `APP_UID` / `APP_GID` | ビルドしたユーザーの uid/gid でコンテナユーザーを作り、bind mount する `outputs/` `samples/` に書き込めるようにする |
| タグ | `recog-mock:<SHA>` と `recog-mock:latest` |

起動:

```bash
export GIT_COMMIT=$(git rev-parse HEAD) APP_UID=$(id -u) APP_GID=$(id -g)
docker compose up -d                          # build 済みイメージ recog-mock:<SHA> を使用
docker compose logs -f                        # "model ready: device=cuda" を確認
```

**GPU 必須設定**: イメージと compose の両方で `RECOG_DEVICE=cuda` / `RECOG_REQUIRE_GPU=1` です。
GPU が使えない場合、コンテナは CPU にフォールバックせず**終了コード 2 で停止**します
（`restart: on-failure:3` のため無限再起動はしません）。

---

## 6. スモークテスト（デプロイ判定）

```bash
# 1) サンプル入力を作る（初回のみ。samples/ に real.mp4 / generated.mp4 を生成）
docker compose run --rm recog-mock python scripts/prepare_smoke_samples.py
#    閉域でダウンロードできない場合は、承認済みの人物写真 1 枚を samples/ に置いて:
#    docker compose run --rm recog-mock python scripts/prepare_smoke_samples.py --image samples/<photo>.jpg

# 2) スモークテスト（GPU で実行されなければ FAIL）
docker compose run --rm recog-mock python scripts/smoke_test.py --device cuda

# 3) 単体テスト（GPU 不要）
docker compose run --rm recog-mock python -m pytest -q
```

`prepare_smoke_samples.py` は固定 URL の公開画像（COCO val2017 #785、人物 1 名）を取得し、
**SHA-256 を検証してから**合成動画ペアを作ります。ハッシュが一致しなければ停止します。
取得はこの準備時のみで、画像はリポジトリにもイメージにも含めません。

`smoke_test.py` が検証する主な項目:

* GPU で動作していること（`--device cuda` 時）
* ロードされたモデルスナップショットが固定 SHA と一致すること
* Single Target / 曖昧ケースの分類、Detection Retention Rate の値域
* 閾値変更で再推論が起きないこと
* CSV・`manifest.json`（`app_git_commit` と `model_revision` を含む）・MP4 の出力

全項目通過で終了コード 0。デプロイのゲートとして使えます。

---

## 7. アクセス（ポートフォワード）

接続方式は社内標準に従ってください（§0）。いずれもアプリをインターネットに露出させません。

**SSH の場合:**

```bash
ssh -L 7860:localhost:7860 <user>@<host>
```

**SSM Session Manager の場合:**

```bash
aws ssm start-session --target "$INSTANCE_ID" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["7860"],"localPortNumber":["7860"]}'
```

ブラウザで <http://localhost:7860> を開きます。

複数人で使う場合は、TLS 終端・認証・接続元制限を社内標準に沿って前段に設けてください
（アプリ単体の `--auth user:password` は平文 HTTP では不十分です）。

---

## 8. データの取り扱い

| 対象 | 場所 | 削除方針 |
|---|---|---|
| アップロード動画・画像 | コンテナ内 `/tmp/gradio`（`GRADIO_TEMP_DIR`） | `RECOG_UPLOAD_TTL_SEC`（既定 86400 秒 = 24 時間）経過で自動削除（1 時間ごとに走査）。サーバ停止時にも削除。コンテナ削除で消滅 |
| 動画書き出しの中間ファイル | `/tmp/recog_vid_*` | H.264 変換の成否にかかわらず、書き出し完了時に即削除 |
| 出力（CSV / manifest / MP4） | ホストの `./outputs`（bind mount） | 成果物として**保持**。`RECOG_OUTPUT_RETENTION_DAYS` > 0 で、起動時にそれより古い実行ディレクトリ（`YYYYMMDD-HHMMSS_*`）のみ削除 |
| スモークテスト入力 | ホストの `./samples` | 手動削除。git 管理外 |

**書き込み権限**: 起動時に出力ディレクトリへの書き込みを確認し、書けなければ推論前に終了コード 3 で停止します
（ログに `sudo chown -R <uid>:<gid> outputs` などの対処を表示）。`scripts/build_image.sh` で
ビルドすればホストユーザーと uid/gid が一致するため、通常は追加作業不要です。

---

## 9. コスト管理

```bash
aws ec2 stop-instances --region "$AWS_REGION" --instance-ids "$INSTANCE_ID"        # 使い終わったら停止
aws ec2 terminate-instances --region "$AWS_REGION" --instance-ids "$INSTANCE_ID"   # 不要になったら削除
```

予算アラート・自動停止・タグ付けは社内標準に従って設定してください。

---

## 10. トラブルシュート

| 症状 | 確認すること |
|---|---|
| コンテナが終了コード 2 で停止 | GPU が使えていない。`nvidia-smi`、`--gpus all` / compose の GPU 予約、Container Toolkit 設定 |
| 終了コード 3 で停止 | `outputs/` に書き込めない。ログの uid/gid に合わせて `chown`、または `scripts/build_image.sh` で再ビルド |
| ビルドが `GIT_COMMIT build arg must be...` で失敗 | `scripts/build_image.sh` を使うか、`--build-arg GIT_COMMIT=$(git rev-parse HEAD)` を渡す |
| `loaded model snapshot ... != pinned revision` | キャッシュの重みが固定 SHA と異なる。イメージを再ビルド |
| スモークテストが `missing input` | §6 の `prepare_smoke_samples.py` を先に実行 |
| `SHA-256 mismatch` | 取得した画像が固定値と異なる。`--image` で承認済みの写真を使う |
| 出力 MP4 がブラウザで再生できない | FFmpeg のない環境（Docker 外）。Docker イメージには同梱 |
| CUDA out of memory | `RECOG_BATCH_SIZE` を下げる（4 や 2）／評価 fps を下げる |

---

## 11. 確認済み / 未確認

### 確認済み（ローカル: WSL2、CPU、Python 3.12、torch 2.15.0+cpu、Docker なし）

* 固定 SHA `282494075698cab9faa1096ae26856890030c817` のモデルを `HF_HUB_OFFLINE=1` でロードでき、
  ロードしたスナップショットが固定 SHA と一致すること
* `prepare_smoke_samples.py` による固定画像の取得・SHA-256 検証・サンプル動画生成（2 回の生成でバイト一致）
* `smoke_test.py --device cpu` の全 21 項目通過（`manifest.json` に `app_git_commit` が記録されること含む）
* Dockerfile / compose の内容に関する静的テスト（固定 SHA の一致、GPU 必須、オフライン設定、権限、アカウント情報の混入なし）

### 未確認

* **AWS 上での動作一切**（インスタンス起動、GPU 推論、SSH/SSM 接続、コスト）
* **Docker イメージのビルドと実行**（この環境に Docker がない）。特に `APP_UID`/`APP_GID` の
  ユーザー作成、bind mount の権限、GPU 予約、`docker compose run` によるサンプル生成
* `--require-gpu` で GPU なしホストのコンテナが終了コード 2 で止まること（コード上の経路と単体テストのみ）
* Gradio の `delete_cache` によるアップロード自動削除の実挙動（設定の受け渡しのみ確認）
* FFmpeg による H.264 変換（この環境に FFmpeg がない）
* **社内 AWS の認証・接続方式**（未確定、§0）
