# HANDOVER — recog-mock 引き継ぎ資料

別の PC・AWS アカウント・Claude Code セッションで作業を再開するための資料です（最終更新: 2026-12-12 夜）。
開発ルールは [CLAUDE.md](CLAUDE.md)、利用方法は [README.md](README.md)、AWS 手順は [docs/deploy_ec2.md](docs/deploy_ec2.md)、
検証結果の詳細は [docs/validation/index.html](docs/validation/index.html) にあります。

## MVP2.1（評価器としての妥当性）の状況 — ブランチ `feature/mvp2.1-evaluator-validation`（2026-12-12）

* **目的**: Cosmos 3 Nano Reasoner を NuRec の品質評価器として、どの条件で、どの評価対象に使えるかを実測で確かめる（仮説 H1〜H6）。
  計画 [docs/mvp2.1/experiment_plan.md](docs/mvp2.1/experiment_plan.md)、結果 [results.md](docs/mvp2.1/results.md)、
  推奨設定 [recommendation.md](docs/mvp2.1/recommendation.md)（機械可読: `cosmos_mvp/exp/configs/mvp2.1/recommended.yaml`）、
  図表 [report/index.html](docs/mvp2.1/report/index.html)。起点はタグ `mvp2-verified`。
* **実施**: 2026-12-12 20:45〜22:48 JST に MVP2 のインスタンスで 21 実験・3,378 リクエスト（API エラー 0、打ち切り 86）。RT-DETRv2-L は手元の CPU。
  GPU 2 時間 3 分（約 $5.5、目標 2 時間を約 3 分超過）。利用者の指示で当日 22:00 の自動停止を取り消し、終了後に手動で停止した。
* **主な所見**: temperature 0.0 + KV キャッシュ再利用 OFF で決定的（同じ設定の反復のばらつき 0）。MVP2 の 0.7 は seed を変えると 12/21 組で回答が変わる。
  選択式・JSON で回答不能・解析エラーがほぼ 0。縮小は小さい対象を崩し、ROI は改善した例がある。Thinking は効果なし／不安定。
  小さい物体の Grounding・小さい文字はぼかしに反応、白黒で信号を green と答える・左端線の消去に反応しない。
  COCO 16 枚で Cosmos g1 の Precision 0.12〜0.31（RT-DETRv2-L 0.61〜0.87）、注釈 0 件の 13 組すべてで箱を返した。
  → VQA（意味の質問）は ROI と組み合わせて使える見込み、物体の検出・個数は RT-DETRv2-L に任せる。
* **集計中に直したこと**: 打ち切りの応答を IoU の比較から除外（`analyze._comparable`）。E2 の中央線の入力が不完全だったことを発見し、
  結論から外して修正版の入力 `center2_*` を追加（未実行）。
* **`main` へは未マージ**。

### MVP2.1 の残課題（優先順）

1. **人による正解の確認**: [docs/mvp2.1/gt_review.md](docs/mvp2.1/gt_review.md) の 42 項目を確認し、`gt.yaml` を `status: confirmed` にする。
   その後 `python -m cosmos_mvp.exp analyze <結果> --out docs/mvp2.1/evidence/summary_<実験>.json` と `python -m cosmos_mvp.exp.report` で再集計（GPU 不要）。
   生の結果は `docs/mvp2.1/evidence/raw/*.results.jsonl.gz`（展開して `<実験>/<ラベル>/results.jsonl` に置けば analyze に渡せる）。
2. **E2 中央線の再実験**（48 リクエスト、GPU 約 20 分・約 $1）: `start` → `deploy` → 
   `run -c 'cd ~/recog-mock && cosmos_mvp/ops/ec2/stack.sh run python -m cosmos_mvp.exp run E2_fade --label default'`
   （ホストの `~/recog-mvp2/outputs/exp/E2_fade/default/` に 1 回目の結果が残っているので、未実行の `center2_*` だけが走る）→ 結果を取得 → `stop`。
3. BF16 との比較（実施するかの判断が必要。モデルのダウンロード約 16 GB、RAM 24 GiB の下限）。
4. ブレーキランプ・ウインカーの点灯が明確な公開画像、NuRec の実画像・生成画像のペアでの確認、推奨設定の別画像での確認。

## MVP2（Cosmos 3 Nano Reasoner）の状況 — ブランチ `feature/mvp2-cosmos3-nano`（2026-12-12）

