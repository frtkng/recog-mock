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
> 以下は個人検証アカウントで実際に使った構成を、**値をプレースホルダにして**示したものです（§11）。

```bash
set -a && . deploy/aws.env && set +a
# 起動から 5 時間後に OS を停止する安全タイマー（課金の止め忘れ防止）
printf '#!/bin/bash\nshutdown -h +300 "recog-mock time limit"\n' > userdata.sh

aws ec2 run-instances --region "$AWS_REGION" \
  --image-id <AMI_ID> \
  --instance-type "$INSTANCE_TYPE" \
  --subnet-id "$SUBNET_ID" \
  --security-group-ids "$SECURITY_GROUP_ID" \
  --associate-public-ip-address \
  --iam-instance-profile Name=<SSM 用インスタンスプロファイル> \
  --metadata-options HttpTokens=required,HttpEndpoint=enabled,HttpPutResponseHopLimit=2 \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":100,"VolumeType":"gp3","Encrypted":true,"DeleteOnTermination":true}}]' \
  --instance-initiated-shutdown-behavior stop \
  --user-data file://userdata.sh \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=recog-mock}]'
# SSH を使う場合のみ --key-name "$KEY_NAME"（SSM 接続ならキーペア不要）
```

| 項目 | 検証時の設定 | 理由 |
|---|---|---|
| セキュリティグループ | **インバウンド 0 件**、アウトバウンドのみ | SSM はインスタンスから外向きに接続するため、受信ポートは不要 |
| IAM | `AmazonSSMManagedInstanceCore` のみを付けた専用ロール | 最小権限。既存ロールは流用しない |
| パブリック IP | 外向き通信（ビルド時の pip・モデル取得、SSM）用 | VPC エンドポイント / NAT がある環境では不要 |
| IMDS | v2 必須 | 社内標準に合わせて変更可 |
| AMI | Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04) | ドライバ・Docker・nvidia ランタイム導入済み。初期使用量はルート 100 GB のうち約 50 GB |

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

scripts/build_image.sh                        # 初回はモデル取得込みで約 8 分（g4dn.xlarge 実測）、イメージ約 11 GB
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

