# AWS EC2 GPU 環境へのデプロイ手順

`recog-mock` を AWS EC2 の GPU インスタンス 1 台で動かし、Windows PC のブラウザから使うための手順です。
個人 AWS アカウントで、この手順どおりに構築・GPU 推論・ブラウザ E2E・削除まで実施済みです（2026-12-02、結果は
[検証レポート](validation/index.html)）。社内 AWS では §12 の未確認事項を先に確認してください。

**運用ルール**: インスタンスは普段は停止しておき、使う人が `scripts/aws/recog-aws.sh connect` で起動・接続します。
**毎日 22:00（日本時間）に自動停止**し、次に使う人がまた `connect` で起動します（§5.4、§11）。

* 開発ルール: [CLAUDE.md](../CLAUDE.md) / 現状と残課題: [HANDOVER.md](../HANDOVER.md) / アプリの説明: [README.md](../README.md)

---

## 0. 方針と前提

| 項目 | 本リポジトリでの扱い |
|---|---|
| 構築方法 | **AWS CLI のスクリプト**（[scripts/aws/recog-aws.sh](../scripts/aws/recog-aws.sh)）。PoC のため IaC は使わない |
| 環境固有値（アカウント・VPC・サブネット・SG・プロファイル名） | **リポジトリに書かない。** [docs/aws.env.example](aws.env.example) をコピーした `deploy/aws.env`（git 管理外）に記入 |
| AWS への認証 | スクリプトは扱わない。**社内標準の方法**（SSO / IAM Identity Center など）で AWS CLI にログインしてから実行 |
| 社内 AWS の認証・接続方式 | **未確定**（§12）。推測で実装していない |
| インターネット公開 | **しない。** SG のインバウンドは 0 件、アプリはホストの `127.0.0.1:7860` のみ。接続は SSM ポートフォワード |
| 作成リソースの識別 | すべて `Project=$STACK` タグ付き。作成した ID は `deploy/state/$STACK.env`（git 管理外）に記録し、`down` はそれだけを削除 |
| 起動と停止 | 起動は利用者が `connect`（停止中なら起動して接続）。停止は OS の自動停止（毎日 22:00、遅い時間の起動は 2 時間後）。常時起動のフロントサービスは置かない |

**認証情報の扱い**: アクセスキー・パスワード・アカウント ID をリポジトリ・チャット・チケットに書かないでください。
スクリプトは認証情報を読まず、AWS の出力に含まれる 12 桁の数字をマスクします。

---

## 1. 全体構成

```
Windows PC                                   AWS（1 リージョン、既定 VPC またはサブネット指定）
┌──────────────────────────┐                 ┌──────────────────────────────────────────────┐
│ Edge ─ http://localhost:7860             │  │ EC2 g4dn.xlarge (Tesla T4 16 GB)              │
│        │                                 │  │  SG: inbound 0 件 / outbound のみ             │
│ session-manager-plugin ──── HTTPS 443 ───┼──┼→ SSM ──→ amazon-ssm-agent                     │
│  (Windows 版 / WSL 版)                   │  │            └→ 127.0.0.1:7860                  │
│ WSL2: AWS CLI（認証）・本リポジトリ      │  │                └ Docker: recog-mock (GPU 必須)│
└──────────────────────────┘                 │  IAM: AmazonSSMManagedInstanceCore のみ       │
                                              │  EBS gp3 100 GB（暗号化、削除時に一緒に消える）│
                                              └──────────────────────────────────────────────┘
```

| リソース | 設定 | 作成 |
|---|---|---|
| EC2 | `g4dn.xlarge`、DLAMI（Deep Learning Base OSS Nvidia Driver GPU AMI, Ubuntu 22.04）、IMDSv2 必須、キーペアなし | `up` |
| EBS | gp3 100 GB、暗号化、`DeleteOnTermination=true` | `up` |
| セキュリティグループ | インバウンド 0 件、アウトバウンド全許可（ビルド時の PyPI / Hugging Face / Docker Hub、SSM 用） | `up`（`EXISTING_SECURITY_GROUP_ID` 指定時は作らない） |
| IAM ロール + インスタンスプロファイル | `AmazonSSMManagedInstanceCore` のみ | `up`（`EXISTING_INSTANCE_PROFILE` 指定時は作らない） |
| パブリック IPv4 | 外向き通信用（`ASSOCIATE_PUBLIC_IP=false` で無効化。その場合は NAT か VPC エンドポイントが必要） | `up` |
| 自動停止（`recog-autostop.service`） | **起動のたびに** OS の電源オフを予約（既定 22:00 Asia/Tokyo。21:30〜翌 6:00 の起動は 2 時間後）。EC2 は「停止」になる（`--instance-initiated-shutdown-behavior stop`） | `up`（user-data）・`deploy` |
| アプリの自動起動（`recog-app.service`） | 起動のたびに `scripts/ec2/app.sh up`。起動方法（`connect`・`start`・コンソール）を問わずアプリが立ち上がる | `deploy` |

