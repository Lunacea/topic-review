# レビュー研究の実験システム

レビューへの反応を，購入検討者と使用経験者の立場に応じて収集・評価する研究用システムです．現行の仕様は[修士論文の第5章](../docs/manuscripts/thesis/chapter5.md)〜[第8章](../docs/manuscripts/thesis/chapter8.md)と[S10の表4](../docs/management/rebuild-plan.md)です．[構成と処理](../docs/system/architecture.md)，[データモデル](../docs/system/data-model.md)，[S10の点検記録](../docs/management/s10-review-2026-11-12.md)をあわせて参照してください．

研究2は`--design within`の参加者内比較で，提案の方式と自由記述を別々の商品で使います．研究1は記述箇所の内容を表す文と反対の文から経験に近いものを選ぶ設計です．両研究への回答は一回の参加として連結します．下の「現在の設計での本実験の流れ」が現行の操作です．その後の旧設計の節は作成済みの記録の読み込みと過去の再現用に残しています．未確定の値は[未決事項](../docs/management/open-questions.md)にあります．

## できること

| 相手 | 画面 | できること |
| --- | --- | --- |
| 研究者 | `/research` | 商品と質問項目の確認・公開，実験2の計画（比べる方式の切り替え，招待の発行），聞き取りのシート，集計，エクスポート |
| 旧設計の実験1の評価者 | `/rate` | 出所を伏せた質問項目の評定．三通りの生成方法から同数ずつ提示する |
| 旧設計の実験2の受け手 | `/interpret` | 前半の記録を読み，何を質問されていると解釈したかを記述する．購入検討者の状況説明と事前に設定した質問内容は表示しない |
| 旧設計の実験2の採点者 | `/code` | 受け手の解釈が事前に設定した質問内容のそれぞれに当たるかの判断と，事前に設定した質問内容に当たらない知りたい情報の数．元の記録と方式は伏せる |
| 参照判定の判定者 | `/judge` | 質問項目ごとに，商品の説明とレビューに答えが書かれているかの判断．自動判定の結果は伏せる |
| 使用経験者（1回の参加） | `/u` | 参加者の記録（投稿経験は一度だけ，使用期間と使用頻度は商品ごと）→ 研究1（`/o`，商品ごと）と研究2の質問への回答（`/a`，両商品）を，招待ごとに決めた順で続けて行う |
| 研究2の使用経験者 | `/a` | 質問に回答する（「答えて次へ」「回答できない」「回答しない」）．単独の招待の最初の条件入力は試作に残る旧案の操作 |
| 購入検討者 | `/p` | 説明 → 前半の課題 → 質問紙 → 後半の課題 → 質問紙 → 属性．回答収集後に本人評価 |
| 研究1の使用経験者 | `/o` | 使用経験の記録 → 記述箇所ごとに内容を表す文・反対の文・経験なしから選択 → 振り返り |
| 旧設計の研究1の購入検討者 | `/j` | 説明 → 状況を読み，トピックごとの記述が成り立つかと確信度を回答する（表示条件 D1〜D3 のいずれか） |

どの方式の商品ページにも，レビューの要約とトピックのボタン（ECサイトの「お客様のご意見」にあたるもの）を同様に表示します．トピックのボタンを押すと，その特徴に言及したレビューだけが表示されます．課題の間は他の参加者の回答を表示しません．研究2の回答収集が終わった後は，自分の質問への回答だけを本人評価のアンケートで示します．

参加者は説明の画面で，説明の内容を確認する設問三つ（`studies.study2.design.INTRO_CHECKS`）に正しく回答するまで課題に進めません．課題の画面（前半，後半，研究1の `/o`）では，最初に「この画面ですること」だけを表示し，「指示を読みました．商品ページを表示する」を押すまで商品ページとレビューを表示しません．課題時間は，このボタンを押して商品ページを表示した時刻（`task_shown`）から数えます．指示を読む時間は `brief_shown` から `brief_done` までで別に求められます．回答はすべて `trial_event`（`intro_check`）に記録します．立場別の反応で言及を単位にする計画では，各レビューに，そのレビューで言及のあるトピックのボタンを表示します．押すとそのレビューの中だけを強調します（`review_topic`）．

## 現在の設計での本実験の流れ

### 研究2：参加者内比較（`design = within`）

　一人の購入検討者が，提案の方式（`role`）と自由記述（`free_text`）を別々の商品で一つずつ使います（D76）．方式の順と商品の順の組み合わせ4通りを招待のまとまりで均衡化します．以前の第二の群（`g2`．生成へ指定した記述の原文を入力しない条件 `role_blind`，D57）は新しい招待では作りません．作成済みの記録は読み込めますが，採点表と集計には含めません．前半・後半とも課題（状況の文）を示し，相ごとに課題の直後にアンケート（「知りたいことを質問として表しやすかった」「質問を作るのは負担だった」「実際のECサイトでも，この方法で質問を作りたい」の5段階と項目ごとの任意の理由．D85(3)）を尋ねて属性で終わります．後半の自由な関心・書き出し・振り返りはありません．課題は「終了」のボタンで終えます．制限時間（`--time-limit`）は商品ページを表示してから数えて画面に残り時間を示し，達するとサーバがその相を終えて未完了として記録します（`task_confirmed` の `end` が `time_limit`．終了のボタンは `finished`．S10.5）．

　生成の入力は，商品情報・全レビュー・言及IDと原文・トピック一覧（共通入力）と本人が添えた「どの場合について」「どんな情報を」です．指定した記述のトピックもモデルに入力します．指定情報を加えない入力（`role_blind`．以前の第二の群の記録と補助分析で使う）では，指定した言及IDと原文の範囲だけを「指定なし」にします．保存済みの出力は再利用しません．生成できなければ規則の候補に切り替えず，候補なしの失敗として残します（本人は「どれでもない」で書けます．確認は必須で，確認しなかった候補は送られません．D65）．生成ごとの待ち時間は `trial_event`（`generation`）に残ります．