* **目的**: NVIDIA Cosmos 3 Nano Reasoner（NIM）で、実画像と再構成・生成画像の 2D Grounding と VQA の差を確認できる評価環境（技術探索）。
  仕様の要点は CLAUDE.md §1・§4.1、設計と選定理由は [docs/mvp2/design.md](docs/mvp2/design.md)、実測結果は [docs/mvp2/results.md](docs/mvp2/results.md)、
  AWS 手順は [docs/mvp2/aws.md](docs/mvp2/aws.md)、全ケースの入出力は [docs/mvp2/report/index.html](docs/mvp2/report/index.html)（`python -m cosmos_mvp.report` で生成）。
* **達成**: 個人 AWS（東京・g6e.xlarge・L40S）で公式 NIM `cosmos3:2.2.0`（Reasoner / nano / FP8、digest とプロファイルを固定）が起動し、
  公式サンプルの VQA・Grounding が成功。アプリ（Gradio・CLI・Fake NIM）で静止画 1 枚とペアの評価、BBox 表示、VQA の左右比較、保存・zip が動作。
  実 NIM に対するブラウザ E2E 34/34、スモーク全通過、単体テスト 291 件（MVP1 の回帰を含む）。
* **主な所見**（results.md §7・§11）: 大きな標識・物体は良好。小さい物体・密集場面・路面の絵柄で Grounding が誤る。対象を消すと VQA は `not visible` と
  答えるが Grounding は別の箱を返す。見た目が変わらない再エンコードや反復でも回答が揺れるため、差の判断には反復・統計が要る。
* **検証中に見つけて直した不具合**: EXIF の向き（NIM は適用する）、`/v1/manifest`（9.2 MB）を毎回保存して画面が 100 秒遅れた件、出力の打ち切り（`truncated`）。
* **`main` へは未マージ**（技術検証の結果を見て統合方法を判断した後、承認を得てから）。MVP1 のベースラインはタグ `mvp1-baseline`。

### MVP2 の残課題（優先順）

1. 実際の NuRec 再構成画像と実カメラ画像のペアでの評価（今回は公開写真と人工的な劣化のみ）。
2. 評価器の妥当性 → **MVP2.1 で実施**（上記）。人手の正解の確認と採用判断（A / B / C、仕様 §16）が残る。
3. BF16 プロファイルとの比較（`nim.conf` の `NIM_MODEL_PROFILE` を変える。RAM 不足なら g6e.2xlarge）。
4. 未検証の機能: Grounding の `schema` / `schema_allow_empty` モード、thinking モード、1 回目とそれ以降で出力が変わる原因。
5. MVP2 環境の `down`（削除）の実行確認（コードは実装済み。削除するかは利用者の判断）。

### MVP2 の AWS リソース（課金対象）

* スタック `recog-mock-mvp2`（東京）: EC2 g6e.xlarge・EBS gp3 200 GB・SG（インバウンド 0）・IAM ロール / プロファイル（SSM + NGC パラメータ読み取り）、
  SSM パラメータ `/recog-mock-mvp2/ngc-api-key`（SecureString、利用者が登録）。ID はこの PC の `deploy/state/recog-mock-mvp2.env`（git 管理外）。
* **停止状態で引き渡し**（2026-12-12 22:48 に停止）。費用: 稼働中 $2.699/時、停止中は EBS 約 $19.2/月。毎日 22:00 に自動停止（起動・デプロイのたびに予約。21:30 以降なら 2 時間後）。2026-12-12 の稼働は MVP2 約 3.8 時間（約 $10）+ MVP2.1 約 2.1 時間（約 $5.5）。デプロイ済みコミット `af2c375`（MVP2.1 の実験コード。以降の変更は解析・レポート・文書と E2 の修正入力）。NIM の上書き設定（`nim-env`）は既定に戻してある。再開は `connect`（利用者）または `start`。
* 設定ファイル: `deploy/aws-mvp2.env`（git 管理外。テンプレートは `cosmos_mvp/ops/aws-mvp2.env.example`）。操作は `RECOG_AWS_ENV=deploy/aws-mvp2.env scripts/aws/recog-aws.sh <command>`。

## MVP1 の開発状況（2026-12-03）