---

## 2. GPU インスタンスの要件

RT-DETRv2-L（約 4,200 万パラメータ）の**推論のみ**。実測の GPU メモリ使用量は約 2.2 GB（fp32、バッチ 8）。

| インスタンス | GPU | VRAM | 用途 |
|---|---|---|---|
| **`g4dn.xlarge`** | NVIDIA T4 | 16 GB | **推奨・検証済み。** 本用途に十分で最も安価 |
| `g5.xlarge` | NVIDIA A10G | 24 GB | 長尺動画を速く処理したい場合（未検証） |
| `g6.xlarge` | NVIDIA L4 | 24 GB | 同上（未検証） |

* **クォータ**: オンデマンドの「Running On-Demand G and VT instances」が 4 vCPU 以上必要（`check` で表示）。
* **ストレージ**: 100 GB 以上。DLAMI の初期使用量が約 50 GB、イメージが約 11 GB。
* **AMI**: NVIDIA ドライバ・Docker・NVIDIA Container Toolkit 導入済みの DLAMI。既定では SSM パラメータ
  `/aws/service/deeplearning/ami/x86_64/base-oss-nvidia-driver-gpu-ubuntu-22.04/latest/ami-id` から最新を解決し、
  使った AMI ID を state に記録する。社内指定の AMI があれば `AMI_ID` で指定（ドライバ・Docker・nvidia ランタイムが必要）。

---

## 3. 必要な IAM 権限

### 3.1 管理者（構築・デプロイ・削除をする人）

スクリプトが呼ぶ API から洗い出した一覧です。**検証は管理者権限のユーザーで行っており、この一覧だけを許可した
最小権限ポリシーでの動作は未検証**です（§12）。

| コマンド | 必要な権限 |
|---|---|
| 全体 | `sts:GetCallerIdentity` |
| `check` | `servicequotas:GetServiceQuota`, `ssm:GetParameter`, `ec2:DescribeImages`, `ec2:DescribeInstanceTypeOfferings`, `ec2:DescribeSubnets` |
| `up` | 上記 + `ec2:RunInstances`, `ec2:CreateTags`, `ec2:CreateSecurityGroup`, `ec2:DescribeInstances`, `ssm:DescribeInstanceInformation`, `iam:CreateRole`, `iam:TagRole`, `iam:AttachRolePolicy`, `iam:CreateInstanceProfile`, `iam:TagInstanceProfile`, `iam:AddRoleToInstanceProfile`, `iam:PassRole`（作成したロール） |
| `deploy` / `smoke` / `app` / `run` / `tunnel` | `ssm:StartSession`（対象インスタンスと文書 `AWS-StartInteractiveCommand`, `AWS-StartPortForwardingSession`）, `ssm:DescribeSessions`, `ssm:TerminateSession` |
| `stop` / `start` / `status` | `ec2:StopInstances`, `ec2:StartInstances`, `ec2:DescribeInstances` |
| `down` | `ec2:TerminateInstances`, `ec2:DeleteSecurityGroup`, `ec2:DescribeVolumes`, `ec2:DescribeSecurityGroups`, `iam:RemoveRoleFromInstanceProfile`, `iam:DeleteInstanceProfile`, `iam:DetachRolePolicy`, `iam:DeleteRole`, `iam:GetRole` |

`EXISTING_SECURITY_GROUP_ID` / `EXISTING_INSTANCE_PROFILE` を使う場合、SG と IAM の作成・削除権限は不要です（既存ロールへの `iam:PassRole` は必要）。
Run Command（`ssm:SendCommand`）は使いません（§10）。

### 3.2 利用者（`connect` だけを使う人）

