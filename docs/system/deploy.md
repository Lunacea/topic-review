# 実験システムの公開（Fly.io）

更新日：2026-12-14

　評価実験3・4と予備調査の画面を，Fly.io の東京リージョン（nrt）で公開する手順を示す．判断の理由は[D100](../management/decisions.md)に記録した．データベースは SQLite のファイル1つで，マシンに付けたボリューム（`/data`）に置く．ボリュームは1台のマシンにだけ付き，複製されない．そのため，実験の回ごとに手元へコピーを取る．

## 1. 構成

| 要素 | 内容 | 置き場所 |
| --- | --- | --- |
| マシン | shared-cpu-1x，512MB，1台．使われていないあいだは止まり，要求が来ると起動する | fly.toml |
| ボリューム | `study_data`，1GB，`/data` にマウントする．データベースは `/data/study.sqlite3` | fly.toml |
| イメージ | Python 3.12 と実験システムだけを入れる．素材のファイルとデータベースは入れない | deploy/fly/Dockerfile |
| 起動前の検査 | `/data` がマウントされていない場合と，研究者の画面の合言葉が既定の値・空・16文字未満の場合は起動しない | core/config.py の `deployment_problems` |
| 試験と反映 | main への push と pull request で試験する．反映は Actions の画面から手動で行う | .github/workflows/study.yml |
| コピー | 整合したコピーを作り，手元に持ってきて，戻せるかを確かめる | study/scripts/fly_backup.sh |

　接続先の言語モデル，埋め込みの方式，データベースの場所は fly.toml の `[env]` に書く．研究者の画面の合言葉（`STUDY_RESEARCH_TOKEN`）と言語モデルのAPIキー（`STUDY_API_KEY`）は Fly の secrets に入れ，リポジトリには書かない．

## 2. 最初の準備

　次の手順は，Fly.io のアカウントを持つ研究者が手元の計算機で1回だけ行う．

　(1) flyctl を入れて，ログインする．

```bash
curl -L https://fly.io/install.sh | sh
fly auth login
```

　(2) アプリを作る．名前は公開の URL（`<名前>.fly.dev`）になる．fly.toml の `app` と `study/scripts/fly_backup.sh` の既定の名前を，作った名前に合わせる．

```bash
fly apps create review-study-exp
```

　(3) 東京にボリュームを作る．自動のスナップショットは米国に保存されるため，作らない設定にする．その代わりに，4節の手順で手元にコピーを取る．

```bash
fly volumes create study_data --app review-study-exp --region nrt --size 1 --scheduled-snapshots=false
```

　(4) 合言葉とAPIキーを secrets に入れる．合言葉は次のコマンドで作る．APIキーは研究室のサーバの管理者から受け取ったものを使う．

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(24))"
fly secrets set --app review-study-exp STUDY_RESEARCH_TOKEN='作った合言葉' STUDY_API_KEY='APIキー'
```

　(5) GitHub Actions から反映するためのトークンを作り，GitHub のリポジトリの Settings → Secrets and variables → Actions に `FLY_API_TOKEN` として登録する．

```bash
fly tokens create deploy --app review-study-exp
```

　(6) 最初の反映を行う．GitHub の Actions の画面で study を選び，Run workflow で deploy に印を付けて実行する．手元から反映する場合は，リポジトリの直下で `fly deploy --ha=false` を実行する．`--ha=false` を付けないと2台目のマシンが作られ，ボリュームのないマシンができる．

　(7) 動作を確かめる．

```bash
curl https://review-study-exp.fly.dev/healthz
fly ssh console --app review-study-exp -C "study llm check --connect"
```

　研究者の画面は `https://review-study-exp.fly.dev/research` である．言語モデルに接続できない場合は，研究室のサーバが接続元のIPアドレスを制限していないかを管理者に確認する．Fly.io の接続元のIPアドレスは固定されない．

## 3. 素材を入れる

　集めたレビューを含む素材のファイルは GitHub に置かない（[D99](../management/decisions.md)）．手元からサーバのボリュームへ直接送り，サーバの中で取り込む．

