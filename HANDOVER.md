# HANDOVER — recog-mock 引き継ぎ資料

別の PC・AWS アカウント・Claude Code セッションで作業を再開するための資料です（最終更新: 2026-12-02）。
開発ルールは [CLAUDE.md](CLAUDE.md)、利用方法は [README.md](README.md)、AWS 手順は [docs/deploy_ec2.md](docs/deploy_ec2.md)、
検証結果の詳細は [docs/validation/index.html](docs/validation/index.html) にあります。

## 現在の開発状況（2026-12-02）

* アプリ（RT-DETRv2-L による認識一致性評価、Gradio UI）は機能がそろい、**個人 AWS の g4dn.xlarge（Tesla T4）で検証済み**です。
  Windows の Edge から、静止画・MP4 のアップロード → GPU 推論 → 結果表示 → ペアの一致性評価 → 閾値変更 → CSV / manifest / MP4 のダウンロードまで、
  ブラウザ E2E 64/64・GPU スモーク 22/22・単体テスト 197 件（ローカル・新規 clone・イメージ内）が通りました。
* AWS は `scripts/aws/recog-aws.sh` で作成 → デプロイ → 削除まで実施し、**個人 AWS に本作業のリソースは残っていません**。
* 社内 AWS の認証・ネットワーク・セキュリティ要件は**未確認**で、推測では実装していません。

## ブランチとコミット

| 項目 | 値 |
|---|---|
| 作業ブランチ | `dev`（GitHub に push 済み。**`main` へは未マージ**。マージは承認後） |
| `main` | `801958f`（MVP。`dev` の変更は含まない） |
| 検証したイメージのコミット | ビルド時 `a9206d07f45e85ad77502126a85dd88eb6c2bece`（イメージ・manifest・画面に記録）＝ 現在のブランチの `a8eca33a8fba4978f7050b82da6818309d12e1b5`（下の「履歴の書き換え」参照。実行コードは同一） |
| それ以降 | 文書・検証レポート・検証用スクリプトのみ（`app/`・`main.py`・Dockerfile・依存の版は変更なし。`constraints.txt` はコメント 1 行のみ）。最新は `git log -1` で確認 |

| コミット | 内容 |
|---|---|
| `a405dd8` | 初期レビューの指摘への対応（Single Target Mode、解像度差での幾何評価禁止、検知維持率、前提条件の明示、SHA 固定、GPU 必須など） |
| `cb0c7a5` / `ab48a98` | 1 回目の AWS 検証で見つけた不具合の修正と記録 |
| `9e68c77` | AWS 操作スクリプト（`scripts/aws/`）と GPU ホスト用スクリプト（`scripts/ec2/`） |
| `7165ae3` / `fa7e63e` | 依存の全固定（`constraints.txt`・digest）、E2E 用 `elem_id`、推論ログ、E2E ツール |
| `a8eca33` | 検出表のカテゴリ列、E2E とトンネルの改善 |
| `be53613` / `683ad81` 以降 | CLAUDE.md・HANDOVER.md・検証レポート（`docs/validation/`）・手順書、ブランチ名・用語の変更 |


### 履歴の書き換え（2026-12-02）

ブランチ名を `dev` に変えた際、社内用語を一般的な表現に置き換えるため `dev` の履歴を書き換え（`main` は対象外）、全コミットの SHA が変わりました。書き換え前後の各コミットについて、差分が置換だけであることを全ファイルで照合済みです（実行コード・Dockerfile・依存は同一。変わったのは文書、コメント、テストの説明文の文言）。検証時のイメージ・manifest・スクリーンショット・ログには、ビルド時の SHA（左列）が記録されています。

| ビルド・検証時の SHA | 現在の SHA |
|---|---|
| `e0bfdcb1945eb5714f220b5f06a9f121cd335398` | `a405dd878842ee4d08aa39d08e302c3742263f7f` |
| `071c57909d5dbeb04602ccd1056243211a5843e7` | `cb0c7a5c9328cde91bae19291d93bdd6d74cb5bb` |
| `c6724596188c9f34395d1bffabc88c68d359914c` | `ab48a98e1fc3aead3d3629bef313e38f7848565f` |
| `0bca023f922de2e3951e1af08583865818a95f29` | `9e68c774473e1a03b3f9509241927315e6320775` |
| `596cddf13245a1465ddd90ded890dd33dc139504` | `7165ae3676dda2e7ce97a596acbda9df27740ba8` |
| `dd4c2532aaefcb2234fe2ce7320f76681283a757` | `fa7e63e5265bb6a8d4651571062811cd557a995a` |
| `a9206d07f45e85ad77502126a85dd88eb6c2bece` | `a8eca33a8fba4978f7050b82da6818309d12e1b5` |
| `22f9ccbe6eaefd824a3b5fd17f458b6418154cf1` | `be53613edead91a494fd90c547692e7ab6dd3087` |
| `4f122016e320b245b92090357e5ca5c7324a7c78` | `683ad81a4d78939c3acf23e38392a40684617a94` |