`connect` が呼ぶ API はこの 4 つだけです（`tests/test_autostop.py` がスクリプトとの一致を検査）。
**リモートコマンドの実行権限（`AWS-StartInteractiveCommand`）と停止権限は渡しません。**

| 権限 | 用途 | 範囲 |
|---|---|---|
| `ec2:DescribeInstances` | インスタンスの検索（`Project=$STACK` タグ）と状態確認 | `*`（リソース指定できない API） |
| `ec2:StartInstances` | 停止中なら起動 | `Project=$STACK` タグのインスタンスのみ |
| `ssm:StartSession` | ポートフォワード | 上記インスタンスと文書 `AWS-StartPortForwardingSession` のみ |
| `ssm:TerminateSession` | 終了時に自分のセッションを閉じる | 自分のセッションのみ |

ポリシーの例（`<region>` `<STACK>` を置き換え）。**IAM ポリシーシミュレータでの評価のみで、この権限だけのユーザーでの
実行は未検証**です（[検証レポート](validation/index.html)）。SSO（ロール）で使う場合、`TerminateSession` の
リソース（セッション ID の接頭辞）は社内の認証方式に合わせて調整が必要です。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "FindInstance", "Effect": "Allow", "Action": "ec2:DescribeInstances", "Resource": "*" },
    { "Sid": "StartTaggedInstance", "Effect": "Allow", "Action": "ec2:StartInstances",
      "Resource": "arn:aws:ec2:<region>:*:instance/*",
      "Condition": { "StringEquals": { "aws:ResourceTag/Project": "<STACK>" } } },
    { "Sid": "PortForwardToTaggedInstance", "Effect": "Allow", "Action": "ssm:StartSession",
      "Resource": "arn:aws:ec2:<region>:*:instance/*",
      "Condition": { "StringEquals": { "ssm:resourceTag/Project": "<STACK>" } } },
    { "Sid": "PortForwardDocumentOnly", "Effect": "Allow", "Action": "ssm:StartSession",
      "Resource": "arn:aws:ssm:<region>::document/AWS-StartPortForwardingSession" },
    { "Sid": "CloseOwnSession", "Effect": "Allow", "Action": "ssm:TerminateSession",
      "Resource": "arn:aws:ssm:<region>:*:session/${aws:username}-*" }
  ]
}
```

### 3.3 インスタンス（インスタンスプロファイル）

`AmazonSSMManagedInstanceCore` のみ。S3・ECR などへのアクセス権は付けません。

---

## 4. ネットワーク構成と接続方式

| 方向 | 宛先 | 用途 | 必要な時期 |
|---|---|---|---|
| Inbound | なし | — | — |
| Outbound 443 | SSM（`ssm`, `ssmmessages`, `ec2messages`） | 接続・リモート実行 | 常時 |
| Outbound 443 | PyPI、Hugging Face、Docker Hub、Debian、GitHub | イメージのビルド、ソース取得 | ビルド時のみ |
| Outbound 80 | `images.cocodataset.org` | スモークテスト・E2E 用の固定公開画像（SHA-256 検証） | 初回のみ |

* 実行中のコンテナは外向き通信を必要としません（`HF_HUB_OFFLINE=1`、重みはイメージ内）。
* **接続は SSM Session Manager のみ**（SSH 不要・キーペアなし）。ブラウザ用には `AWS-StartPortForwardingSession`、
  リモートコマンドには `AWS-StartInteractiveCommand` を使います。
* プライベートサブネット（パブリック IP なし）の場合は NAT ゲートウェイ、または SSM 用 VPC エンドポイント＋ビルド用の
  外向き経路（あるいは社内レジストリ）が必要です。**この構成は未検証**です（§12）。

---

## 5. 構築からデプロイまで（スクリプト）

### 5.1 手元の準備（初回のみ）

| 必要なもの | 確認 |
|---|---|
| bash・python3・util-linux の `script`（WSL2 / Linux） | `python3 --version; script --version` |
| AWS CLI v2（社内標準の方法でログイン済み） | `aws sts get-caller-identity` |
| Session Manager plugin | `session-manager-plugin --version`（§7.3） |
| 本リポジトリ | `git clone https://github.com/frtkng/recog-mock.git && cd recog-mock` |