```bash
fly ssh console --app review-study-exp -C "mkdir -p /data/import"
fly ssh sftp shell --app review-study-exp
# sftp の中で：put study/data/collected/商品A.json /data/import/商品A.json
fly ssh console --app review-study-exp -C "study import /data/import/商品A.json"
```

　実験の期間には `study demo` を実行しない．デモの招待コードは公開のリポジトリに書いてあり，何度でも使えるため，誰でも商品ページを見られるようになる．招待コードは参加者ごとに発行する．

## 3.1 試験の期間

　実データを入れる前は，同じサーバで画面の流れを試す．試験の期間だけ，サイト全体に合言葉（`STUDY_SITE_PASSWORD`，HTTPの基本認証．ユーザー名は空）をかけ，研究室の人だけが開けるようにしてから，デモ一式を作る．

```bash
fly secrets set --app review-study-exp STUDY_SITE_PASSWORD='サイトの合言葉'
fly ssh console --app review-study-exp -C "study demo"
```

　本番を始める前に，試験のデータベースを保管用に移し，空のデータベースから始める．サイトの合言葉も外す．

```bash
study/scripts/fly_backup.sh
fly ssh console --app review-study-exp -C "sh -c 'mv /data/study.sqlite3 /data/test-$(date +%Y%m%d).sqlite3 && rm -f /data/study.sqlite3-wal /data/study.sqlite3-shm'"
fly secrets unset --app review-study-exp STUDY_SITE_PASSWORD
```

　`fly secrets unset` でマシンが再起動し，空のデータベースが作られる．保管用に移したファイルは，確認が済んだら削除する．

## 4. コピーを取る

　実験の回が終わるたびに，手元の計算機で次を実行する．サーバの中で整合したコピーを作り，手元の `~/review-study-backups` に持ってきて，壊れていないか，版，表ごとの行数，書き換えを禁じる仕組みが働くかを確かめる．

```bash
study/scripts/fly_backup.sh
```

　コピーには参加者の記録が入る．保存先は研究者だけが読める場所にし，GitHub やクラウドの共有フォルダには置かない．サーバの中のコピーは新しい3件だけを残す．

　コピーから戻す場合は，参加者がいない時間に，コピーを `/data/study.sqlite3.new` として送り，置き換えてからマシンを再起動する．

```bash
fly ssh console --app review-study-exp -C "sh -c 'mv /data/study.sqlite3.new /data/study.sqlite3 && rm -f /data/study.sqlite3-wal /data/study.sqlite3-shm'"
fly apps restart review-study-exp
```

## 5. 反映の時期

　1台構成のため，反映と再起動のあいだは画面が止まる．反映は実験のない時間帯に行い，前後でコピーを取る．試験は push のたびに自動で行われるが，反映は手動でだけ行われる．

## 6. 費用

　マシンを常に動かした場合は，ボリュームと合わせて月約5ドルである．使われていないあいだはマシンが止まるため，実際の費用はこれより少ない．Fly.io の無料の枠（月5ドル分）を超えると，自動で従量の課金になる．実験の前に模擬の参加で使用量を確かめる．

## 7. 実データを入れる前に確認すること

　参加者の記録を民間の事業者のサーバに置くことになるため，所属機関の手続きで認められるかを，募集の前に確認する（[倫理](../management/ethics.md)のQ09）．確認する事項は次のとおりである．

- 保存する場所：データベースとボリュームは東京にある．自動のスナップショットは作らない．アプリのログ（接続元のIPアドレスを含む）は Fly.io の米国の基盤に保存される．HTTPS の通信は Fly.io の入口で復号されてからマシンに届く．
- 保存する情報：画面での回答，自由記述，招待コードのハッシュ，時刻である．氏名，連絡先，謝金の情報はこのサーバに置かない．
- アクセスできる人：研究者の画面は合言葉で閉じる．Fly.io のアカウントを持つ研究者は，サーバの中のファイルを読める．
- 説明書：確認の結果に合わせて，説明書の保管の文（participants/consent.py）を直す．

　確認が済むまでは，模擬のデータだけを入れて動作を確かめる．