* アプリ（RT-DETRv2-L による認識一致性評価、Gradio UI）は機能がそろい、**個人 AWS の g4dn.xlarge（Tesla T4）で検証済み**です。
  Windows の Edge から、静止画・MP4 のアップロード → GPU 推論 → 結果表示 → ペアの一致性評価 → 閾値変更 → CSV / manifest / MP4 のダウンロードまで、
  ブラウザ E2E 64/64・GPU スモーク 22/22・単体テスト 197 件（ローカル・新規 clone・イメージ内）が通りました。
* **運用ルールを実装・検証済み（2026-12-03）**: インスタンスは普段は停止。使う人が `scripts/aws/recog-aws.sh connect` で
  起動・接続し（停止中からでもコマンド 1 回、実測 49〜272 秒）、**毎日 22:00（日本時間）に OS が自動停止**（21:30〜翌 6:00 の起動は 2 時間後）。
  常時起動のフロントサービスは置かない。詳細は docs/deploy_ec2.md §5.4・§11、結果は検証レポート §20。
* **個人 AWS の検証環境は 2026-12-12 に削除しました**（下の「課金対象リソース」）。再び使うときは `up --yes` → `deploy` で作り直します。
* 社内 AWS の認証・ネットワーク・セキュリティ要件は**未確認**で、推測では実装していません。

## ブランチとコミット

| 項目 | 値 |
|---|---|
| 作業ブランチ | `dev`（GitHub に push 済み）。`main` へのマージは承認後 |
| `main` | `dev` と同じ。2026-12-12 に承認を得て、2026-12-03 の運用ルール対応（`164df11`〜）を fast-forward で取り込み済み（その前は 2026-12-02 に `b750019` まで取り込み） |
| 検証したイメージのコミット | ビルド時 `a9206d07f45e85ad77502126a85dd88eb6c2bece`（イメージ・manifest・画面に記録）＝ 現在のブランチの `a8eca33a8fba4978f7050b82da6818309d12e1b5`（下の「履歴の書き換え」参照。実行コードは同一） |
| 2026-12-02 の検証以降 | `b750019` までは文書・検証レポート・検証用スクリプトのみ。2026-12-03 の `164df11`〜`65ec3df` で `app/`・`main.py`・Dockerfile（ヘルスチェックの猶予のみ）・スクリプトを変更し、**`65ec3df` を AWS でビルド・GPU スモーク・ブラウザ E2E まで確認済み**（レポート §20）。依存の版は変更なし。最新は `git log -1` で確認 |