旧 SHA のコミットはどのブランチからも参照されませんが、GitHub 上では SHA を直接指定すると一定期間表示される場合があります。

## 主要な設計判断とその理由

| 判断 | 理由 |
|---|---|
| Ground Truth を使わず、2 つの検出結果の**一致**だけを測る | 実映像の検出結果も正解ではないため。「見落とし率」「誤検知率」の表現を禁止 |
| `neither`（両方未検出）を評価対象から除外し、件数は表示 | 人物のいない区間が長いほど一致率が水増しされるのを防ぐ |
| Detection Retention Rate = `both / (both + real_only)` | 「実映像で見えた人物を、生成映像でも保てたか」を直接表す |
| Single Target Mode（既定 ON）で IoU 閾値なしに IoU を集計（0 を含む） | IoU マッチングだけだと、大きくずれた検知が集計から落ちて平均 IoU が良く見える |
| 解像度が違うペアでは幾何指標を算出しない | 画角・クロップが違う可能性があり、座標の拡大縮小や正規化では正しく比較できない |
| raw スコア 0.05 で 1 回だけ推論してキャッシュ。閾値はフィルタ | 閾値を動かしても再推論せず、操作順で結果が変わらない |
| モデルをコミット SHA で固定し、ロードしたスナップショットを検証 | 同じ名前のモデルが更新されても結果が変わらない |
| 依存を `constraints.txt`（全 87 パッケージ）とベースイメージ digest で固定 | 別環境での再ビルドで同じ構成になる（イメージ内テストで照合） |
| Docker は GPU 必須。GPU がなければ終了コード 2 | CPU で黙って遅く動き、性能や結果を誤認するのを防ぐ |
| SG のインバウンド 0 件、アプリはホストの 127.0.0.1 のみ。接続は SSM ポートフォワード | インターネットに公開しない。SSH 鍵も不要 |
| AWS は CLI スクリプト（`scripts/aws/recog-aws.sh`）。IaC は入れない | PoC のため。環境固有値は `deploy/aws.env` に分離し、`EXISTING_*` で既存の SG / プロファイルも使えるので、将来 IaC に移す場合も境界が明確 |
| リモート実行は Run Command ではなく Session Manager セッション | 検証時、新しいインスタンスで Run Command が AccessDenied になった（原因未特定）。セッションはポートフォワードと同じ経路で動作 |
| Windows からは Windows 版 plugin（署名確認済み）でトンネルを張る | WSL2（NAT モード）の送信が極端に遅く、WSL 経由のトンネルでは動画の転送が実用にならなかった |

## 実施済みの作業

1. 初期レビューの指摘 10 件への対応（評価指標・再現性・デプロイ設定。詳細は README §3・§8）。
2. AWS 検証 1 回目（個人アカウント）: GPU スモーク・API 経由の E2E、Windows からの到達確認、不具合 4 件の修正。
3. AWS 検証 2 回目（本資料の時点）:
   * 構築・デプロイ・削除のスクリプト化（`scripts/aws/recog-aws.sh`、`scripts/ec2/*.sh`）。アカウント固有値は `deploy/aws.env` に分離。
   * 依存の全固定（`constraints.txt`、ベースイメージ digest）とイメージ内での一致検査。
   * Windows の Edge による**ブラウザ E2E**（`scripts/e2e/browser_e2e.py`）、GPU 使用状況・推論ログの取得、1080p・20 秒の性能測定。
   * WSL2 の通信が遅い原因の特定と対策（送信チェックサムオフロード。Windows 版 plugin の経路）。
   * アップロード TTL と出力保持期間の削除動作を、短い設定で確認。
   * 新規 clone からのローカル構築（CPU）を確認。
   * 検証レポート（[docs/validation/index.html](docs/validation/index.html)）と引き継ぎ文書を作成。

## 発生した問題と解決方法

