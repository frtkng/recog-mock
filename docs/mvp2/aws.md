# MVP2 の AWS 手順（構築・起動・停止・削除）

MVP1 と同じスクリプト `scripts/aws/recog-aws.sh` と同じ運用ルール（docs/deploy_ec2.md）を、MVP2 用の設定ファイルで使う。
MVP2 のリソースはスタック名 `recog-mock-mvp2`（名前の接頭辞と `Project` タグ）で、MVP1（`recog-mock…`）のリソースには触れない。
**AWS リソースの作成・変更・削除、費用が発生する操作は利用者の承認を得てから行う。**

## 1. 構成と費用（東京、2026-12-12 の AWS Pricing API で取得）

| 項目 | 値 |
|---|---|
| インスタンス | g6e.xlarge（NVIDIA L40S 48GB ×1、4 vCPU、RAM 32 GiB）、オンデマンド **$2.699/時** |
| ディスク | gp3 200 GB（暗号化）**$0.096/GB 月 → 停止中も約 $19.2/月** |
| AMI | Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04)（実測: ドライバ 595.112.13、CUDA 13.2、Docker 29.10.2、NVIDIA Container Toolkit 1.20.2） |
| NIM | `nvcr.io/nim/nvidia/cosmos3:2.2.0`（イメージ 35.9 GB）。モデルキャッシュ 12 GB（`~/recog-mvp2/nim-cache`、EBS 上で再利用） |
| その他 | SG（インバウンド 0 件）、IAM ロール（SSM と NGC キーのパラメータ読み取りのみ）、SSM パラメータ（SecureString、Standard は無料） |
| 必要な枠 | G 系オンデマンド vCPU 4 以上（東京は 8。us-east-1・us-west-2 は 0 で申請が必要） |

参考: g6e.2xlarge（RAM 64 GiB）$3.252/時、us-east-1 の g6e.xlarge $1.861/時。
データ転送: NIM・モデルの取得は受信（無料）。ブラウザとの通信は SSM 経由で少量。

## 2. 準備（初回のみ）

```bash
cp cosmos_mvp/ops/aws-mvp2.env.example deploy/aws-mvp2.env   # deploy/ は git 管理外
$EDITOR deploy/aws-mvp2.env                                   # AWS_REGION（・AWS_PROFILE・WIN_SSM_PLUGIN）
export RECOG_AWS_ENV=deploy/aws-mvp2.env
scripts/aws/recog-aws.sh check            # 読み取りのみ: 認証、G 系枠、AMI、サブネット、NGC キーの有無、自動停止
```

NGC API キー（NVIDIA Developer Program への登録・規約への同意は利用者本人が行う）:

```bash
scripts/aws/recog-aws.sh ngc-key          # 利用者が自分の端末で実行。入力は表示されない
```

キーは SSM Parameter Store の SecureString `/recog-mock-mvp2/ngc-api-key` に保存される。コマンド引数・履歴・ログ・Git に残らない
（CloudTrail は SecureString の値を記録しない）。`down` で削除される。

## 3. 構築とデプロイ（管理者）

```bash
scripts/aws/recog-aws.sh up --yes         # IAM ロール・SG・インスタンス作成、SSM 接続まで待つ（実測 約 2 分）
scripts/aws/recog-aws.sh deploy           # ホストで cosmos_mvp/ops/ec2/setup.sh を実行
scripts/aws/recog-aws.sh smoke            # デプロイ判定（cosmos_mvp/ops/ec2/smoke.sh）
```

`deploy` の内容（実測は 2026-12-12 初回）:
1. ホスト確認（ドライバ 580 以上が必要。NVIDIA の推奨は 595.58.03 以上）
2. リポジトリの指定コミットを checkout（push 済みであること）
3. NIM イメージの取得: SSM からキーを読み `docker login --password-stdin` → `docker pull`（**261 秒**）→ `docker logout`
4. アプリイメージのビルド（**73 秒**）
5. 起動時ユニット: `recog-autostop.service`（MVP1 と同じ自動停止）、`recog-mvp2.service`（起動時に NIM とアプリを開始）
6. 開始。NIM は初回にモデルをダウンロードする（**コンテナ起動から準備完了まで 9 分 31 秒**、うちダウンロード約 4 分）

ホストでの操作（`run -c` または `app <cmd>`）:

```bash
scripts/aws/recog-aws.sh app status       # コンテナ、アプリ・NIM の応答、GPU メモリ、自動停止の予定
scripts/aws/recog-aws.sh app nim-info     # /v1/metadata・/v1/manifest・/v1/models・/v1/version
scripts/aws/recog-aws.sh app logs nim 200
scripts/aws/recog-aws.sh run -c 'cd ~/recog-mock && cosmos_mvp/ops/ec2/stack.sh wait-nim 1800'
```

## 4. 利用（接続）

```bash
RECOG_AWS_ENV=deploy/aws-mvp2.env scripts/aws/recog-aws.sh connect
```

停止中なら起動し、アプリが応答したら http://localhost:7860/ を開く（Ctrl+C で切断）。手順と権限は MVP1 と同じ（docs/deploy_ec2.md §3.2・§5.4・§7）。
アプリは NIM の準備ができる前から応答する。画面上部の表示が「not ready」の間は推論できない。

## 5. 停止・再開・削除

* **自動停止**: 毎日 22:00（日本時間）。21:30〜翌 6:00 の起動は 2 時間後。起動のたびに予約される（MVP1 と同じ `scripts/ec2/autostop.sh`）。
* 手動停止: `scripts/aws/recog-aws.sh stop`。停止中の課金は EBS（約 $19.2/月）のみ。
* 再開: `connect`（利用者）または `start`（管理者）。モデルはキャッシュから読み込む（再ダウンロードしない）。
* **削除**: `scripts/aws/recog-aws.sh down --yes` — インスタンス（EBS ごと）、SG、IAM ロール（NGC 用のインラインポリシーを含む）、
  インスタンスプロファイル、NGC キーのパラメータを削除し、`Project=recog-mock-mvp2` のリソースと NGC パラメータが残っていないことを確認する。

## 6. 注意

* 実行中の `recog-aws.sh` は編集しない（MVP1 の教訓）。
* SSM の対話セッション経由で大きなデータ（画像の base64 など）を出力すると崩れる。結果ファイルの取得は SSM ポートフォワード
  （`tunnel`）でアプリから HTTP で取るか、ホスト上で縮小してから取る。WSL2 の通信が遅い問題は docs/deploy_ec2.md §7 を参照。
* **トンネルを止めるときは `terminate-session` まで行う。** Linux 版プラグインをシグナルで止めてもサーバ側のセッションが
  「Connected」のまま残り、その間は同じ端末からの後続の SSM セッション（`run` など）が応答を受け取れなかった（2026-12-12 実測）。
  `tunnel` を Ctrl+C で終えれば、スクリプトが自分のセッションを閉じる。
* NIM のポート（8000）はホストの 127.0.0.1 のみ。調査で直接使うときは `REMOTE_PORT=8000 LOCAL_PORT=18000 ... tunnel`。