| コミット | 内容 |
|---|---|
| `a405dd8` | 初期レビューの指摘への対応（Single Target Mode、解像度差での幾何評価禁止、検知維持率、前提条件の明示、SHA 固定、GPU 必須など） |
| `cb0c7a5` / `ab48a98` | 1 回目の AWS 検証で見つけた不具合の修正と記録 |
| `9e68c77` | AWS 操作スクリプト（`scripts/aws/`）と GPU ホスト用スクリプト（`scripts/ec2/`） |
| `7165ae3` / `fa7e63e` | 依存の全固定（`constraints.txt`・digest）、E2E 用 `elem_id`、推論ログ、E2E ツール |
| `a8eca33` | 検出表のカテゴリ列、E2E とトンネルの改善 |
| `be53613` / `683ad81` 以降 | CLAUDE.md・HANDOVER.md・検証レポート（`docs/validation/`）・手順書、ブランチ名・用語の変更 |
| `164df11` | 運用ルール: `connect`、起動ごとの自動停止（`scripts/ec2/autostop.sh`）、アプリの自動起動、停止予定時刻の表示 |
| `4e29094` / `fea8902` / `65ec3df` | AWS 検証で見つけた点の修正: 起動時のウォームアップ、ヘルスチェックの猶予、停止時に `connect` を終える処理、イメージ内テスト |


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
| 起動は利用者の `connect`、停止は OS の自動停止。前段の常時起動サービスは置かない | 利用者は SSM でつなぐために手元でコマンドを実行するので、そこに起動を含めれば追加費用ゼロ。前段サービスは社内網から届かない可能性があり、認証も別に必要になる |
| 自動停止は起動のたびに予約（user-data と systemd）。設定が不正でも無効にしない | 以前のタイマーは初回起動時だけで、2 回目以降は止まらなかった。コスト対策が黙って外れるのを防ぐ |
| `connect` は利用者用の最小権限（DescribeInstances・StartInstances・ポートフォワード・自分のセッション終了）だけで動く | 利用者にリモートコマンドや停止の権限を渡さない。準備完了はトンネル越しの HTTP で確認 |
| 起動時にウォームアップ推論をしてから待ち受ける | 停止中からの起動直後、最初の推論に 53 秒かかった回があった。待ち時間を `connect` の待機中に移す |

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
4. 運用ルールの実装と AWS 検証（2026-12-03、レポート §20）:
   * `connect`（停止中なら起動 → 準備完了待ち → トンネル）、起動ごとの自動停止、アプリの自動起動、停止予定時刻の画面表示。
   * 個人 AWS で、初回起動時の予約、停止中からの `connect`（3 回）、ブラウザ E2E 45/45（2 回）、予定時刻での自動停止、
     次回起動時の再予約、`deploy` での既定値への復帰、GPU スモーク 22/22 を確認。利用者用ポリシーは IAM ポリシーシミュレータで 13/13。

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
| `pkill -f <パターン>` が自分自身のシェルまで終了させる | パターンを含むコマンドラインから `pkill -f` を使わない（PID を指定する）。`pgrep -f` の確認も同様に自分に一致する |
| 自動停止タイマーが初回起動時しか動かない | 起動ごとに予約する systemd ユニット（`recog-autostop.service`）に変更 |
| 停止中から起動した直後、最初の推論が 53 秒 | 起動時のウォームアップを追加。ヘルスチェックの猶予（180→600 秒）と `app.sh` の待ち時間も延長。2・3 回目の起動では遅さが再現せず、原因は未特定 |
| インスタンスが止まっても `connect` が終わらない（SSM セッションが 6 分以上 Connected のまま） | トンネル越しの応答が 60 秒途絶えたら、自分のセッションを閉じて終了するようにした |
| イメージ内のテストが失敗（`docs/` がイメージにない、イメージの `RECOG_REQUIRE_GPU=1`） | テスト側でスキップ・環境変数の解除。**新しいテストは `scripts/ec2/smoke.sh`（イメージ内）でも通るか確認する** |
| 背景実行した `connect` を止めたつもりが、外側のシェルだけ止めていた | `A && B &` の `$!` はサブシェル。止めたいスクリプトは単独のコマンドとして `&` で起動し、その PID を使う |