```bash
mkdir -p deploy && cp docs/aws.env.example deploy/aws.env
$EDITOR deploy/aws.env                  # AWS_REGION（必須）と、必要なら AWS_PROFILE / SUBNET_ID / EXISTING_* など
scripts/aws/recog-aws.sh check          # 読み取りのみ: 認証主体・クォータ・AMI・サブネット・plugin
```

### 5.2 作成・デプロイ・確認

```bash
scripts/aws/recog-aws.sh up --yes       # IAM / SG / EC2 を作成し、SSM 接続まで待つ（実測 約 3 分）
git push                                # インスタンスは GitHub から clone するため、デプロイするコミットを push 済みにする
scripts/aws/recog-aws.sh deploy         # 手元の HEAD の SHA を checkout → ビルド → 起動 → healthy 待ち
                                        # （初回ビルド 約 8〜9 分、コードのみの変更なら 約 1 分）
scripts/aws/recog-aws.sh smoke          # デプロイ判定（§8）
scripts/aws/recog-aws.sh connect        # Windows のブラウザから http://localhost:7860（§5.4、§7）
```

`deploy [GIT_REF]` で任意のコミット SHA / ブランチも指定できます。インスタンス上の処理は
[scripts/ec2/setup.sh](../scripts/ec2/setup.sh)（ホスト確認 → checkout → `scripts/build_image.sh` → 起動時サービスの登録 →
`scripts/ec2/app.sh up`）で、AWS 以外の GPU ホストでもそのまま使えます（パスワードなしの `sudo` が必要）。

### 5.3 停止・再開・削除

```bash
scripts/aws/recog-aws.sh app restart    # アプリだけ再起動（app up / down / status / logs [N] も可）
scripts/aws/recog-aws.sh status         # 状態・アプリの応答・自動停止の予定時刻
scripts/aws/recog-aws.sh stop           # インスタンス停止（EBS 料金は継続）
scripts/aws/recog-aws.sh start          # 再開してアプリの起動を待つ（管理者用。利用者は connect）
scripts/aws/recog-aws.sh down --yes     # インスタンス・EBS・SG・IAM を削除し、残存なしを確認
```

### 5.4 日常の使い方（利用者）

```bash
scripts/aws/recog-aws.sh connect        # 停止中なら起動 → アプリの応答を待つ → トンネルを張ったまま待機
# 「ready after NNNs: open http://localhost:7860/」と出たら Windows のブラウザで開く。終わったら Ctrl+C
```