```shell
# 計画（言及を対象にし，条件の語彙を使う．値は未確定：候補数・試行回数はQ07）
study plan create --name 本実験 --design within --slot ... --slot ... \
  --target-unit mention --detail-fields cases_forms --inference model \
  --candidates 3 --attempts 1 --on-failure fail

# 招待のまとまり（1まとまり＝方式の順2通り×商品の順2通りの4件）．回答枠（各相の知りたい情報のすべて）もここで登録する（D84）
study plan invites --experiment <exp> --blocks 3 --seed 1

# 質問と知りたい情報の対応づけ（筆者1人．S10.6，D2）．方式名と履歴を伏せた判定表の need_key に，質問が尋ねている
# 商品属性で知りたい情報の鍵か none を書く．2週間以上あけて，1回目を伏せ順序を改めた2回目の判定表で判定し直す
study score table --experiment <exp> --name mapping-sheet-1 --out m1.csv
study score mapping --experiment <exp> --pass 1 m1-filled.csv
study score table --experiment <exp> --name mapping-sheet-2 --out m2.csv
study score mapping --experiment <exp> --pass 2 m2-filled.csv        # 一致率とκ係数を出す
study score table --experiment <exp> --name mapping-final --out mf.csv # 2回の判定が異なった質問
study score mapping --experiment <exp> --pass final mf-filled.csv
study score table --experiment <exp> --name mapping --out mapping.csv  # 質問ごとの判定と回すかどうか（方式つき）

# 使用経験者に示す前の個人の情報の確認（S10.9，倫理の文書の表1）．どの判定表でも，personal_info に
# no（確認してそのまま示す），redact（presentation_text に書いた置き換えた文を示す），withhold（示さない．割り当てない）を書く．
# 空の欄は変えない．提示する質問が未確認なら割り当てを止める．元の文と提示用の文の両方を残し，採点には元の文を使う．示さない質問の知りたい情報は欠測（withheld）になる

# 知りたい情報ごとに最初に確定した質問を一つだけ使用経験者に割り付ける（対応づけを終えるまで割り付けない．使用条件は尋ねない）
study answer invites --experiment <exp> --slot 0 --count 10

# 回答の採点（筆者1人．S10.7，E1）．先に知りたい情報ごとの必須情報と採点の例を登録して固定する（固定した日時と
# 内容のハッシュ値を記録する）．固定する前は採点表を出さず，採点を取り込まない
study score table --experiment <exp> --name rubric --out rubric.csv      # required と examples を書く
study score rubric --experiment <exp> rubric-filled.csv
study score freeze --experiment <exp>
study score table --experiment <exp> --name answer-sheet-1 --out a1.csv  # 方式名と履歴を伏せ，level に match／partial／none
study score answers --experiment <exp> --pass 1 a1-filled.csv
study score table --experiment <exp> --name answer-sheet-2 --out a2.csv  # 2週間以上あけ，1回目を伏せて順序を改めた表
study score answers --experiment <exp> --pass 2 a2-filled.csv            # 一致率とκ係数を出す
study score table --experiment <exp> --name answer-final --out af.csv    # 2回の採点が異なった回答を決め直す
study score answers --experiment <exp> --pass final af-filled.csv

# 質問の適切さ（補助指標．E2）．対応づけとは別の判定表で，対応づけた質問が必要な情報と条件を表しているかを1回判定する
study score table --experiment <exp> --name adequacy-sheet --out q.csv   # adequate に yes／no
study score adequacy --experiment <exp> q-filled.csv
study score table --experiment <exp> --name adequacy --out adequacy.csv  # 回答枠ごとの最初の質問と後から確定した質問の判定

# 補助分析（D76，D93．修士論文8.5）．提案の方式で最初の生成の起点が記述箇所だった課題の最初の記述箇所を，記述箇所の情報を
# 入力する・入力しない入力で，設定した生成の接続を使って3回ずつ再度生成する（記録済みの分は飛ばす．接続に失敗したら止まる）
study score regenerate --experiment <exp>
study score table --experiment <exp> --name regeneration-sheet --out g.csv  # 条件を伏せて無作為に並べた表．asks に yes／no
study score regeneration --experiment <exp> g-filled.csv                   # 1回だけ判定する
study score auxiliary --experiment <exp>                                   # 条件ごとの割合と，記述箇所ごとの差の平均と区間
study score table --experiment <exp> --name regeneration-runs --out runs.csv   # 生成ごとの条件・入力のハッシュ・モデル・判定

# 分析（三つの条件による判断と補助指標．表は analysis-time，analysis-info，analysis-burden，analysis-decision など）．
# 二つの差の区間は購入検討者と使用経験者の二元のクラスタに頑健な分散（Cameron, Gelbach and Miller．
# 次元ごとに G/(G−1)・(N−1)/(N−K) の補正，自由度 min(購入検討者, 使用経験者) − 1 の t 分布）
study score analysis --experiment <exp>

# 購入検討者への回答の提示（F1）．使用経験者の受付を締め切った後に開く．購入検討者は /f で実験のときの招待コードを入力し，
# 回答が得られた知りたい情報ごとに「得られた」「一部だけ得られた」「得られなかった」を選ぶ
# 先に回答文の personal_info に no／redact／withhold を記入する．redact では意味を保った presentation_text を書く
study survey review-table --experiment <exp> --out answer-review.csv
study survey review-import --experiment <exp> answer-review-filled.csv
study survey open --experiment <exp>
study survey summary --experiment <exp>                                  # 示した件数と回収した件数（方式ごと・購入検討者ごと）
study score table --experiment <exp> --name feedback --out feedback.csv
study survey close --experiment <exp>

# 主要な表：frames（回答枠．status と success．presentation は使用経験者に示した時点の示し方），phases（相ごとの時間）
study score table --experiment <exp> --name frames --out frames.csv
study score summary --experiment <exp>

# 撤回（S10.9）．記録は消さず，撤回した参加者を一度だけ記録する（取り消さない）．以後，分析，判定表と採点表，
# 使用経験者への割り当て（撤回した使用経験者には割り当てず，結果を除いた質問はほかの人に割り当て直せる），
# アンケート，分析用の書き出しから除く．研究者の画面の /research/withdrawals からも記録できる
study withdraw --code <参加者の招待コード> --reason participant_request   # 理由：participant_request，consent_issue，ineligible，other
study withdraw --kind participation --id <ptc_...> --reason other        # buyer（trial_session），participation，owner_session，answer_session
study withdrawals

# 書き出し．全件（研究者だけが参照する．撤回した参加者にも行を残し，withdrawn.csv で印を付ける）と，
# 分析用（撤回した参加者の行，招待のメモ・招待コードのハッシュ値・募集の経路，メモと自由記述，生成の入力と出力を除く．
# 質問の文は確認で置き換えた文に代える．data-dictionary.json に除いた列と表を書く）
study export --out export.zip
study export --analysis --out analysis.zip

# 規模の試算（G2．仮定はすべて予備実験の前の仮の値．--n は購入検討者の数．既定は12，16，20，24名）
study power --n 12 16 20 24 --p-role 0.55 --p-free 0.55 --time-ratio 0.75 --answer-diff 0
```

　研究者の画面（`/research/experiments/<exp>`）からも，招待の作成と，同じ表のCSV（`mapping-sheet-1.csv`，`mapping-sheet-2.csv`，`mapping-final.csv`，`mapping.csv`，`rubric.csv`，`answer-sheet-1.csv`，`answer-sheet-2.csv`，`answer-final.csv`，`answer-scores.csv`，`adequacy-sheet.csv`，`adequacy.csv`，`feedback.csv`，`frames.csv`，`phases.csv`）の書き出しと，判定表・採点表・必須情報の取り込み，必須情報の固定，アンケートの開閉ができます．補助分析の判定表（`regeneration-sheet.csv`）の書き出しと取り込み，結果は分析の画面（`/research/experiments/<exp>/analysis`）の「補助分析」で扱います．以前の計画の回答は2名の採点（`answer-sheet.csv`，`study score import --unit answer`）で読みます．課題の知りたい情報は商品属性（`topic`）を持ち，参加者内比較の計画を作るときに，一つの商品の知りたい情報の商品属性が重ならないことを確かめます．以前の計画（設定 `frame_link` を持たない計画）は，2名の採点（`question-sheet`）で一致とされた質問を結びつける以前の規則で読みます．検定は書き出した表で行います．

### 研究1：A1（直接依頼した回答と言及の集計）