# 3) 単体テスト（GPU 不要。pytest はイメージに同梱）
docker compose run --rm recog-mock python -m pytest -q
```

> **スクリプトや SSM `send-command` から実行する場合**は `docker compose run --rm -T ... </dev/null` としてください。
> `-T` なしだと `docker compose run` が標準入力を読み込み、ヒアドキュメントで渡した**後続のコマンドが実行されずに消えます**
> （AWS 検証時に発生）。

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

### 7.1 Windows PC のブラウザから使う

アプリはインスタンスの `127.0.0.1:7860` でのみ待ち受け、セキュリティグループのインバウンドは 0 件です。
Windows のブラウザからは、**手元 PC の `localhost:7860` → SSM トンネル → インスタンスの `127.0.0.1:7860`** という経路で到達します。

**方式 A（推奨）: Windows で直接トンネルを張る**

1. AWS CLI v2 と Session Manager plugin を Windows にインストールする（社内標準の配布手段に従う）。
2. 社内標準の方法で認証する（§0。アクセスキーを手で貼り付けない）。
3. PowerShell で次を実行し、ウィンドウを開いたままにする（`Waiting for connections...` が出れば準備完了）。

   ```powershell
   aws ssm start-session --target <INSTANCE_ID> `
     --document-name AWS-StartPortForwardingSession `
     --parameters '{\"portNumber\":[\"7860\"],\"localPortNumber\":[\"7860\"]}'
   ```

4. ブラウザで <http://localhost:7860> を開く。
5. 終わったら PowerShell で `Ctrl+C`。

**方式 B: WSL2 でトンネルを張り、Windows のブラウザから開く**

WSL2 で上記 §7 の `aws ssm start-session` を実行すると、WSL2 の localhost 転送により
**Windows のブラウザから <http://localhost:7860> でそのまま開けます**（検証済み。Windows 側の `curl.exe` で HTTP 200）。
plugin は sudo なしでも導入できます。

```bash
curl -fsSLO https://s3.amazonaws.com/session-manager-downloads/plugin/latest/ubuntu_64bit/session-manager-plugin.deb
dpkg-deb -x session-manager-plugin.deb ~/.local/opt/session-manager-plugin
ln -sf ~/.local/opt/session-manager-plugin/usr/local/sessionmanagerplugin/bin/session-manager-plugin ~/.local/bin/
```

> ⚠ **WSL2 の送信速度に注意（検証時に発生）**: NAT モードの WSL2 で、送信方向のパケットロスにより
> WSL からの送信が約 1.6 KB/s まで落ちる事象がありました（同じ PC の Windows からは約 600 KB/s）。
> SSM トンネルは受信データにも確認応答を返すため、**ダウンロード・アップロードとも 10〜30 KB/s 程度**になり、
> 1.1 MB の MP4 のアップロードに約 2 分かかりました。アプリ側（インスタンス上で同じ操作をすると数十 ms）や
> AWS 側（SSM エージェント更新でも改善せず）の問題ではありません。
> 動画を扱う場合は方式 A を使ってください。WSL2 を使い続ける場合の一般的な回避策
> （`sudo ethtool -K eth0 tx off`、または `%UserProfile%\.wslconfig` の `[wsl2] networkingMode=mirrored`）は
> **この環境では未検証**です。
>
> 確認方法: `ss -tin` でトンネルの接続（`:443`）を見て、`bytes_retrans` が多く `cwnd` が小さければこの事象です。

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

**検証時の実績（Tokyo、オンデマンド、2026-12-02）**: g4dn.xlarge $0.71/時、稼働 約 56 分
（ビルド 8 分＋再ビルド 1 分＋各種検証）で**約 $0.7**。gp3 100 GB とパブリック IPv4 は合わせて 1 時間あたり約 $0.02。
終了時にインスタンス（EBS は削除時に一緒に消える設定）・SG・IAM ロールを削除し、残存リソースなしを確認しました。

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
| ブラウザの表示・アップロードが極端に遅い（SSM 経由） | インスタンス上で `curl -w '%{time_total}' http://127.0.0.1:7860/` が速ければ経路の問題。WSL2 からのトンネルなら §7.1 の注意を参照 |
| スクリプトで `docker compose run` の後のコマンドが実行されない | `-T` と `</dev/null` を付ける（§6） |
| `aws ssm start-session` で `SessionManagerPlugin is not found` | plugin が PATH にない。§7.1 方式 B の手順なら `~/.local/bin` を PATH に追加 |

---

## 11. 確認済み / 未確認

### AWS 上で確認済み（2026-12-02、個人検証アカウント、ap-northeast-1）

環境: g4dn.xlarge（Tesla T4 16 GB、ドライバ 595.112.07）、Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04)、
Docker 29.9.3 / Compose v5.7.1、SSM エージェント 3.3.4793.0 → 3.3.5828.0、接続は SSM ポートフォワードのみ（インバウンド 0 件）。
対象コミット: `e0bfdcb`（レビュー対応）→ 検証で見つかった不具合を直した `071c579`。

