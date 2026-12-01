# AWS EC2 GPU 環境へのデプロイ手順

`recog-mock` を EC2 の GPU インスタンスで動かす手順です。

> ⚠️ **この手順は未実行です。** 本リポジトリの開発環境には AWS CLI も GPU もないため、
> 以下はドキュメントとして整備したものであり、実際の起動・課金は行っていません。
> 初回は §6 の `smoke_test.py --device cuda` まで通して確認してください。

---

## 0. 認証情報の取り扱い（最初に読んでください）

* **チャットやチケットで共有されたパスワードは、使用後ただちにローテーションしてください。**
  平文で渡った時点で漏洩扱いにするのが安全側です
  （IAM → ユーザー → セキュリティ認証情報 → コンソールパスワードの変更）。
* **認証情報をこのリポジトリにコミットしないでください。** 本リポジトリは public です。
  `.gitignore` で `.env` / `*.pem` / `credentials*` / `secrets*` を除外していますが、
  仕組みではなく運用で守る必要があります。
* IAM ユーザーには MFA を設定してください。
* AWS CLI を使う場合はコンソールのパスワードではなく**アクセスキー**が必要です
  （IAM → ユーザー → セキュリティ認証情報 → アクセスキーを作成）。

```bash
aws configure            # アクセスキー / シークレット / リージョンを設定
aws sts get-caller-identity
```

---

## 1. インスタンス選定

RT-DETRv2-L（ResNet-50-vd バックボーン、約 4,200 万パラメータ）の**推論のみ**です。
fp32 でも VRAM は数 GB で足り、16 GB あれば十分です。

| インスタンス | GPU | VRAM | 用途 |
|---|---|---|---|
| **`g4dn.xlarge`** | NVIDIA T4 | 16 GB | **推奨。** 本用途には十分で最も安価 |
| `g5.xlarge` | NVIDIA A10G | 24 GB | 長尺動画を速く回したい場合 |
| `g6.xlarge` | NVIDIA L4 | 24 GB | A10G 同等〜上、世代が新しい |

* **ストレージ**: gp3 **100 GB** 以上（torch + CUDA ランタイム + モデルで約 10 GB、
  残りをアップロード動画と出力に使います）。