その他（テストスクリプト側の判定不備など）は [検証レポート §17](docs/validation/index.html#issues)。

## 確認済み事項・未確認事項

* **確認済み**: [検証レポート §5・§6](docs/validation/index.html#results)（検証項目・期待結果・実測結果・合否、テスト区分ごとの結果）。
* **未確認**（詳細はレポート §18）:
  1. 実際の NuRec 生成映像・実カメラ映像、20 秒超・1080p 超・可変フレームレートの入力
  2. 人が画面を見ながら操作する確認（今回は Edge の自動操作。手動手順は docs/deploy_ec2.md §7.4）
  3. 社内 AWS の認証・権限・ネットワーク（docs/deploy_ec2.md §12）
  4. 最小権限 IAM ポリシー、プライベートサブネット・VPC エンドポイント構成
  5. Linux 版 Session Manager plugin の署名検証、Windows への AWS CLI 正式導入（方式 C）、WSL2 対策の恒久化
  6. Run Command の AccessDenied の原因、複数人利用時の認証・TLS
  7. 利用者用の最小権限ポリシー（docs/deploy_ec2.md §3.2）を付けた実ユーザーでの `connect`（シミュレータでの評価のみ）
  8. 社内 AWS で Session Manager が使えるか（使えなければ `connect` / `deploy` の SSH 対応が必要）
  9. 停止中からの起動時間のばらつき（49〜272 秒）と、1 回目だけ遅かった原因

## 残課題（優先順）

1. **社内 AWS の前提確認**（認証方式、**Session Manager の可否**、使えるサブネット・外向き経路、IAM 権限（管理者用・利用者用）、AMI、GPU クォータ、ホストのパスワードなし sudo）→ `deploy/aws.env` の設定と `check`。
2. **実データでの評価**: 実映像と NuRec 生成映像のペアで、時刻同期（CFR・オフセット）と処理時間を確認。
3. **社内 PC の接続方式の決定**（方式 A / C）と Session Manager plugin の配布物・署名の確認。
4. 長尺動画の所要時間の確認（必要なら評価 fps を下げる運用。最適化はその後に判断）。

## 課金対象リソース

* **本作業で作成したリソースは残っていません（2026-12-12 確認）。**
  * 2026-12-03 に作成した検証環境（スタック名 `recog-mock-verify`、東京リージョン）は、利用者の指示で 2026-12-12 に削除しました。
    削除の前の確認で、EC2 インスタンスはすでに終了済みで一覧に出てこず、EBS ボリュームも残っていませんでした（いつ・誰が終了したかは未確認）。
    残っていた SG・IAM ロール・インスタンスプロファイルを `down --yes` で削除し、「nothing left」を確認しました。
    手元の状態ファイルに残っていた終了済みインスタンスの ID は、`down` が止まらないよう事前に空にしています。
  * 同日、終了済みインスタンス宛てに Active のまま残っていた、本作業のトンネルの SSM セッション記録 2 件を終了しました。
  * 全リージョンで `Project=recog*` タグのインスタンス・ボリューム、`recog*` 名の SG、`recog*` 名の IAM ロール・インスタンスプロファイルが 0 件であることを確認しました。
* 2026-12-02 の検証で作成したリソースは削除済み（`down --yes` で「nothing left」を確認）。
* 以前この節に記載していた、個人アカウントに以前からある未割り当ての Elastic IP（1 件）とスナップショット（2 件）は、2026-12-12 の確認時点で東京リージョンにありませんでした（本作業では触れていません）。
* 再び作る場合の課金: 停止中は EBS の約 $9.6/月のみ。`connect` で起動すると $0.71/時（東京）で、その日の 22:00 に自動停止。
* 費用の目安: g4dn.xlarge は稼働中 $0.71/時（東京）。検証 2 回で合計 約 3 時間強、2026-12-03 の検証で約 1 時間の稼働。

## 別の Claude Code セッションで最初に実施すべき作業

1. `CLAUDE.md` → 本ファイル → `README.md` の順に読む（過去のチャット履歴は不要）。
2. ブランチを確認: `git fetch && git checkout dev && git log --oneline -10`（MVP1）。**MVP2 は `git checkout feature/mvp2-cosmos3-nano`**。
3. ローカルのテスト環境を作り、全テストを通す（CLAUDE.md §6）:
   `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt -c constraints.txt --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple && python -m pytest -q -o addopts=""`
4. AWS で作業する場合は、**利用者の承認を得てから**:
   `cp docs/aws.env.example deploy/aws.env`（値は利用者に確認）→ `scripts/aws/recog-aws.sh check`（読み取りのみ）→ `up --yes` → `deploy` → `smoke`。
   終了時は `down --yes`。認証情報は読まない・表示しない。
5. Windows からの利用は `scripts/aws/recog-aws.sh connect`（docs/deploy_ec2.md §5.4・§7）。ブラウザ E2E は §7.4。
   **MVP2** は `RECOG_AWS_ENV=deploy/aws-mvp2.env` を付けて同じコマンド（docs/mvp2/aws.md）。NGC キーは利用者が `ngc-key` で登録する。
   MVP2 の検証は `stack.sh run python -m cosmos_mvp.verify`、ブラウザ E2E は `cosmos_mvp/e2e_browser.py`（Windows の Edge から SSM トンネル経由）。
   GPU なしの開発は Fake NIM（`python -m cosmos_mvp.fake_nim`）。結果ファイルの取得は Windows 版プラグインのトンネル + Windows の curl が速い
   （SSM の対話セッションで大きな出力を流すと崩れる。トンネルを止めたらサーバ側のセッションも閉じる）。
6. 作業後は本ファイルの「現在の開発状況」「残課題」を更新する。

## 手元の PC に残しているもの（参考）

* Windows: ユーザーフォルダの `AppData\Local\recog-mock-tools\`（Windows 版 Session Manager plugin、ポータブル Python＋Playwright、E2E の入出力）。
  インストールやレジストリ・PATH の変更はしていません。不要になればフォルダごと削除できます。
* WSL2: `~/.local/opt/session-manager-plugin`（sudo なしで展開）と `~/.local/bin` のリンク。`ethtool -K eth0 tx off` は WSL の再起動で元に戻ります。