```shell
# 言及ごとの回答の選択肢と採否（列：mention，decision＝adopted／excluded，content＝記述の内容を表す文，
# opposite＝反対の内容を表す文，failed＝満たさなかった基準の番号 1〜4，note）．計画の作成前に，すべての言及を登録する
study owner choices --material <material_id> mention-choices.csv

# 使用条件を尋ねない計画（--conditions を省く）．採用した言及と二つの文を固定する．使用確認の質問は任意
study owner create --name 研究1本実験 --material <material_id> --usage-questions usage-questions.json
# 募集の経路と筆者との関係（yes／no）を記録する．投稿経験と使用期間・使用頻度は参加者が最初の画面で答える
study owner invites --experiment <owner_exp> --count 1 --route 大学の掲示 --relation no
# 研究2の質問への回答とまとめた招待（入口は /u）．研究1と研究2の順は，研究2の計画ごとに半数ずつになるよう決めて記録する．
# --with はもう一方の商品の研究1の計画．研究2の質問は両商品の合計で計画の上限（study plan create --answer-max．既定8）まで割り付ける
study owner invites --experiment <owner_exp> --with <owner_exp_2> --answer-experiment <exp> --count 8 --route 大学の掲示 --relation no

# 投稿済みのレビューの集計（筆者1人．S10.7，A3）．判定表は，採用した言及ごとに，その言及を含まないレビューのうち
# 同じ商品属性の言及があるレビューを並べる（原文は伏せない）．label に same／different／undecidable／unrelated を書く
study owner posted-table --material <material_id> --name posted-sheet-1 --out p1.csv
study owner posted --material <material_id> --pass 1 p1-filled.csv
study owner posted-table --material <material_id> --name posted-sheet-2 --out p2.csv   # 2週間以上あけ，1回目を伏せて順序を改めた表
study owner posted --material <material_id> --pass 2 p2-filled.csv                     # 一致率とκ係数を出す
study owner posted-table --material <material_id> --name posted-final --out pf.csv     # 2回の判定が異なった組を決め直す
study owner posted --material <material_id> --pass final pf-filled.csv
# 以前の記録（2名の判定と協議．--coder A／B／consensus）は，筆者1人の判定がない商品でだけ以前の規則で読む

# 記述ごとの直接の回答と判定の件数，全記述を分母にした情報が得られた記述の数（--min-posted は未確定．Q16）．
# 一人を除いた照合（予測の誤差）は出さない（D77，D79）．全体の割合の区間は使用経験者と記述箇所の二元のクラスタに
# 頑健な分散（研究2と同じ式），記述箇所ごとの区間は Wilson
study owner a1 --experiment <owner_exp> --min-posted 1 --mentions-out a1-mentions.csv
```

## 比べる方式（研究2・参加者間の旧設計）

| 方式 | 参加者の操作 | 位置づけ |
| --- | --- | --- |
| `role` | レビューの記述（言及か文）に「判断材料になった」と「もっと詳しく知りたい」を付与する．どちらも一度押せば記録され，その先（どの場合について，どんな情報を，質問内容の確認）は任意．書かれていないことは，レビューの上の欄でトピック（原文を確認して記述がないと判断したトピックと「ほかのトピック」）を選択して表す | 提案（立場別の反応） |
| `free_text` | レビューの上の欄に，商品への質問を1件ずつ記入する | 比較対象（商品Q＆Aを想定した自由記述．仮説3・4） |
| `reactions` | レビューの文に，先行研究の6種類の反応（わかりやすい，共感できる，難解／不自然，詳細希望，不適切，興味深い）を付与する．一つの文に複数付与できる | 比較対象（先行研究の6種類を質問に使用する比較方式．仮説2） |
| `items` | レビューの下の質問項目から選択するだけ | 以前の提案．計画に `--methods` で追加したときだけ使用する |
| `comments` | `free_text` に，レビューの文へのコメントを追加したもの | 予備調査だけで試行する方式．計画に `--methods` で追加したときだけ使用する |

主比較の二つ（`role` と `free_text`）は除外できません．先行研究の方式は，1つの設定で追加したり除外したりできます（除外すると仮説2は検証しません）．除外すると，新しい招待の割り付けと集計の既定の対象から外れます．すでに収集した記録は削除されず，集計に含めることもできます．

```shell
study plan arm --experiment <exp> --method reactions off   # 除外する
study plan arm --experiment <exp> --method reactions on    # 復元する
study plan create ... --disable reactions                  # 最初から除外する
```

研究者の画面（`/research/experiments/<exp>`）からも切り替えられます．

受け手に提示するのは，知りたい情報を表しうる記録だけです．立場別の反応では「もっと詳しく知りたい」と質問項目，汎用の反応では詳細希望と難解／不自然，自由記述では質問，文へのコメントの方式ではコメントと質問です．「判断材料になった」は，答えが書かれている事前に設定した質問内容（対照）の関連する記述への肯定の反応として別に集計します（`control_affirmed`）．

採点者は，事前に設定した質問内容ごとに内容の一致（一致，一部一致，当たらない）を判断し，条件の値を含む事前に設定した質問内容では条件の値まで一致したかも判断します．条件の値まで一致したものは，内容の一致でも一致とします．

## 準備

```shell
uv sync --package review-study --group dev
```

質問の候補と要約の生成，既存の記述の判定にはOllama互換またはOpenAI互換のサーバを使用します．研究室のサーバの接続先とモデル名は明示して設定します（H1，D70，修士論文5.2）．`STUDY_BASE_URL` にそのURL（`/api/chat` の手前まで），`STUDY_CHAT_MODEL` にモデル名を設定します．埋め込みは `STUDY_EMBED_BASE_URL` と `STUDY_EMBED_MODEL` で，研究室のサーバに埋め込みのモデルがなければ `STUDY_EMBED_PROVIDER=hash` で文字の特徴で代替します．

接続先は許可した先に限ります．許可していない先には，生成，補助分析の生成し直し，埋め込みのどれも送らず，理由を示して止めます（参加者の画面の生成は失敗として記録し，操作は止めません）．既定で許可するのは，同じ計算機（127.0.0.0/8，::1，localhost）と研究室の中のアドレス（10.0.0.0/8，172.16.0.0/12，192.168.0.0/16，fc00::/7）と `*.local` の名前です．研究室のサーバを名前で指定する場合は，`STUDY_LLM_ALLOWED` に「,」で区切って書きます（名前，`*.` で始まる名前，名前:ポート，IPアドレスの範囲，URL．書くと既定の範囲は含めないので，必要なら `private` も書きます）．名前の解決は行いません．各呼び出しの記録（`llm_run`）には，接続先（方式://名前:ポート．利用者名とパスワードは含めない）とモデル名を残します．サーバ側での外部への転送とログの保存の有無はアプリからは分からないので，研究室のサーバの設定で確認して記録します．

研究室のサーバは，2026-12にOllamaからvLLM（OpenAI互換のAPI，`/v1/chat/completions`）に替わり，APIキーが必要になりました（2026-12-13に接続と生成を確認．モデルの重みは `/models/Qwen3.8-27B-W4A16-AutoRound`，文脈長は32768）．`STUDY_PROVIDER=openai` で接続し，APIキーは `STUDY_API_KEY` で渡します．APIキーはリポジトリに置かず，各自の計算機の `~/.config/review-study/llm.env`（権限600）などに書いて読み込みます．APIキーは画面，`llm check` の表示，呼び出しの記録（`llm_run`）には出しません．サーバには埋め込みのモデルがないので，埋め込みは `hash` で代替します（研究1・研究2の手順は埋め込みを使いません）．

```shell
export STUDY_DB=study.db
export STUDY_PROVIDER=openai
export STUDY_BASE_URL=https://stqlabo.soft.iwate-pu.ac.jp/qwen/v1
export STUDY_CHAT_MODEL=qwen3.8-custom:latest
export STUDY_LLM_ALLOWED=stqlabo.soft.iwate-pu.ac.jp
export STUDY_EMBED_PROVIDER=hash
export STUDY_API_KEY=...                                   # 研究室で配布されたAPIキー（または set -a; . ~/.config/review-study/llm.env; set +a）
uv run --package review-study study llm check             # 接続先とモデル名，許可した先かを表示する（接続しない）
uv run --package review-study study llm check --connect   # 許可した先に実際に接続して確かめる
```