* **リージョン**: 日本から使うなら `ap-northeast-1`（東京）がレイテンシ的に有利です。
* **料金**: 時間課金です。GPU インスタンスは停止し忘れると高額になります（§9）。
  正確な金額は[料金ページ](https://aws.amazon.com/ec2/pricing/on-demand/)で必ず確認してください。

### AMI

**Deep Learning OSS Nvidia Driver AMI GPU PyTorch (Ubuntu 22.04 / 24.04)** を推奨します。
NVIDIA ドライバ・Docker・NVIDIA Container Toolkit が導入済みで、ドライバ導入の手間がありません。

素の Ubuntu を使う場合は §4 の手動セットアップが必要です。

---

## 2. セキュリティグループ

| 方向 | ポート | ソース | 用途 |
|---|---|---|---|
| Inbound | 22 (TCP) | **自分のグローバル IP /32** | SSH |
| Outbound | all | 0.0.0.0/0 | パッケージ取得 |

> 🔒 **7860 番を Inbound で開けないでください。** 本アプリに認証は既定でなく、
> アップロードされた映像がそのまま読める状態になります。
> アクセスは §7 の **SSH ポートフォワード**で行います。

---

## 3. インスタンスの起動

### 3.1 マネジメントコンソール

1. 社内標準で指定されたサインイン URL から
   IAM ユーザーでログインします。
2. リージョンを `ap-northeast-1` に切り替えます。
3. **EC2 → インスタンスを起動**。
4. AMI: 「Deep Learning OSS Nvidia Driver AMI GPU PyTorch」を検索して選択。
5. インスタンスタイプ: `g4dn.xlarge`。
6. キーペア: 新規作成し `.pem` を安全に保管（`chmod 400`）。
7. ネットワーク設定: §2 のセキュリティグループ。**パブリック IP の自動割り当てを有効**に。
8. ストレージ: gp3 100 GB。
9. 「インスタンスを起動」。

### 3.2 AWS CLI

```bash
REGION=ap-northeast-1
AMI=$(aws ssm get-parameters --region $REGION \
  --names /aws/service/deeplearning/ami/x86_64/base-oss-nvidia-driver-gpu-ubuntu-22.04/latest/ami-id \
  --query 'Parameters[0].Value' --output text)
MYIP=$(curl -s https://checkip.amazonaws.com)

aws ec2 create-security-group --region $REGION \
  --group-name recog-mock-sg --description "recog-mock: SSH only"
aws ec2 authorize-security-group-ingress --region $REGION \
  --group-name recog-mock-sg --protocol tcp --port 22 --cidr ${MYIP}/32

aws ec2 run-instances --region $REGION \
  --image-id "$AMI" \
  --instance-type g4dn.xlarge \
  --key-name <YOUR_KEY_NAME> \
  --security-groups recog-mock-sg \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":100,"VolumeType":"gp3"}}]' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=recog-mock},{Key=Project,Value=nurec-eval}]'
```

> AMI のパス名は AMI 系列によって変わります。見つからない場合は
> `aws ssm get-parameters-by-path --path /aws/service/deeplearning --recursive` で探すか、
> コンソールで AMI を選んでください。

---

## 4. 接続とドライバ確認

```bash
ssh -i <YOUR_KEY>.pem ubuntu@<PUBLIC_IP>
nvidia-smi          # GPU が見えること
docker --version
```

### 素の Ubuntu を使った場合のみ（DL AMI なら不要）

```bash
sudo apt-get update && sudo apt-get install -y ubuntu-drivers-common
sudo ubuntu-drivers install
sudo reboot                      # 再接続後に nvidia-smi を確認

# Docker
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER && newgrp docker

# NVIDIA Container Toolkit
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker

# 確認
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

---

## 5. デプロイ

```bash
git clone https://github.com/frtkng/recog-mock.git
cd recog-mock
```

### 5.1 Docker（推奨）

```bash
docker build -t recog-mock .          # 初回はモデル取得込みで 10〜20 分程度
docker run -d --name recog-mock --gpus all \
  -p 127.0.0.1:7860:7860 \
  -v "$PWD/outputs:/app/outputs" \
  --shm-size=2g --restart unless-stopped \
  recog-mock

docker logs -f recog-mock             # "model ready: device=cuda" を確認
```

または `docker compose up -d --build`。

### 5.2 venv で直接

```bash
sudo apt-get update && sudo apt-get install -y python3-venv ffmpeg
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python main.py --host 127.0.0.1 --port 7860 --device cuda --require-gpu
```

`--require-gpu` を付けると、CUDA が使えず CPU にフォールバックした場合に
**黙って遅い CPU 推論を始めるのではなく起動に失敗**します。本番では必ず付けてください。

---

## 6. 動作確認

```bash
# コンテナの場合
docker exec -it recog-mock python scripts/smoke_test.py --device cuda

# venv の場合
python scripts/make_sample_videos.py --image <人物の写真>.jpg --outdir samples
python scripts/smoke_test.py --device cuda
```

モデルロード → 推論 → 時刻対応 → 評価 → 再閾値化 → CSV/MP4 出力までを通しで検証し、
全チェック通過で終了コード 0 を返します。

GPU では 1 フレームあたり数十 ms 程度になるはずです
（参考: 16 コア CPU では 600〜800 ms でした）。期待より遅い場合は
`nvidia-smi` で GPU が使われているか、`--batch-size` を増やせるかを確認してください。

```bash
pytest                                # 比較ロジックの単体テスト（GPU 不要）
```

---

## 7. アクセス（SSH ポートフォワード）

**手元の PC から:**

```bash
ssh -i <YOUR_KEY>.pem -L 7860:localhost:7860 ubuntu@<PUBLIC_IP>
```

接続したまま、ブラウザで <http://localhost:7860> を開きます。
アプリは EC2 の `127.0.0.1` にだけ bind されているため、インターネットには露出しません。

### 複数人で使う場合

SSH トンネルが現実的でなければ、以下を**すべて**満たしてください。

1. ALB または nginx で **TLS 終端**（ACM 証明書）
2. `--auth user:password`、できれば ALB の OIDC / Cognito 認証
3. セキュリティグループの 443 を**社内 IP レンジに限定**

アプリ側は `--host 0.0.0.0` にしますが、**セキュリティグループは引き続きプロキシのみ許可**します。

---

## 8. 常駐化（venv 運用の場合）

```bash
sudo tee /etc/systemd/system/recog-mock.service >/dev/null <<'UNIT'
[Unit]
Description=recog-mock RT-DETRv2-L evaluator
After=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/recog-mock
Environment=GRADIO_ANALYTICS_ENABLED=False
Environment=HF_HUB_DISABLE_TELEMETRY=1
ExecStart=/home/ubuntu/recog-mock/.venv/bin/python main.py \
  --host 127.0.0.1 --port 7860 --device cuda --require-gpu
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now recog-mock
journalctl -u recog-mock -f
```

---

## 9. コスト管理（重要）

GPU インスタンスは**動かした時間だけ課金**されます。止め忘れが最大のリスクです。

```bash
# 使い終わったら停止（EBS 料金のみ残る）
aws ec2 stop-instances --region ap-northeast-1 --instance-ids <INSTANCE_ID>

# 完全に不要になったら削除
aws ec2 terminate-instances --region ap-northeast-1 --instance-ids <INSTANCE_ID>
```

推奨:

* **AWS Budgets** で月次予算とアラートメールを設定する。
* CloudWatch アラームで「CPU 使用率が一定以下の状態が N 時間続いたら自動停止」を設定する。
* `Project=nurec-eval` などのタグを付け、コストエクスプローラで追跡する。
* 作業終了時は停止する運用をチームで決めておく。

---

## 10. トラブルシュート

| 症状 | 確認すること |
|---|---|
| `--require-gpu` で起動失敗 | `nvidia-smi` / コンテナなら `--gpus all` を付けたか / Container Toolkit 設定 |
| 推論が CPU 並みに遅い | `manifest.json` の `resolved.device` が `cuda` か。起動ログにも出ます |
| 出力 MP4 がブラウザで再生できない | FFmpeg がない環境です。`ffmpeg -version` を確認。Docker には同梱済み |
| アップロードが失敗する | `--max-file-size` を上げる。EBS の空き容量も確認 |
| CUDA out of memory | `--batch-size` を下げる（4 や 2）／評価 fps を下げる |
| モデル取得で止まる | 初回のみ Hub へ接続します。オフラインなら `hf_cache` を持ち込み `HF_HUB_OFFLINE=1` |
| ブラウザが真っ白 | SSH トンネルが生きているか、`docker logs recog-mock` にエラーがないか |