| 項目 | 結果 |
|---|---|
| `scripts/build_image.sh` | 成功。初回 8 分 18 秒、コード変更後の再ビルド 51 秒（モデル層はキャッシュ）。イメージ約 11.2 GB |
| 来歴 | OCI ラベル・`RECOG_GIT_COMMIT`・`manifest.json` の `app_git_commit` がビルドしたコミットの完全な SHA と一致。モデルは固定 SHA で取得・ロード |
| 非 root 実行 | コンテナは uid/gid 1000（ホストの ubuntu ユーザー）で動作し、bind mount の `outputs/` に追加作業なしで書き込み |
| GPU 必須 | `--gpus` なしで起動すると**終了コード 2**、CPU で再試行しない（ログに「CPU fallback is disabled」）。GPU ありなら `device=cuda (Tesla T4)` |
| オフライン | `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1` で起動・推論・スモークテストが成功 |
| サンプル生成 | `prepare_smoke_samples.py` で生成した動画の SHA-256 が、ローカル（WSL2）で生成したものと**バイト単位で一致** |
| スモークテスト | `smoke_test.py --device cuda` **22/22 通過**。モデルロード約 6 秒、推論 1 フレーム約 110 ms（読み込み込み、バッチ 8） |
| コンテナ内単体テスト | `docker compose run --rm recog-mock python -m pytest -q` で **189 件成功、1 件スキップ**（`.gitignore` の検査。イメージには VCS ファイルがないため） |
| UI の E2E（Gradio API 経由、22 項目） | **22/22 通過**。静止画の単体認識、MP4 の単体認識（注釈付き MP4 と CSV/JSON）、動画ペアの比較評価（Retention 80.0%、Single Target 48 件、平均 IoU 0.983）、閾値 0.3 への再評価（0.37 秒、再推論なし）、比較サンプル画像の描画、CSV/manifest/MP4 の書き出し、画像ペアの比較、**解像度が違う**動画ペア・画像ペアで幾何指標が無効になること |
| 表示文言 | Ground Truth なしの注記あり。「miss rate」「false detection rate」は表示されない。CFR・同期の前提条件を表示 |
| H.264 変換 | FFmpeg で H.264（yuv420p、faststart）に変換されること |
| 中間ファイル | 動画書き出し後に `/tmp/recog_vid_*` が残らないこと |
| Windows からの到達 | WSL2 で張った SSM トンネルに、Windows 側の `curl.exe` から `http://localhost:7860/` で HTTP 200（§7.1 方式 B）。ヘッダーに `device cuda` が表示されること |
| 後片付け | インスタンス削除（EBS も削除）、SG・IAM ロール・インスタンスプロファイルを削除し、残存なしを確認。既存リソースは変更なし |

**検証で見つけて直した不具合**

1. **pytest がイメージに入っていなかった**ため、§6 のコンテナ内単体テストが実行できなかった → `requirements-dev.txt` をイメージに導入（モデル層の後）。
2. `.gitignore` を読むテストが、VCS ファイルのないイメージ内で失敗した → ソースのチェックアウト以外ではスキップ（チェックアウトで欠けていれば従来どおり失敗）。
3. GPU なしで起動したときのエラーが「`--device cpu` を使え」とだけ案内していた → GPU 必須構成では CPU 実行が無効であることと、確認すべき点をログに出すようにした。
4. 手順書の `docker compose run` を非対話で実行すると、後続のコマンドが標準入力ごと消費された → `-T` と `</dev/null` の注意を §6 に追記。

### ローカルで確認済み（WSL2、CPU、Python 3.12、torch 2.15.0+cpu）

* 単体テスト 190 件成功
* `smoke_test.py --device cpu` の全 21 項目通過

### 未確認

* **Windows のブラウザで実際に操作すること**（アップロード、スライダー、チェックボックス）。今回の検証では、到達性（HTTP 200）の確認と、
  同じ API をインスタンス上から呼び出す E2E にとどまります。
* **§7.1 方式 A（Windows で直接トンネルを張る方式）**。Windows に AWS CLI / plugin を入れていないため未実施です。
  ただし Windows 自体の送信速度は約 600 KB/s で、WSL2 の問題（§7.1）は回避できる見込みです。
* **WSL2 の送信速度の回避策**（`ethtool -K eth0 tx off`、`networkingMode=mirrored`）。sudo / WSL の再起動が必要なため未実施です。
* Gradio の `delete_cache` による**アップロードの TTL 削除**（24 時間後）。設定値がコンテナに渡ることのみ確認しました。
* `outputs/` の保持期間による自動削除（`RECOG_OUTPUT_RETENTION_DAYS` > 0）の AWS 上での実行（単体テストのみ）。
* 自動停止タイマー（5 時間）の実際の発動。予約されたことのみ確認し、発動前に手動で削除しました。
* 長尺動画・高解像度動画での処理時間と GPU メモリ（今回は 3 秒・960×540 で GPU メモリ使用量 約 2.2 GB）。
* 実際の NuRec 生成映像での評価。
* **社内 AWS の認証・接続方式**（未確定、§0）。今回は個人アカウントと IAM ユーザーの認証で実施しています。
* Session Manager plugin の署名検証。公開鍵を取得できなかったため、AWS 公式 S3 から HTTPS で取得したことのみを根拠にしています。