| 問題 | 解決 / 現状 |
|---|---|
| WSL2 経由の SSM トンネルが 10〜30 KB/s | WSL2（NAT）の送信チェックサムオフロードが原因。`sudo ethtool -K eth0 tx off`（一時的）で約 700 KB/s。恒久策として Windows 版 plugin でトンネルを張る方式 A を採用（docs/deploy_ec2.md §7） |
| Run Command（`send-command`）が全文書で AccessDenied | **原因未特定**。リモート実行は Session Manager セッション（`AWS-StartInteractiveCommand`）に切り替え済み |
| 擬似端末経由で取得した `pip freeze` に `^@` が混入し pip が失敗 | 除去・書式テスト追加。リモート出力からも除去 |
| トンネル終了時に並行するトンネルまで切れる | 各セッションに一意の理由を付け、自分のものだけ終了 |
| UI の検出表にカテゴリ列がない | `label` 列を追加 |
| 推論が GPU で行われた証跡がログにない | 推論ごとにデバイス・フレーム数・時間を INFO で出力 |
| コンテナを作り直すと推論ログが消える | **証跡（`docker compose logs`）はコンテナを再作成する前に回収する**。今回は E2E を再実行して取得し直した |
| 実行中のスクリプトを編集すると bash が途中で構文エラー | 実行中の `recog-aws.sh` は編集しない |
| `pkill -f <パターン>` が自分自身のシェルまで終了させる | パターンを含むコマンドラインから `pkill -f` を使わない（PID を指定する） |

その他（テストスクリプト側の判定不備など）は [検証レポート §17](docs/validation/index.html#issues)。

## 確認済み事項・未確認事項

* **確認済み**: [検証レポート §5・§6](docs/validation/index.html#results)（検証項目・期待結果・実測結果・合否、テスト区分ごとの結果）。
* **未確認**（詳細はレポート §18）:
  1. 実際の NuRec 生成映像・実カメラ映像、20 秒超・1080p 超・可変フレームレートの入力
  2. 人が画面を見ながら操作する確認（今回は Edge の自動操作。手動手順は docs/deploy_ec2.md §7.4）
  3. 社内 AWS の認証・権限・ネットワーク（docs/deploy_ec2.md §12）
  4. 最小権限 IAM ポリシー、プライベートサブネット・VPC エンドポイント構成
  5. Linux 版 Session Manager plugin の署名検証、Windows への AWS CLI 正式導入（方式 C）、WSL2 対策の恒久化
  6. Run Command の AccessDenied の原因、自動停止タイマーの実際の発動、複数人利用時の認証・TLS

## 残課題（優先順）

1. **社内 AWS の前提確認**（認証方式、使えるサブネット・外向き経路、IAM 権限、AMI、GPU クォータ）→ `deploy/aws.env` の設定と `check`。
2. **実データでの評価**: 実映像と NuRec 生成映像のペアで、時刻同期（CFR・オフセット）と処理時間を確認。
3. **社内 PC の接続方式の決定**（方式 A / C）と Session Manager plugin の配布物・署名の確認。
4. 長尺動画の所要時間の確認（必要なら評価 fps を下げる運用。最適化はその後に判断）。
5. `dev` の `main` へのマージ（承認後）。

## 課金対象リソース

* **本作業で作成したリソースはすべて削除済み**（`recog-aws.sh down --yes` で「nothing left」を確認。EC2・EBS・SG・IAM ロール／プロファイル）。
* 個人アカウントに以前からある未割り当ての Elastic IP（1 件）とスナップショット（2 件）は本作業の管理外で、触れていません（少額の課金対象）。
* 費用の目安: g4dn.xlarge は稼働中 $0.71/時（東京）。検証 2 回で合計 約 3 時間強の稼働。

## 別の Claude Code セッションで最初に実施すべき作業

1. `CLAUDE.md` → 本ファイル → `README.md` の順に読む（過去のチャット履歴は不要）。
2. ブランチを確認: `git fetch && git checkout dev && git log --oneline -10`。
3. ローカルのテスト環境を作り、全テストを通す（CLAUDE.md §6）:
   `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt -c constraints.txt --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple && python -m pytest -q -o addopts=""`
4. AWS で作業する場合は、**利用者の承認を得てから**:
   `cp docs/aws.env.example deploy/aws.env`（値は利用者に確認）→ `scripts/aws/recog-aws.sh check`（読み取りのみ）→ `up --yes` → `deploy` → `smoke`。
   終了時は `down --yes`。認証情報は読まない・表示しない。
5. Windows からの確認は docs/deploy_ec2.md §7（方式 A を推奨）。ブラウザ E2E は §7.4。
6. 作業後は本ファイルの「現在の開発状況」「残課題」を更新する。

## 手元の PC に残しているもの（参考）

* Windows: ユーザーフォルダの `AppData\Local\recog-mock-tools\`（Windows 版 Session Manager plugin、ポータブル Python＋Playwright、E2E の入出力）。
  インストールやレジストリ・PATH の変更はしていません。不要になればフォルダごと削除できます。
* WSL2: `~/.local/opt/session-manager-plugin`（sudo なしで展開）と `~/.local/bin` のリンク。`ethtool -K eth0 tx off` は WSL の再起動で元に戻ります。