## 一連の流れ

```shell
# 1. 商品を2件インポートする（形式と出典は data/README.md を参照）
study import study/data/earbuds.json
study import study/data/robot-cleaner.json

# 2. 質問項目を生成する．実験1では三通りを生成する．指示文は三つとも同じで，入力する内容だけが異なる
study generate <material_id> --source product_info
study generate <material_id> --source reviews
study generate <material_id> --source both

# 3. 画面で確認して公開する（/research/items/<item_set_id>）
study serve

# 4. 実験1：評価者が /rate で評定し，集計する
study analyze exp1 --item-sets <A> <B> <C> --corpus base:<material_id>

# 5. レビューの要約とトピックを生成し，根拠の文と照合して確認する．修正したものは JSON でインポートする
study digest generate <material_id>
study digest show <material_id>
study digest import <material_id> fixed.json --note "直した点"

# 6. 状況の文と指定要求をインポートする（商品ごとに1件．形式は下を参照）
study scenario scenario-earbuds.json
study scenario scenario-robot.json

# 7. 実験2の計画を作成する．商品ページ（要約と，公開済みの質問項目を含む）はこの時点で固定される
#    要約IDを省略すると，その商品の最新の要約（研究者が修正したものを優先）を使用する
study plan create --name 予備調査 \
  --slot <material_1>:<item_set_1>:<scenario_1> \
  --slot <material_2>:<item_set_2>:<scenario_2> \
  --time-limit 8

# 8. 層ごとに招待を作成する．1まとまりは「使う方式の数 × 商品の順2通り」件
study plan invites --experiment <exp> --stratum 週1回以上 --blocks 2

# 9. 参加者が /p で進める．終了したら研究者が /research/sessions/<id> を参照しながら聞き取りを行う

# 10. 受け手が /interpret で解釈を記述し，採点者2名（受け手とは別の人）が /code で採点し，集計する
study compare --experiment <exp>
study export --out export.zip
```

集計の画面から，参加者ごとの値（トピックのボタンを押した回数と属性を含む）をCSVでエクスポートできます．事前に設定した質問内容ごとの値（`needs.csv`）と，受け手と採点者の組を平均する前の値（`need-pairs.csv`．受け手を固定効果とする分析に使用する）もエクスポートできます．

課題時間は，課題の画面を最初に表示した時刻から確定した時刻までです．画面を離れた時間（ブラウザのタブが表示されていない時間）を記録し，除外した値（`time_1_active_sec`）も出力します．記録の操作時間は，文のメニューを開いた・入力欄にフォーカスした・トピックを開いた時刻か直前の記録のうち遅いほうから，記録までの時間を合計したものです（1件300秒まで）．文への記録（`op_sentence_1_sec`）と，書かれていない事柄の記録（`op_unwritten_1_sec`）に区別して出力します．

操作時間はイベント間隔からの概算です．300秒の上限で離席時間を正確に除去できるわけではありません．JavaScriptが無効な場合や操作イベントを受信できなかった場合は，ページ表示または直前の記録から計算するため，読解も含みます．画面を離れた時間も，ブラウザから受信したイベントで観測できる範囲に限られます．主要指標の課題時間と区別して扱ってください．

## 画面の設定（予備調査で決定するもの）

計画ごとに次の表示方法を決定します．計画を作成したあとは変更できません．本調査では一つに固定します．

| 設定 | 選択できる値（先頭が既定） | 指定方法 |
| --- | --- | --- |
| トピックの表示方法 | 見出しを押すと開く（`accordion`），最初からすべて開く（`expanded`） | `--topic-layout expanded` |
| 要約とトピックのボタン | 表示する，表示しない | `--no-digest` |
| 質問項目の下の既存の記述 | 表示しない，表示する | `--show-existing`（すべての質問項目に自動判定が必要） |

既存の記述は，読み方を変化させる介入なので本調査では表示しません．予備調査で効果を一度だけ確認するための設定です．トピックを開いた・閉じた，既存の記述を開いた，トピックのボタンを押した，という操作は記録とは別に保存されます．

## 既存の記述の判定精度

```shell
study assess --item-set <item_set_id> --full-sweep   # 自動判定
# 判定者2名以上が /judge で参照判定を行う（自動判定の結果は伏せる）
study analyze judge --item-set <item_set_id>         # 正解率，判断ごとの適合率・再現率，κ，根拠の一致
```

精度は，研究者が修正した後の表示ではなく，自動判定の元の出力で算出します．研究2の仮説の検定はCSVを統計ツールにインポートして行います．現在の計画では，参加者と事前に設定した質問内容を変量効果，商品と受け手を固定効果として扱います．`need-pairs.csv` の採点者ごとの行は独立した参加者ではありません．採点者間の不一致を解消してから，受け手ごとの分析用データを作成してください．

## 購入検討者の状況説明と事前に設定した質問内容の形式

```json
{
  "productId": "fan-001",
  "label": "寝室で使う",
  "text": "一人暮らしで，6畳の寝室に置くサーキュレーターを探している人です．弱運転にしたときの音の大きさを知りたいと考えています．寝室で就寝中に弱運転でつけておいたときに，音で眠りを妨げられないかも気にしています．…寝ついたあとは，自動で止まってほしいと思っています．",
  "author_note": "質問項目を見ていない人が作成",
  "needs": [
    {"key": "n1", "kind": "answered", "text": "弱運転の音の大きさ",
     "cue": "弱運転にしたときの音の大きさを知りたい",
     "key_points": "「弱運転」と「音」", "related_text": "弱運転はとても静か",
     "answered": true, "in_items": true},
    {"key": "n2", "kind": "insufficient", "text": "寝室で就寝中に弱運転の音が気にならないか",
     "cue": "寝室で就寝中に弱運転でつけておいたときに，音で眠りを妨げられないかも気にしています",
     "key_points": "弱運転の音の記述について，使用した場面が欠けていること",
     "related_text": "弱運転はとても静か", "lack_type": "scene", "condition_value": "寝室，または就寝中",
     "answered": false, "in_items": false},
    {"key": "n3", "kind": "unwritten", "text": "タイマーで切れるか",
     "cue": "寝ついたあとは，自動で止まってほしい",
     "key_points": "「タイマー」または「自動で止まる」",
     "answered": false, "in_items": false}
  ]
}
```