* 停止中からの所要時間は実測で **49〜272 秒**（起動 → SSM 接続 → アプリ起動・ウォームアップを含む。
  [検証レポート §20](validation/index.html#operations)）。準備ができてから表示される URL を開けば、最初の操作からすぐ結果が出ます。
* 22:00 の直後など**停止処理中**に `connect` すると、停止完了（実測で約 6.5 分）を待ってから起動します。
* 画面上部に「This server powers off automatically at 2026-12-03 22:00 JST」のように**停止予定時刻**が出ます。
  時刻を過ぎると画面上の結果は失われるので、必要な CSV・MP4 は先にダウンロードしてください。
* 停止のルール（`deploy/aws.env` の `AUTO_STOP_AT` / `AUTO_STOP_TZ` / `AUTO_STOP_LATE_HOURS`、再 `deploy` で反映）:

  | 起動した時刻（日本時間） | 自動停止 |
  |---|---|
  | 6:00〜21:30 | 当日 22:00 |
  | 21:30〜翌 6:00（22:00 まで 30 分を切ってから・夜間・早朝） | 起動から 2 時間後 |

* 使い終わったら止めなくても構いません（22:00 に止まります）。早く止めたい場合は管理者が `stop`。
* 利用者の PC に必要なもの: WSL・AWS CLI（社内の方法でログイン）・本リポジトリ・Windows 版 plugin（§7.1）・
  `deploy/aws.env`（`AWS_REGION`、`STACK`、`WIN_SSM_PLUGIN`）。state ファイルは不要（タグで検索）。権限は §3.2。
* 同じポートで別のトンネルやローカルのアプリが動いていると `already answers` で止まります。`LOCAL_PORT=7861` のように変えてください。

---

## 6. Docker の起動方法（GPU ホスト上）

スクリプトを使わずにホスト上で操作する場合（SSM セッション内で `ubuntu` ユーザーとして）:

```bash
cd ~/recog-mock
git checkout --detach <コミット SHA>
scripts/build_image.sh                  # GIT_COMMIT / APP_UID / APP_GID を埋め込んでビルド。未コミット変更があれば拒否
scripts/ec2/app.sh up                   # docker compose up -d → healthy まで待つ
scripts/ec2/app.sh logs 50              # "model ready: device=cuda (Tesla T4)" と、推論ごとの "inference ... on cuda" を確認
```

* イメージと compose は **GPU 必須**（`RECOG_DEVICE=cuda`, `RECOG_REQUIRE_GPU=1`）。GPU が使えなければ CPU にフォールバックせず
  **終了コード 2** で停止し、ログに `CPU fallback is disabled` と確認箇所を出します（`restart: on-failure:3`）。
* ポートはホストの `127.0.0.1:7860` のみに公開。
* 依存は `constraints.txt` で全パッケージ固定、ベースイメージは digest 固定、モデルはコミット SHA 固定。
* 保持期間などの設定を変える場合は、リポジトリ直下に `docker-compose.override.yml`（git 管理外）を置きます（compose が自動で読み込む）:

  ```yaml
  services:
    recog-mock:
      environment:
        RECOG_UPLOAD_TTL_SEC: "3600"        # アップロードの保持（秒）
        RECOG_OUTPUT_RETENTION_DAYS: "30"   # 起動時に古い実行ディレクトリを削除（0 = 削除しない）
  ```

---

## 7. Windows PC からのアクセス

アプリへの入口は常に**手元 PC の `localhost:7860`** です。SSM トンネルをどこで張るかで方式が分かれます。

| 方式 | 内容 | 状態 | 実測（2026-12-02、[レポート](validation/index.html#network)） |
|---|---|---|---|
| **A. Windows 版 plugin ＋ WSL の CLI（推奨）** | 認証と AWS CLI は WSL のまま、トンネル（plugin）だけ Windows で動かす。待ち受けは Windows の `localhost:7860` | **検証済み**（ブラウザ E2E もこの経路） | 上り 約 570〜650 KB/s、下り 約 750〜780 KB/s |
| B. WSL 版 plugin | すべて WSL。WSL2 の localhost 転送で Windows のブラウザから開ける | 検証済み。ただし既定の WSL2 では実用にならない | 対策前: 上り 7.6 KB/s・下り 30 KB/s → `ethtool` 対策後: 上り 約 700 KB/s・下り 約 730 KB/s |
| C. Windows に AWS CLI と plugin を正式導入 | 社内 PC の標準的な構成。Windows 側で認証が必要 | **未検証** | — |

トンネルの速度の上限は、どの方式でも約 700 KB/s でした（SSM セッションの転送上限とみられます）。
1080p・20 秒の H.264（7 MB）のアップロードは約 11 秒です。

### 7.1 方式 A の手順（推奨）

1. Windows 版 plugin を**インストールせずに**ユーザーフォルダへ展開します（管理者権限・サービス登録・PATH 変更なし）。

   ```bash
   # WSL で実行。<user> は Windows のユーザー名
   D=/mnt/c/Users/<user>/AppData/Local/recog-mock-tools/session-manager-plugin
   curl -fsSLO https://s3.amazonaws.com/session-manager-downloads/plugin/latest/windows/SessionManagerPlugin.zip
   python3 -c "import zipfile; zipfile.ZipFile('SessionManagerPlugin.zip').extract('package.zip')"
   mkdir -p "$D" && python3 -c "import zipfile,sys; zipfile.ZipFile('package.zip').extractall(sys.argv[1])" "$D"
   # 署名の確認（Valid / Amazon Web Services, Inc. であること）
   powershell.exe -NoProfile -Command "Get-AuthenticodeSignature '$(wslpath -w "$D/bin/session-manager-plugin.exe")' | Format-List Status,SignerCertificate"
   ```

   公式の `install.bat` は管理者権限で `Program Files` への配置・Windows サービス登録・PATH 変更を行うため使いません。

2. `deploy/aws.env` に `WIN_SSM_PLUGIN=$D/bin/session-manager-plugin.exe` を設定します。
3. `scripts/aws/recog-aws.sh connect` を実行し、開いたままにします。`WIN_SSM_PLUGIN` があれば Windows 版 plugin を
   自動で使います（`--linux` で WSL 版）。AWS CLI が受け取ったセッショントークンは環境変数 `WSLENV` 経由で
   Windows の plugin に渡します（ファイルには書きません）。起動中のインスタンスに張るだけなら `tunnel --windows`。
4. Windows のブラウザで <http://localhost:7860> を開きます。終了は `Ctrl+C`（スクリプトが自分のセッションを閉じます）。

### 7.2 方式 B を使う場合の WSL2 の対策

NAT モードの WSL2 で、**送信チェックサムのオフロードが原因で WSL からの送信が数 KB/s に落ちる**事象を確認しました
（同じ PC の Windows からは約 600 KB/s、WSL からの外部への送信は 3.3 KB/s）。`sudo ethtool -K eth0 tx off` で
WSL からの送信は約 11 MB/s に、トンネルは約 700 KB/s に改善しました。

```bash
ethtool -k eth0 | grep -E '^(tx-checksumming|tcp-segmentation-offload)'   # on なら対象
sudo ethtool -K eth0 tx off      # 一時的（WSL を再起動すると元に戻る）
```

恒久化（`/etc/wsl.conf` の `[boot] command` や `.wslconfig` の `networkingMode=mirrored`）は**未検証**です。
社内 PC では方式 A か C を使ってください。

### 7.3 WSL 版 plugin の導入（sudo なし）

```bash
curl -fsSLO https://s3.amazonaws.com/session-manager-downloads/plugin/latest/ubuntu_64bit/session-manager-plugin.deb
dpkg-deb -x session-manager-plugin.deb ~/.local/opt/session-manager-plugin
mkdir -p ~/.local/bin && ln -sf ~/.local/opt/session-manager-plugin/usr/local/sessionmanagerplugin/bin/session-manager-plugin ~/.local/bin/
export PATH="$HOME/.local/bin:$PATH"
```

> ⚠ Linux 版（.deb）の **GPG 署名は未検証**です（検証用の公開鍵を入手できなかったため）。社内環境では社内の配布物か、
> 署名を検証したパッケージを使ってください（§12）。Windows 版 exe の Authenticode 署名は確認済みです。

### 7.4 ブラウザでの確認（手動・自動）

**手動で確認する場合**（利用者の操作そのもの）:

1. ヘッダーに `device cuda` と表示されていること。
2. 「Single input」タブで静止画をアップロード →「Run detection」→ BBox と `person 0.95` 形式のラベルが描かれた画像、
   「Detections」に `label=person` と `confidence` が並ぶこと。
3. 同じタブで MP4 → 注釈付き MP4 がブラウザで再生できること。
4. 「Real vs generated」タブに 2 本の MP4 → 「Run evaluation」→ Detection retention rate・IoU・中心座標差・Confidence 差、
   時系列グラフ、検知ステータスのタイムライン、左右比較フレームが表示されること。
5. Confidence threshold の数値を 0.3 に変える → 再推論なしで要約が変わること。
6. 「Export CSV + MP4」→ `frames.csv` / `summary.csv` / `detections.csv` / `manifest.json` / 比較 MP4 をダウンロードできること。

**自動で確認する場合**: [scripts/e2e/browser_e2e.py](../scripts/e2e/browser_e2e.py)（Playwright）が上記を Windows の Edge で実行し、
スクリーンショット・ダウンロード・時間を記録します。Windows に Python がない場合は、ユーザーフォルダに置いた
ポータブル Python（python.org の embeddable 版、署名確認済み）に `pip install playwright` するだけで動きます
（ブラウザはインストール済みの Edge を使用、ダウンロード不要）。入力は [scripts/e2e/make_inputs.py](../scripts/e2e/make_inputs.py) で生成します。

```bash
# 入力の生成（インスタンス上のコンテナ内。H.264 で出力）
scripts/aws/recog-aws.sh run -c 'cd ~/recog-mock && export GIT_COMMIT=$(git rev-parse HEAD) APP_UID=$(id -u) APP_GID=$(id -g) && docker compose run --rm -T recog-mock python scripts/e2e/make_inputs.py --outdir samples/e2e </dev/null'
# Windows 側（PowerShell 等）
python browser_e2e.py --url http://localhost:7860/ --inputs <入力フォルダ> --out <出力フォルダ>
python tunnel_speed.py --url http://localhost:7860 --sizes 1,5,20 --label windows   # 通信速度
```

---

## 8. スモークテスト（デプロイ判定）

```bash
scripts/aws/recog-aws.sh smoke          # = インスタンス上で scripts/ec2/smoke.sh
```

1. 固定公開画像（COCO val2017 #785、SHA-256 検証）からサンプル動画ペアを生成（初回のみ）
2. `smoke_test.py --device cuda`: GPU 動作、ロードしたモデルのスナップショット SHA、検知・Single Target・Retention、
   再閾値化で再推論しないこと、CSV・manifest（app / model の SHA）・MP4 の出力（22 項目）
3. イメージ内の単体テスト（インストール済みパッケージが `constraints.txt` と一致することを含む）

すべて通れば終了コード 0。スクリプトから `docker compose run` を使う場合は `-T` と `</dev/null` を付けてください
（付けないと標準入力を読み込み、後続のコマンドが消えます）。

---

## 9. データの取り扱い

| 対象 | 場所 | 削除方針 |
|---|---|---|
| アップロード | コンテナ内 `/tmp/gradio` | `RECOG_UPLOAD_TTL_SEC`（既定 86400 秒）を過ぎたものを `RECOG_UPLOAD_SWEEP_SEC`（既定 3600 秒、最小 60 秒）ごとに削除。コンテナ削除で消滅 |
| 動画書き出しの中間ファイル | `/tmp/recog_vid_*` | 書き出し完了時に即削除 |
| 出力（CSV / manifest / MP4） | ホストの `./outputs` | 保持。`RECOG_OUTPUT_RETENTION_DAYS` > 0 なら起動時に古い実行ディレクトリ（`YYYYMMDD-HHMMSS_*`）のみ削除 |
| サンプル・E2E 入力 | ホストの `./samples` | 手動削除（git 管理外） |

削除の動作は短い保持期間で確認済みです（[レポート](validation/index.html#housekeeping)）。インスタンスを削除すれば EBS ごと消えます。

---

## 10. トラブルシューティング

| 症状 | 原因と対処 |
|---|---|
| コンテナが終了コード 2 | GPU が使えない。`nvidia-smi`、compose の GPU 予約 / `--gpus all`、Container Toolkit |
| 終了コード 3 | `outputs/` に書けない。`scripts/build_image.sh` で再ビルド（ホストの uid/gid を埋め込む） |
| `GIT_COMMIT build arg must be...` | `scripts/build_image.sh` を使う |
| `pip ... Invalid requirement` | `constraints.txt` が壊れている。`name==version` の行だけにする（テストで検査） |
| `deploy` が `not on any remote branch` | 手元の HEAD を push していない |
| Run Command（`send-command`）が `AccessDenied` | 検証時、新しく起動したインスタンスで全文書が AccessDenied（送信 API は成功、エージェントには届かず）。原因未特定。本スクリプトは Session Manager で実行するため影響なし |
| `remote: no exit status received` | セッションが確立できなかった。`session-manager-plugin` と `script` コマンドの有無、`ssm:StartSession` 権限 |
| ブラウザの表示・アップロードが極端に遅い | インスタンス上で `curl -w '%{time_total}' http://127.0.0.1:7860/` が速ければ経路の問題。WSL 版 plugin なら §7.2 |
| `SessionManagerPlugin is not found` | plugin が PATH にない（§7.3）。方式 A なら `WIN_SSM_PLUGIN` |
| スクリプトで `docker compose run` の後が実行されない | `-T` と `</dev/null`（§8） |
| CUDA out of memory | `RECOG_BATCH_SIZE` を下げる / 評価 fps を下げる |
| `connect` が `already answers` | 手元の `localhost:$LOCAL_PORT` を別のトンネル・アプリが使っている。`LOCAL_PORT` を変える |
| `connect` が `did not answer within` | 管理者が `status` / `app logs` で確認。起動直後は SSM エージェント・アプリの起動に数分かかる |
| `connect` が `has not answered for 60s` / `tunnel closed` | 自動停止（22:00 など）でインスタンスが止まった、またはネットワーク断。もう一度 `connect`。インスタンスが止まっても SSM のセッションはしばらく切れないため、`connect` はアプリの応答が 60 秒（`CONNECT_LOST_SEC`）途絶えた時点でトンネルを閉じる |
| 画面に停止予定時刻が出ない | ホストに `recog-autostop.service` がない（`deploy` していない）。`status` の `auto-stop:` 行を確認 |
| 自動停止の予定を確認・取り消したい | ホストで `cat /run/recog-autostop/stop_at`。取り消しは `sudo shutdown -c`（次の起動でまた予約される） |

---

## 11. 課金対象リソースの管理

| リソース | 課金 | 止め方 |
|---|---|---|
| EC2 `g4dn.xlarge` | 稼働中のみ（東京 $0.71/時、2026-12 時点） | `stop`（停止）/ `down --yes`（削除） |
| EBS gp3 100 GB | 停止中も発生（約 $0.096/GB・月 → 約 $9.6/月） | `down --yes`（インスタンス削除時に一緒に消える） |
| パブリック IPv4 | 稼働中（$0.005/時） | 停止・削除で解放 |
| SG・IAM | 無料 | `down --yes` |

* **自動停止**: 起動のたびに OS の電源オフを予約します（§5.4 の表。既定は当日 22:00、遅い時間の起動は 2 時間後）。
  `up` の user-data が初回起動時から、`deploy` が以降の全起動で有効にします。設定が不正でも無効にはならず、
  起動から 2 時間後の停止になります。`AUTO_STOP_AT=off` で無効化できますが、推奨しません。
* 費用の目安（東京の定価からの概算）: 13 時に `connect` して 22 時に自動停止 → 9 時間 × $0.71 ≈ $6.4/日。
  使わない日は EBS の約 $9.6/月のみ。
* 検証を終えて環境ごと消す場合は `scripts/aws/recog-aws.sh down --yes` → 「down: nothing left」を確認。念のため:

  ```bash
  aws ec2 describe-instances --filters Name=tag:Project,Values=<STACK> \
    Name=instance-state-name,Values=pending,running,stopping,stopped --query 'length(Reservations[].Instances[])'
  aws ec2 describe-volumes --filters Name=status,Values=available --query 'length(Volumes)'   # 宙に浮いた EBS
  aws ec2 describe-addresses --query 'Addresses[?AssociationId==null]'                     # 未割り当て EIP
  ```

* アカウントに以前からある EIP・スナップショット等は本スクリプトの管理外です。別途確認してください。

---

## 12. 社内環境（別アカウント）へ移行するときの確認事項（未確認）

| 項目 | 確認すること |
|---|---|
| 認証（社内 AWS） | AWS CLI のログイン方法（SSO 等）、利用できるプロファイル、MFA |
| 権限 | §3.1 の権限が付与されるか。IAM ロール作成が不可なら既存のプロファイル（`EXISTING_INSTANCE_PROFILE`） |
| ネットワーク | 使えるサブネット、パブリック IP の可否、SSM / ビルド用の外向き経路（NAT・VPC エンドポイント・プロキシ）、既存 SG の指定 |
| AMI | 社内指定 AMI の有無（NVIDIA ドライバ・Docker・nvidia ランタイムが必要） |
| GPU クォータ | G 系インスタンスのクォータ、利用可能リージョン |
| 外部取得 | PyPI・Hugging Face・Docker Hub・GitHub・COCO への接続可否。不可なら社内ミラー・事前取得したイメージ（ECR 等） |
| Run Command | 社内環境で使えるか（本スクリプトは使わない） |
| Session Manager | **社内 AWS で SSM が使えるか（未確認）。** 使えない場合は `connect` / `deploy` を SSH 経由にする改修が必要 |
| 利用者の権限 | §3.2 の権限を利用者に付与できるか（SSO の場合の `TerminateSession` のリソース指定を含む） |
| ホストの sudo | 自動停止・アプリ自動起動のサービス登録にパスワードなしの `sudo` が必要（DLAMI の `ubuntu` は可）。社内 AMI で不可なら別の停止手段（EventBridge Scheduler 等）を検討 |
| 接続ソフト | Session Manager plugin の社内配布物（Linux 版の署名検証）、Windows での AWS CLI 導入可否（方式 C） |
| 公開範囲 | 複数人で使う場合の認証・TLS・接続元制限（アプリ単体の `--auth` は平文 HTTP では不十分） |
| データ | 実映像・NuRec 映像の持ち込み可否、保持期間（§9）の社内規程との整合 |