`text` は参加者に提示する購入検討者の状況説明です．1行目にどんな人か，2行目以降に知りたいこと・気にしていることを1行に一つずつ書きます（改行で区切ります．画面では箇条で示します）．1行に二つの知りたいことを書いた場合と，1行目に知りたいことを書いた場合は取り込みません．書き方は[課題文の書き方](../docs/supplements/study2-procedure.md#tasks-section-scenario-text)にあります．事前に設定した質問内容の対象の属性と条件を明示し，質問の形式にだけはしません．`cue` は，その事前に設定した質問内容を示した語句で，`text` にそのまま含まれている必要があります．`text`（事前に設定した質問内容）と `key_points` は採点者だけが閲覧します．

`kind` は商品ページの情報の有無による分類です．`answered`（答えが書かれている．対照），`insufficient`（書かれているが足りない），`unwritten`（書かれていない）のいずれかで，`answered` の値と矛盾してはいけません．`kind` を省略すると，以前の形式として `answered` から `answered` か `unwritten` を導出します．`insufficient` の事前に設定した質問内容には，関連する記述 `related_text`（商品ページの文の一部）と，欠けている情報の種類 `lack_type`（`scene`，`period`，`numbers`，`reason`）が必要です．`condition_value` を指定すると，使用条件を含む一致でも採点します．`answered` の事前に設定した質問内容に `related_text` を指定すると，その記述への肯定の反応を集計します．

`answered` は，商品ページ（説明，要約，レビュー）で十分に答えが出ると人が確認したかです．答えが出る事前に設定した質問内容は再現率の分母から除外し，対照として別に集計します．書かれていない事前に設定した質問内容のうち `in_items`（質問項目の一覧にあるか）が `false` のものを一つ以上含めてください．研究者の画面には，書かれていない事前に設定した質問内容のうち一覧で表せる割合（候補の網羅率）が表示されます．

## 予備調査（修士論文8.3．知りたいことの書き出し）

　評価実験4のシナリオの候補を集める予備調査の画面です．研究者の画面の「予備調査」で，本実験と同じ2商品を選んで調査を作り，招待コードを作ります．最初に見る商品は，招待2件ごとに1件ずつ入れ替わります．

1. 調査参加者は `/s` で招待コードを入力し，商品ページを1つずつ自由に見て，購入を判断するために知りたいことを1件ずつ書きます．書いた後に「見ていた部分を選ぶ」で，そのとき見ていたレビュー要素を選べます（任意）．レビュー要素の印は選ぶ画面でだけ示し，書く前の商品ページには付けません．
2. 研究者は，調査の詳細の画面から知りたいことごとに「聞き取りと確認」を開き，聞き取りの内容，表14の4つの点，採否と理由を記録します．記録するたびに行を追加し，以前の内容も残します．
3. 4つの条件をすべて満たすものは，商品ごとに「候補（足りない）」と「候補（記述がない）」に数えます．すべての知りたいことと確認の内容は CSV で書き出せます．

　機能(2)は使わず，言語モデルには何も送りません．レビュー要素は，先に `study mentions` で取り込みます．

## 研究2の予備調査（旧設計）（言及，質問，使用経験者の回答）

　質問の設計（[研究2の手法](../docs/supplements/study2-procedure.md#method)）を予備調査で確認するための機能です．計画の設定で切り替えます．

| 設定 | 選択できる値（先頭が既定） | 指定方法 |
| --- | --- | --- |
| 立場別の反応の対象 | 文（`sentence`），言及（`mention`） | `--target-unit mention`（先に `study mentions` で言及をインポートする） |
| 「もっと詳しく知りたい」に付加するもの | 欠けている情報の種類（`lack_types`），どの場合について・どんな情報を（`cases_forms`） | `--detail-fields cases_forms`（先に `study vocab` で条件の語彙をインポートする） |
| 質問内容の確認 | 常に確認してもらう（D65．確認を省く設定はS10.2でなくした） | なし |
| 質問の候補を生成する方式 | 規則による（`template`），言語モデルによる（`model`） | `--inference model` |

```shell
# 言及（反応の対象の範囲）と条件の語彙をインポートする
study mentions mentions-earbuds.json
study vocab vocab-earbuds.json

# 言及を対象にし，「どの場合について」と「どんな情報を」を使用し，質問候補を確認してもらう計画（現在の試作では確認しないまま確定もできる）
study plan create --name 予備調査B --slot ... --slot ... \
  --target-unit mention --detail-fields cases_forms

# 使用経験者の招待（商品ごと．計画の1件目が 0）．使用経験者は /a で回答する
study answer invites --experiment <exp> --slot 0 --count 3
```

　言及の形式は次のとおりです．範囲は位置ではなく引用で記述し，レビューの本文の中で一箇所にだけ該当する長さにします．同じトピックで対象の範囲が重なる言及はインポートできません．要約とトピックのボタンを表示する計画では，言及の `topic` を要約のトピックの名前に一致させます．言及を対象にする計画では，どのレビューにも一つ以上の言及が必要です（ないレビューは反応できないため，計画の作成で止めます．`study mentions` の出力の `reviews_without_mentions` で確認できます）．トピックのボタンが言及のトピックを兼ね，押すとどの方式でもそのトピックの言及を含むレビューに絞り込まれます．強調は，立場別の反応で言及を単位にする計画では言及の範囲，ほかの方式では言及に重なる文です．

```json
{
  "productId": "fan-001",
  "mentions": [
    {"key": "m1", "topic": "運転音", "review": "r1",
     "target": ["寝室で使っても気になりません"], "context": ["弱運転はとても静かです"]}
  ],
  "absent_topics": [{"topic": "手入れ", "note": "全レビューの原文を確認した"}]
}
```

　`absent_topics`（任意）は，研究者が商品のすべてのレビューの原文を確認して，記述がないと判断したトピックです．購入検討者の画面で「レビューに記述なし」と表示するのは，この一覧にあるトピックだけです．トピックの名前は質問項目のトピックに一致させます．言及のあるトピックはインポートできません．

　条件の語彙の形式は `{"productId": "...", "vocab": {"scene": [...], "usage": [...], "period": [...], "person": [...]}}` です．`scene`，`usage`，`period` は使用経験者の使用条件にも使用するので，空にできません．

　購入検討者が「もっと詳しく知りたい」を付与すると，質問の候補が三つまで表示されます．購入検討者は候補を選択するか，候補を修正するか，「どれでもない」を選択して自分で書き，確定します．確定していない候補は使用経験者に送らず，「質問なし」として残します（D65．S10.2）．以下の汎用の反応は以前の設計の方式です．汎用の反応の「詳細希望」と「難解／不自然」には同じ方式で質問を一つ生成し（確認なし），自由記述はそのまま質問にします．推定に入力する言及のトピックと文脈は，方式によらず共通です（汎用の反応の文には，重なる言及のトピックが一つに決まるときにそのトピックを入力します）．言語モデルによる方式で規則の候補に切り替えた場合は，`inference` が `fallback:rejected` などになります．

　レビューに知りたいことの記述がなく，購入検討者がトピック（商品属性）を選んで「知りたいことがある」を押した場合も，選んだトピックを起点として同じ方式で候補を生成します（「どの場合について」「どんな情報を」も任意で添えられます）．生成の起点は `generation` の出来事の `start`（`passage`＝記述，`attribute`＝トピック）に残ります（S10.5）．

　使用経験者は，最初に使用条件に回答し，その商品を前半に見た購入検討者の質問に一件ずつ回答します．方式名は表示しません．質問の割り付けは，最初に質問を受け取る時点で一度だけ決定します（`answer_assignment`）．一つの質問に回答する人数は一人にそろえ，方式ごとに順に配置し，一人あたりの上限は計画の設定（`answer_max`．既定8，両商品の合計）とします．同じトピックの質問を別の方式から同じ人に割り付けません．終了したセッションの未回答の質問は，ほかの人に割り付け直します．本実験では，知りたい人の数と，条件一致のメッセージは表示しません．質問と回答は，集計の画面のURLの末尾を `requests.csv`，`answers.csv` にするとエクスポートできます．採点（質問が事前に設定した質問内容に一致するか，回答が事前に設定した質問内容を満たすか）は，予備調査ではエクスポートした表で行います．

　本実験の規模は，割り付けと反復の構造を再現したシミュレーションで試算します（データベースは使用しません．G2，D84，D86，D87）．購入検討者 n 名が方式と商品の順序の4通りに割り当てられ，課題ごとに知りたい情報を2件（一人4件）持ち，使用経験者（既定は一人約6問になる人数．12名なら8名）が両商品の質問に回答します．同じ知りたい情報の二つの方式の質問は同じ使用経験者に回しません．実施時と同じく，到着順に一人の上限（既定8問）まで割り付けるため，平均6問でも各人の件数は均等になりません．作成時間の検定（購入検討者ごとの対数時間の差を商品と順序で回帰し，切片を両側5%で検定．未完了の課題を除く分析と制限時間で打ち切る分析）と，二つの差の区間（購入検討者と使用経験者の二元のクラスタに頑健な分散と t 分布．分散が負になった実験の割合も示す）は本分析の `studies/study2/analysis.py` と共通の関数で求め，許容幅（−10ポイント，30秒）と比べて，三つの条件がそれぞれ・すべてそろう確率と区間の半幅の期待値を示します．仮定（作成時間，必要な情報が得られる確率と変量効果，回答時間の分布）はすべて予備実験の前の仮の値で，`study power --help` に既定値を示します．以前の参加者間の設計の試算（`legacy.power.Scenario`，`legacy.power.simulate`）は `study/scripts/` の再現のために関数だけを残しています．

```shell
study power                                    # 既定の仮定で12，16，20，24名（500回）
study power --n 12 --reps 1000 --p-role 0.50 --answer-diff 20
```

## 研究1の試作（条件別の旧評価案）

　以下は条件入力・条件別の照合を行う現行試作の操作方法です．現在の提案では条件の説明を任意としており，主要な比較・照合先・人数は再設計の対象です．以下のコマンドや閾値を変更後の本実験設定として使用せず，[現在の評価方針と旧案の位置づけ](../docs/archive/rebuild-2026-10/research-evaluation-status.md)を参照してください．

```shell
# 1. 第一段階の計画を作成する．提示するレビューを固定する．使用条件の選択肢は JSON で指定する
#    {"period": ["1か月未満", ...], "scene": ["寝室", ...], "usage": ["弱運転が中心", ...]}
study owner create --name 研究1予備 --material <material_id> --target-unit mention --conditions conditions.json --match-on scene \
  --usage-questions usage-questions.json

# 2. 使用経験者の招待コードを作成する．使用経験者は /o で回答する
study owner invites --experiment <owner_exp> --count 20

# 3. 旧仮説1の集計（二人の使用条件が異なる場合と同じ場合の不一致率の差と，「条件によって異なる」の付与率の関連）
study owner h1 --experiment <owner_exp> --bootstrap 1000

# 4. 第一段階の収集が完了したら，第二段階の表示と採点基準を固定する
#    状況：[{"key": "s1", "text": "6畳の寝室で寝るときに使うつもりの人です．", "condition": "寝室"}]
#    helpful：対象レビューすべての external_id ごとの「役に立った」の件数（省略すると D1 を使用しない）
study judge create --name 研究1予備第二段階 --owner-experiment <owner_exp> \
  --situations situations.json --helpful helpful.json --min-n 5 --share 0.7

# 5. 表示条件と状況をそろえた招待のまとまりを作成する．購入検討者は /j で回答する
study judge invites --experiment <judge_exp> --blocks 2
study judge summary --experiment <judge_exp>
```

使用経験者は，使用条件を入力した時点で，照合に使用する条件の値（`--match-on`．既定は主な使用場面）ごとに表示群と基準群へ2人ずつのまとまりで割り付けます．第一段階では，ほかの使用経験者の反応は表示しません．基準の判断は，状況と同じ使用条件の値の基準群の回答から，「経験していない・覚えていない」を除外した回答が `--min-n` 件以上で，一方が `--share` 以上のときだけ決定します．研究者の画面は `/research/owner/<owner_exp>` と `/research/judge/<judge_exp>` で，反応と判断をCSVでエクスポートできます．

`usage-questions.json` は `[{"key":"power","text":"ふだん電源を入れるときの操作を説明してください．"}]` の形式です．商品の型番に応じた質問を研究者が準備します．指定した場合は，使用条件とともに各質問への回答を必須で保存します．回答の真偽を自動判定する機能ではなく，研究者が事前に決定した手順で確認するための記録です．デモや確認質問を使用しない予備操作では `--usage-questions` を省略できます．

反応と使用条件は同時に保存します．最初の使用条件を後で変更しても，保存済みの記述に対応する条件は変わりません．修正する場合はその記述を開いて再度保存してください．研究者の画面には，反応0件・未完了者も含むセッションごとの課題時間と使用確認の回答を表示し，`sessions.csv` に出力します．課題時間はレビューの初回表示から確定までで，読解も含みます．未確定の場合は空欄です．

第二段階の表示群の集計と基準群の回答は，計画作成時点で固定します．以後に第一段階の回答が増加しても，同じ計画の得点は変わりません．追加回答を使用する場合は別名で新しい計画を作成してください．D1の票数を欠測のまま0票に置換することはできません．票数を準備できない場合は `--helpful` を省略し，D2・D3だけにします．

## 質問の候補と記述箇所の精度確認

1. 上記の研究室のサーバの設定に従い，素材を取り込んだデータベースを `STUDY_DB` に指定します．`study materials` の一覧から商品IDを確認します．各商品について次のコマンドを実行します．候補の数が実験の設定と異なる場合は，`--candidates 3` の値を合わせます．

   ```shell
   MATERIAL_ID='ここに商品IDを入力'
   study accuracy prepare --material "$MATERIAL_ID" --kind questions --candidates 3
   study accuracy prepare --material "$MATERIAL_ID" --kind mentions
   ```

   `questions` は，手作業で定めたすべての記述箇所と，レビューに記述のないものも含むすべての商品属性を起点に，参加者の画面と同じ指示文で候補を生成します．任意の書き添えは空にします．`mentions` は，レビュー本文から記述箇所の範囲と商品属性を提案します．商品属性の一覧は，要約の特徴，取り込み済みの記述箇所の商品属性，記述がないと確認した商品属性から作ります．`study mentions` で取り込んだ記述箇所と，精度確認の提案は別々に保存します．モデル名を指定する場合は `--model`，動作確認だけなら `--offline` を付けます．
2. `study serve` を起動し，[研究者の精度確認](http://127.0.0.1:8000/research/accuracy)で課題を開きます．判定者名を入力して「1回目を始める」を押します．質問の候補は4つの観点を，記述箇所の分類は範囲と商品属性を判定します．記述箇所の分類ではレビューごとに見落とした記述箇所の数も入力します．選択や入力は自動で保存されます．「次へ」で進み，途中で閉じた場合は「続きから判定」を押します．すべての項目を判定したら「1回目を終える」を押します．
3. 1回目を終えて14日以上たってから，同じ判定者名で「2回目を始める」を押します．1回目の判定は画面に表示されず，並びも回ごとに無作為に変わります．14日未満で開始する場合は，画面で確認したことと経過日数が記録されます．別の判定者による判定を加える場合は，別の名前で1回目を行います．
4. 2回目の判定を終えたら，一覧で同じ種類の課題を選択し，「選択した課題を集計」を押します．質問の候補は観点別・起点別の割合，記述箇所の分類は範囲と商品属性の割合，見落としの件数を表示します．両方の回の判定がそろった項目について，一致率とCohenのκ係数を表示します．判定の明細は画面の「判定をCSVで書き出す」か，次のコマンドで保存します．課題IDは準備コマンドの出力または課題のURLで確認できます．

   ```shell
   TASK_ID='ここに課題IDを入力'
   study accuracy export --task "$TASK_ID" --out accuracy.csv
   # 同じ種類の課題をまとめて書き出す場合は --task と別の課題IDを追加する
   ```

確認用の判定案がある場合は，`STUDY_ACCURACY_REFERENCE` にJSONファイルを指定して起動します．JSONでは，課題IDの下に項目ID（レビューの場合はレビューの項目ID）を置き，各項目に `answer`（画面と同じ判定の値）と任意の `reason` を入れます．1回目の未判定項目で初期値を表示し，「保存して次へ」を押した判定にはCSVで `reference_used=1` を記録します．

## デモ

固定の招待コードで，研究2の三つの方式の参加者の画面と，研究1の使用経験者の画面をいつでも表示できます．商品は Amazon Reviews 2023 の2商品（ホワイトノイズマシンと口腔洗浄器）で，商品情報とレビュー12件ずつを日本語に翻訳したものです（[`src/review_study/demo/amazon2023_ja.json`](src/review_study/demo/amazon2023_ja.json)）．質問項目と購入検討者の状況説明（事前に設定した質問内容）はデモのために手作業で作成したものです．事前に設定した質問内容の answered（商品ページで答えが出るか）はデモのための仮の判断です．レビューの要約とトピックは，研究室のサーバの qwen3.8 で生成した出力を元に，レビュー本文と照合して修正したものです（修正点はファイルの `digests` の `note` に記録しています）．`study demo` はモデルを呼び出しません．配布元に利用条件の明記がないため，デモは研究室の中だけで使用し，公開や論文での利用の前に配布元に確認してください．

```shell
study demo
study serve
```

<http://127.0.0.1:8000/p> で次のコードを使用します．デモのコードは再利用できます．終了したあとに同じコードを入力すると，新しいセッションが開始します．

| 方式 | 招待コード |
| --- | --- |
| 立場別の反応（提案） | `demo-role` |
| 自由記述 | `demo-free` |
| 汎用の反応（先行研究の方式） | `demo-reactions` |
| 自由記述と文へのコメント（予備調査だけ） | `demo-comments` |
| 現在の研究2（前半が提案の方式，後半が自由記述） | `demo-g1` |
| 現在の研究2（前半が自由記述，後半が提案の方式） | `demo-g1-free` |

　現在の研究2の二つのコードは，どちらも1件目の商品から始まります．`demo-g1-free` は，このコードを加える前に作成したデモのデータベースにはありません（`study demo` を新しいデータベースで実行してください）．現在の研究2の使用経験者の画面は `demo-answer-g1`（1件目の商品）ですが，質問の採点を取り込むまでは回答する質問がありません．研究1のA1（使用条件を尋ねない）の画面は `/o` で `demo-owner-a1` を使います．研究1と研究2の回答をまとめた1回の参加は <http://127.0.0.1:8000/u> で，`demo-owner-u1`（研究1が先）と `demo-owner-u2`（研究2が先）を使います（両商品．採点を取り込むまでは研究2の質問がないので，研究2の部分は飛ばして記録します）．

デモの研究2は，言及を反応の対象にし，「どの場合について」と「どんな情報を」を使用し，質問を確認してもらう設定です．`demo-role` で記録して前半を確定したあと，<http://127.0.0.1:8000/a> で `demo-answer` を使用すると，使用経験者として質問に回答できます（1件目の商品）．

研究1の使用経験者の画面は <http://127.0.0.1:8000/o> で，招待コードは `demo-owner`（立場別の反応），`demo-owner-reactions`（汎用の反応）です（ホワイトノイズマシンのレビュー）．立場別の反応は，研究2と同じく言及を対象にし，各レビューのトピックのボタンで強調して答えます．レビューの上の「レビューに書かれていない経験を伝えるとき」から，記述のないトピックや「ほかのトピック」について経験を書けます．汎用の反応は文を対象にし，研究2と対称な比較を予備調査で試すための方式です．自由記述は独立した方式にせず，事後の振り返りの設問で集めます．計画は `study owner create --target-unit mention`（既定）で作り，先に `study mentions` で言及と記述のないトピックを取り込みます．第二段階の表示（D2，D3）は立場別の反応から作るので，表示群と基準群への割り付けは立場別の反応の参加者だけに行います．招待は `study owner invites --method reactions` のように方式を指定して作成します．使用条件の選択肢はデモのために手作業で決定したものです．第二段階（`/j`）は使用経験者の回答が集まってから `study judge create` で作成します．

研究者の画面は <http://127.0.0.1:8000/research> です．研究者・評価者・採点者の画面は合言葉で閉じており，既定の合言葉は `review-study` です．最初に開くと合言葉の入力画面になります．既定の値は公開されているので，参加者と同じサーバで運用する場合は `STUDY_RESEARCH_TOKEN` で変えてください（空にすると誰でも開けます）．

実験の画面では，手順（招待，実施，締め切り，採点表の書き出しと取り込み，分析）に沿って進めます．受付は「受付を締め切る」で締め切り，取り消せません．条件の比較は締め切った後に分析の画面に表示します（D54）．各研究の実験目的・実験にかかわる機能・実験対象者・実験用データセット・分析手法は `/research/design` にまとめています．

## 設計上の約束

- 参加者間の旧設計（`between`）では，参加者は一つの方式だけを使用する．前半と後半で閲覧する商品の順は招待ごとに決定し，入れ替える．
- 商品ページの内容は，計画を作成した時点で固定する．実施中に質問項目の公開状態を変更しても，その実験の画面は変わらない．
- 保存する操作は，いまの段階と方式に合っているかをサーバ側で確認する．前半を確定したあとは前半に記録できない．
- 多くの記録は追加と取り消しを行の追加で表し，更新と削除はSQLiteのトリガーで拒否する．参加者のセッションの表は更新する．参加者が撤回した場合も記録は物理的に削除しない．撤回は `withdrawal` に一度だけ追記し，撤回した参加者の記録を分析，判定表，割り当て，アンケート，分析用の書き出しから除く（S10.9）．撤回した参加者を除いたデータは分析用の書き出し（`study export --analysis`）で作る．元のデータベースのファイルから消す必要がある場合は，保存先と保存期間の手続きとしてアプリの外で行う．
- 記録にかかった時間は，課題の画面を最初に表示した時刻から確定した時刻までで算出する．再読み込みでは開始時刻を上書きしない．
- 事後の書き出しの画面には商品名だけを表示し，商品ページと記録は表示しない．
- 振り返りでは，記録ごとに理由の回答を必須とし，回答の用途は後半の記録だけで質問する．理由が欠けていても，記入した内容を削除せずに同じ画面で修正してもらう．属性の質問は最後に配置する．
- 画面の説明は文を増やさず，配置で示す．手順は実際の部品の見本と並べ，任意の部分は沈んだ面と「任意」の印，未確認や既定の候補は対象の横の印で示す．引用は括弧ではなく左の線で示す（文中で括弧を使うときは，原文の「」を『』にして二重にしない）．
- 余白は関係の強さの五段階（`--gap-inside`，`--gap-control`，`--gap-item`，`--gap-group`，`--gap-section`）だけを使い，関係が強いものほど近づける．並べた選択肢は高さをそろえる．`tests/web/test_ui.py` で確認する．
- どの作業の画面も，作業の前に「この画面ですること」を示し，読み終えてから作業の部分を表示する（使用経験者の回答の画面 `/a` を含む）．
- どの方式の商品ページにも同じ要約とトピックのボタンを表示する．トピックのボタンで絞り込んでも，記録の対象は変わらない．
- 前半の記録は，受け手（購入検討者の状況説明を見ていない人）の解釈を通して採点する．採点では元の記録と方式を伏せ，自分が受け手として記述した解釈は採点させない．受け手に提示するのは知りたい情報を表しうる記録だけである（上の「比べる方式」を参照）．
- 採点は内容の一致と使用条件を含む一致の二つで行う．使用条件を含む一致の一致は，内容の一致の一致を前提にする．
- 以前の設計（受け手の解釈による採点）では，適合率は解釈に含まれる知りたい情報の単位で集計し，再現率は答えが出ない事前に設定した質問内容を分母にする．どちらも「一致」だけを集計し，受け手と採点者の組のうちそろった組の平均をとる．一部一致は別に集計する．
- 前半を記録0件で確定した参加者の再現率は0とする．採点者が2名そろっていない参加者は，採点による値の集計から除外する．
- 版の異なるデータベースのファイルは開かない．表の定義が一致しないためである．現在の版は21である．版12〜20のファイルは，開いた時点で列の追加と表の新設により版21へ順に移す（既存の行は書き換えない）．それより古い版は開けないので，旧版の実装でエクスポートする．

## 全体構想の部品

受け取った関心を商品説明とレビューに照合し，答えが見つからないものを使用経験者に通知する仕組み（[研究3の構想](../docs/archive/rebuild-2026-10/study3-overview.md)）の部品は，`legacy/assessment.py`（要素ごとの判定），`legacy/experiments.py`・`legacy/participants.py`（旧来の表示条件と投稿の受け付け）に保持しています．`legacy/assessment.py` は既存の記述の判定（上の節）にも使用します．

## 試験

```shell
uv run --package review-study --group dev pytest study/tests
```

通常の試験では，一時DBの同期書き込みだけを省きます．WAL，外部キー，トランザクション，各試験のDBの独立性は保ちます．本番と同じ同期設定で実行するには `--durable-sqlite` を付けます．生成サーバとブラウザを除いた全件の時間は，`uv run --package review-study pytest study/tests -m 'not live and not browser' --durations=20 -q` で計測できます．

通常の試験はモデルサーバには接続しません．統計の独立照合は `uv run --package review-study --with statsmodels python study/scripts/verify_statistics.py` で実行できます（参加者データは使いません）．

JavaScriptを含む操作は，PlaywrightとChromiumで別に確認します．通常のテスト環境にPlaywrightがなければ，ブラウザの試験だけスキップします．試験は一時DBとローカルサーバを使用し，研究1の第二段階には試験専用の回答を生成します．実験やデモの回答には混入させません．

```shell
uv run --with playwright==1.64.1 --package review-study playwright install chromium
uv run --with playwright==1.64.1 --package review-study --group dev pytest study/tests/web/test_browser.py
uv run --with ruff --package review-study ruff check study/src study/tests
```

ブラウザ試験では保存・取り消し，別の保存操作による未保存入力の保持，通信失敗時の入力保持と自動再送の防止，研究1のD1〜D3をスマートフォン幅で最後まで操作できることを確認します．選択肢の理解しやすさと採点者間の一致は，予備調査で確認する事項です．

## 素材の形式

```json
{
  "productId": "fan-001",
  "version": 1,
  "name": "卓上サーキュレーター AirCalm X1",
  "category": "季節家電",
  "spec": "風量3段階／消費電力 18W",
  "description": "DCモーターを採用しています．",
  "source": "出典を必ず書く",
  "edited": false,
  "reviews": [
    {"id": "r1", "rating": 5, "postedAt": "2026-05-01", "text": "弱運転はとても静かです．"}
  ]
}
```

`source` には出典を記入します．実験のために編集した場合は `edited` に `true` を設定します．

## 設定

| 環境変数 | 既定値 | 内容 |
| --- | --- | --- |
| `STUDY_DB` | `study.db` | SQLiteの場所 |
| `STUDY_PROVIDER` | `ollama` | 生成の接続方式．`ollama`（`/api/chat`）か `openai`（OpenAI互換の `/v1/chat/completions`．研究室のvLLM） |
| `STUDY_API_KEY` | 空 | 接続先のAPIキー（`openai` のとき）．記録や表示には出さない |
| `STUDY_BASE_URL` | `http://127.0.0.1:11434` | 生成に使用するサーバ |
| `STUDY_EMBED_BASE_URL` | `STUDY_BASE_URL` と同じ | 埋め込みに使用するサーバ |
| `STUDY_CHAT_MODEL` | `qwen3:8b` | 生成のモデル |
| `STUDY_EMBED_MODEL` | `bge-m3` | 埋め込みのモデル |
| `STUDY_EMBED_PROVIDER` | `ollama` | `hash` にすると，埋め込みだけをモデルを使用しない文字の特徴で代替する |
| `STUDY_NUM_CTX` | `8192` | 文脈長（`ollama` のときだけ．`openai` ではサーバ側の設定に従う） |
| `STUDY_NUM_PREDICT` | `1600` | 出力の上限 |
| `STUDY_TEMPERATURE` | `0` | 生成の温度 |
| `STUDY_MAX_SPAN_CHARS` | `120` | 文の長さの上限（長い文は読点で分割する） |
| `STUDY_DAILY_CALL_LIMIT` | `2000` | 一日あたりの呼び出し上限 |
| `STUDY_RESEARCH_TOKEN` | `review-study` | 研究者・評価者・採点者の画面の合言葉．空にすると誰でも開ける |
| `STUDY_CONSENT` | `paper` | 同意の得方．`paper` は紙の同意書で得る（画面では求めない）．`screen` にすると，`/u`，`/p`，`/s` の最初に説明と同意の画面を出し，同意を記録（表 `consent`）してから進める |
| `STUDY_CONSENT_CONTACT` | 空 | 画面の説明に表示する連絡先を書いたテキストファイル（連絡先はリポジトリに置かない）．空なら「お渡しした説明書に記載」と表示する |
| `STUDY_SITE_PASSWORD` | 空 | サイト全体の合言葉（HTTPの基本認証）．設定すると，`/healthz` 以外の全ての画面で求める．研究室の外のサーバに置くときに使う |
| `STUDY_REQUIRE_MOUNT` | 空 | データを置くボリュームのマウント先．設定すると，マウントされていない場合と，`STUDY_DB` がその中にない場合に `study serve` は起動しない |
| `STUDY_PUBLIC` | 空 | `1` にすると公開用の設定になり，`STUDY_RESEARCH_TOKEN` が既定の値・空・16文字未満の場合に `study serve` は起動しない |

## 公開用のサーバ

実験の画面は Fly.io の東京リージョンに置きます．構成，最初の準備，素材の入れ方，コピーの取り方は [公開の手順](../docs/system/deploy.md) にまとめました．データベースのコピーは `study backup --out パス` で作り，`study backup-check パス` で戻せるかを確かめます．

## 実験の説明と同意

紙の説明書と同意書は，画面と同じ文面（`src/review_study/participants/consent.py`）から作ります．書式と連絡先は以前の実験の説明書（雛形）から引き継ぎます．評価実験3（使用経験の投稿と回答），評価実験4（質問の作成），予備調査の3つを作ります．文面を変えたら `VERSION` を上げます．

```shell
uv run --package review-study python study/scripts/consent_docx.py 実験説明書.docx 出力先のフォルダ
```

## 画面のアイコン

画面のアイコンは [Lucide](https://lucide.dev/)（ISC ライセンス，v0.469.0）の SVG を `src/review_study/web/static/icons/` に配置して使用しています．ライセンスの全文は同じ場所の `LICENSE` にあります．アイコンは装飾として扱い，意味は必ず文字でも示します．
