# 試作システムの構成と処理の流れ

更新日：2026-10-26

　試作システムの構成，データの流れ，処理の流れを記載する．研究の設計は[研究本文](../../research.md)を基準とする．

<a id="architecture"></a>

## 現行試作のシステム構成

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　予備調査と本実験に使用する試作の構成を示す．設計した手法，実装された機能，評価済みの効果を区別する．実装の状態は[実装の確認](status.md)にある．

<a id="architecture-section-1"></a>

### 全体の構成

　システムは，画面（FastAPI と Jinja2 のテンプレート），研究ごとの処理のモジュール，SQLite のデータベース，言語モデルへの接続からなります（図1）．画面で行う操作はすべてコマンドライン（`study`）からも行えます．実験の準備を手順として記録できるようにするためです．

```mermaid
flowchart LR
  subgraph USERS["利用者"]
    U1["購入検討者"]
    U2["使用経験者"]
    U3["研究者"]
  end
  subgraph WEB["画面（web/app.py，templates，static/app.js）"]
    P["/p 研究2 第一段階<br/>反応・質問の記録"]
    A["/a 研究2 第二段階<br/>質問への回答"]
    O["/o 研究1 第一段階<br/>使用経験者の反応"]
    J["/j 研究1 条件別の旧評価案の判断画面<br/>（現在の計画では使用しない）"]
    R["/research 研究者の画面<br/>計画，招待，集計，CSV"]
    L["/rate /judge /interpret /code<br/>以前の設計の画面<br/>（質問項目の評定，参照判定，受け手の解釈，採点）"]
  end
  CLI["コマンドライン cli.py<br/>インポート，計画，招待，<br/>集計，エクスポート，study power"]
  subgraph CORE["処理のモジュール"]
    T["trial.py<br/>研究2の計画，記録，集計"]
    Q["requests.py<br/>質問の候補の推定"]
    AN["answer.py<br/>質問の割り付けと回答"]
    TG["targets.py<br/>言及，記述のないトピック，条件の語彙"]
    DG["digest.py<br/>要約とトピック"]
    OW["owner.py<br/>研究1の二つの段階"]
    AS["assess.py，reference.py<br/>既存の記述に答えがあるかの判定"]
    GN["generate.py<br/>質問項目の草案の生成"]
    PW["power.py<br/>規模と検出力のシミュレーション"]
    IN["ingest.py，textseg.py，index.py<br/>素材のインポートと区間の分割"]
    EX["export.py<br/>CSV と ZIP のエクスポート"]
  end
  subgraph LLM["言語モデル"]
    LC["llm.py，prompts.py，schemas.py<br/>呼び出し，指示文の版，出力の検証"]
    AD["adapters<br/>ollama.py，offline.py"]
    SV["Ollama 互換のサーバ<br/>既定：qwen3:8b，bge-m3"]
  end
  DB[("SQLite（db.py）<br/>study.db，版14<br/>多くの表は更新と削除を拒否する<br/>（セッションの表は更新する）")]
  U1 --> P
  U2 --> A
  U2 --> O
  U1 --> J
  U3 --> R
  U3 --> CLI
  P --> T
  A --> AN
  O --> OW
  J --> OW
  R --> T
  R --> OW
  T --> Q
  T --> TG
  T --> DG
  AN --> T
  CLI --> T
  CLI --> AN
  CLI --> OW
  CLI --> IN
  CLI --> EX
  CLI --> PW
  Q -. "inference が model のとき" .-> LC
  DG -. "要約の草案" .-> LC
  AS --> LC
  AS -. "関連する記述の検索（index.py の埋め込み）" .-> AD
  GN --> LC
  CLI --> GN
  CLI --> AS
  CLI --> DG
  LC --> AD --> SV
  T --> DB
  AN --> DB
  OW --> DB
  TG --> DB
  IN --> DB
  EX --> DB
  LC -. "呼び出しの記録（llm_run）" .-> DB
```

<a id="architecture-figure-1"></a>

図1　システムの全体の構成

　表1に，構成の要点を示します．

<a id="architecture-table-1"></a>

表1　構成の要点

| 部分 | 要点 |
| --- | --- |
| 画面 | サーバ側で表示を生成します．JavaScript は，ページを再読み込みせずに一部を置換することと，操作の時刻を送信することだけに使用します．JavaScript がない環境でも，通常のフォームの送信として同様に動作します |
| 保存 | 多くの記録は追加と取り消しを行の追加で表し，更新と削除は SQLite のトリガーで拒否します．参加者のセッションの表は更新します．参加者が撤回した場合に記録を削除する手順はありません（採用した設計との差．S10.8）．版の異なるデータベースのファイルは開きません |
| 実験の画面の固定 | 商品ページの内容（レビュー，要約，言及，記述のないトピック，語彙，画面の設定）は，計画を作成した時点で snapshot に固定します．実施中に素材を修正しても，その実験の画面は変わりません |
| 言語モデル | 接続先とモデルは環境変数（`STUDY_PROVIDER`，`STUDY_BASE_URL`，`STUDY_CHAT_MODEL` など）だけで切り替えます．失敗しても別のモデルへ自動では切り替えません．呼び出しは，採用しなかった出力も含めて `llm_run` に記録し，入力は要約値（ハッシュ）だけを記録します．既定の接続先は同じ計算機の上のサーバで，接続先のURLに制限はありません（接続先を研究室の中のサーバに限ることは採用した設計との差．S10.8） |
| 言語モデルを使用する箇所 | 要約とトピックの草案（`digest.py`），質問項目の草案（`generate.py`），既存の記述に答えがあるかの判定（`assess.py`．関連する記述は `index.py` の埋め込みで検索する），質問の候補の推定（`requests.py`）の四つです．参加者の操作中に呼び出されうるのは，推定の方式が `model` の計画での質問の候補の推定だけです．要約と質問項目の草案は，研究者が確認してから画面に表示します |
| 質問の候補の推定 | 規則による方式（`template`）では言語モデルを呼び出しません．言語モデルによる方式（`model`）で使用できない出力が返ったときは，失敗時の処理の設定に従い，規則の候補を使用する（`fallback:理由` として記録する）か，候補なしの失敗として残します．本実験では候補なしの失敗として残します（D52） |
| 研究者の画面 | 合言葉で閉じます．既定の合言葉は `review-study` で，参加者と同じサーバで運用する場合は `STUDY_RESEARCH_TOKEN` で変えます（空にすると誰でも開けます）．実験ごとに手順・研究の論理・締め切りを示し，締め切るまで条件の比較を表示しません（D54） |

<a id="data-flow"></a>

## 研究ごとのデータの流れ

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　実験の段階と，データベースに記録する情報を対応づける．ER図は[データモデル](data-model.md#overview)，処理の条件分岐は[処理フロー](architecture.md#processing)にある．

<a id="data-flow-section-2"></a>

### 研究2のデータの流れ

　研究2の三段階と，各段階で使用する表を図1に示します．

```mermaid
flowchart LR
  M["素材<br/>material，document，span<br/>mention，absent_topic，condition_vocab<br/>review_digest，scenario"] --> PL["計画<br/>trial_plan，product_slot<br/>snapshot（画面の固定）"]
  PL --> S1["第一段階：購入検討者（/p）<br/>trial_session，trial_record，trial_event"]
  S1 --> RQ["質問<br/>request<br/>（推定の候補，確認，実際に使用した方式）"]
  RQ --> AS["割り付け<br/>answer_assignment<br/>（回答の画面を最初に開いたときに固定．一つの質問に一人）"]
  AS --> S2["第二段階：使用経験者（/a）<br/>answer_session，answer，answer_event"]
  S2 --> CSV["エクスポート<br/>requests.csv，answers.csv，<br/>参加者ごとの集計"]
  CSV --> S3["第三段階：採点<br/>採点表の書き出しと取り込み（study score）"]
```

<a id="data-flow-figure-1"></a>

図1　研究2のデータの流れ

　現在の試作では，参加者内比較の計画で招待の作成時に回答枠を抽出し，枠の質問内容に一致すると採点された最初の最終質問を割り付ける．採用した設計では，回答の前にトピックの単位で質問と枠を対応づけ，上限まで複数の質問を示す（D64，D68．S10.4）．

<a id="data-flow-section-3"></a>

### 研究1のデータの流れ

　図2は研究1の条件別の旧評価案の計画の流れであり，現在の計画（A1）では第二段階（/j）を使用しない．A1では，使用経験者の回答（owner_reaction）と投稿済みのレビューの言及の判定（`study owner posted`）から，一人を除いた照合を計算する（`study owner a1`）．

```mermaid
flowchart LR
  M["素材<br/>material，document，span"] --> OP["第一段階の計画<br/>owner_plan，owner_invite<br/>（提示するレビューと使用条件の選択肢を固定）"]
  OP --> O1["第一段階：使用経験者（/o）<br/>owner_condition，owner_reaction，<br/>owner_answer，owner_event<br/>（表示群と基準群に割り付け）"]
  O1 --> JP["第二段階の計画<br/>judge_plan，judge_invite<br/>（表示群の集計と基準群の回答を固定）"]
  JP --> J2["第二段階：購入検討者（/j）<br/>judgement，judge_event<br/>（表示 D1〜D3 のいずれか）"]
  J2 --> SM["集計<br/>study judge summary，CSV"]
```

<a id="data-flow-figure-2"></a>

図2　研究1のデータの流れ

<a id="processing"></a>

## 実験準備と購入検討者の処理フロー

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　研究者による準備，商品ページの提示，反応の記録と質問の作成を示す．回答と研究1の処理は[回答・判断のフロー](architecture.md#answer)にある．

<a id="processing-section-4-1"></a>

### 研究者の準備からエクスポートまで

　図1は参加者間の旧設計（`between`）を含む準備の流れである．参加者内比較の計画では，招待を群ごとに作成し（`study plan invites --group`），採点表を書き出して取り込み（`study score`），回答枠の表（`frames.csv`）で集計する．質問項目の生成と公開は以前の設計の部品であり，現在の計画では使用しない．研究2の実験は，図1の順に準備して実施します．括弧内はコマンドラインの操作です．要約と質問項目は言語モデルで草案を生成できますが，研究者が確認してからインポートします．

```mermaid
flowchart TB
  I["素材をインポートする<br/>（study import）"] --> M["言及と記述のないトピック，条件の語彙をインポートする<br/>（study mentions，study vocab）"]
  I --> D["要約とトピックを生成し，確認してインポートする<br/>（study digest generate / import / show）"]
  I --> G["質問項目を生成し，確認して公開する<br/>（study generate，study publish）"]
  I --> SC["購入検討者の状況説明と事前に設定した質問内容をインポートする<br/>（study scenario）"]
  M --> PL["計画を作成する．商品ページの内容を snapshot に固定する<br/>（study plan create．画面の設定：対象の単位，追加できる情報，確認，推定の方式）"]
  D --> PL
  G --> PL
  SC --> PL
  PL --> IV["招待を作成する<br/>購入検討者：study plan invites（層ごと，方式と商品の順をそろえる）<br/>使用経験者：study answer invites（商品ごと）"]
  IV --> SV["画面を起動する（study serve）"]
  SV --> S1["第一段階：購入検討者が /p で記録する"]
  S1 --> S2["第二段階：使用経験者が /a で質問に回答する"]
  S2 --> EX["エクスポートする<br/>requests.csv，answers.csv，参加者ごとの集計（study compare），<br/>ZIP（study export）"]
  EX --> SC3["第三段階：採点者がエクスポートした表で採点する"]
```

<a id="processing-figure-1"></a>

図1　研究者の準備からエクスポートまで

<a id="processing-section-4-2"></a>

### 購入検討者のセッションの段階

　図2は参加者間の旧設計のセッションの段階である．参加者内比較の計画では，二つの相（方式または条件）ごとに課題を確定し，相ごとに記録のしかたを評価する．後半の自由な関心，書き出し，振り返りは行わない．購入検討者のセッションは，図2の段階を順に進みます．保存する操作は，いまの段階と方式に合っているかをサーバ側で確認します．前半を確定したあとは，前半には記録できません．

```mermaid
stateDiagram-v2
  [*] --> intro: 招待コードを入力する（POST /p）
  intro --> task1: 説明を読む
  task1 --> rating: 前半を確定する（購入検討者の状況説明で指定した知りたい情報）
  rating --> task2: 記録のしかたを5段階で評価する
  task2 --> recall: 後半を確定する（自分の関心）
  recall --> reflection: 知りたかったことを書き出す
  reflection --> profile: 記録ごとの理由に回答する
  profile --> done: 属性に回答する
  done --> [*]
```

<a id="processing-figure-2"></a>

図2　購入検討者のセッションの段階

<a id="processing-section-4-3"></a>

### 反応から質問を生成する処理

　購入検討者が言及に「もっと詳しく知りたい」を付与してから，質問が確定するまでの処理を図3に示します．画面のフォームは通常の送信として実装し，JavaScript（`static/app.js`）があるときは，送信の結果のページから特定の領域だけを置換します．

```mermaid
sequenceDiagram
  actor B as 購入検討者
  participant JS as ブラウザ（app.js）
  participant W as web/app.py
  participant T as trial.py
  participant Q as requests.py
  participant L as llm.py（model のときだけ）
  participant DB as SQLite
  B->>JS: 言及を押し，「もっと詳しく知りたい」を押す
  JS->>W: POST /p/task/1/buyer-detail（target，任意で場合と情報の形）
  W->>T: set_buyer_detail
  T->>T: 段階と方式を確認し，場合の値が語彙にあるかを確認する
  T->>DB: trial_record を追加（反応と追加した情報）
  T->>Q: candidates_for（反応，言及のトピックと文脈，場合，情報の形）
  alt 推定の方式が template
    Q-->>T: 規則による候補（三つまで）
  else 推定の方式が model
    Q->>L: 候補を生成させる（指示文の版，出力の形式を指定）
    L->>DB: llm_run を追加（採用しなかった出力も記録する）
    L-->>Q: 候補
    Q->>Q: 入力にない場合の値を含む候補を除外する．使用できなければ規則の候補にする
    Q-->>T: 候補と，実際に使用した方式（model か fallback:理由）
  end
  T->>DB: request を追加（確認する計画では origin = pending）
  W-->>JS: 303 /p/task/1（反応した言及の位置へ戻す）
  JS->>W: GET /p/task/1
  W-->>JS: 新しいページ
  JS->>B: 記録の欄と候補のカードだけを置換する（開いていたカードは開いたまま）
  opt 購入検討者が確認する（任意）
    B->>JS: 候補を選択するか，「どれでもない」を選択して短く記述する
    JS->>W: POST /p/task/1/request
    W->>T: confirm_request
    T->>DB: request を追加（origin = confirmed か own_text）
  end
  B->>W: POST /p/task/1/confirm（前半を確定）
  W->>T: confirm_task
  T->>DB: 確認していない質問に，先頭の候補を使用した request を追加（origin = unconfirmed）
  W-->>B: 次の段階（記録のしかたの評価）へ
```

<a id="processing-figure-3"></a>

図3　反応から質問を生成する処理

　S10.2の改修で，本人の確認を必須にした．図3の「確認する（任意）」は必須の操作であり，確認していない候補は送らず，確認待ちのまま「質問なし」として残す（D65）．以前に作った計画で残った unconfirmed の行は読めるようにしている．

　以前の設計の方式（汎用の反応．現在の計画では使用しない）では，「詳細希望」と「難解／不自然」を付与した時点で，同じ推定で候補を一つ生成し，確認せずに質問にします（origin = inferred）．自由記述では，記述した質問をそのまま質問にします（origin = written）．

　「判断材料になった」は記録するだけで質問を生成しない．未掲載のトピックを選択した場合は，トピックと商品情報から候補を生成する．図3は原文のある記述に対する処理であり，未掲載のトピックへの入力を原文への反応として扱わない．現在の試作で使用経験者に提示する質問は，確認後の質問文または未確認の先頭候補である（採用した設計では確認後の質問文だけ．D65）．

<a id="answer"></a>

## 使用経験者の回答と研究1の処理フロー

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　使用経験者への質問の割り付けと回答，研究1の二段階を示す．

<a id="answer-section-4-4"></a>

### 使用経験者が質問に回答する処理

　図1は現在の試作の処理である．参加者内比較の計画では使用条件の入力（`/a/conditions`）を表示せず，割り付ける対象は前半・後半の相で枠の質問内容に一致すると採点された質問である．採用した設計との差（トピックの単位の対応づけ，上限までの複数の質問，辞退と回答時間の記録）はS10.4・S10.5で改修する．使用経験者が招待コードを入力してから回答を終了するまでの処理を図1に示します．質問の割り付けは，最初に質問を受け取る時点で一度だけ決定します．

```mermaid
sequenceDiagram
  actor O as 使用経験者
  participant W as web/app.py
  participant A as answer.py
  participant T as trial.py
  participant DB as SQLite
  O->>W: POST /a（招待コード）
  W->>A: start_answer_session
  A->>DB: answer_session を追加
  O->>W: POST /a/conditions（場面，使い方，期間）
  W->>A: save_conditions（語彙にある値かを確認する）
  O->>W: GET /a/task
  W->>A: queue
  alt まだ割り付けていない
    A->>T: final_requests（その商品を前半に見た購入検討者の確定した質問）
    A->>A: 質問ごとの回答と割り付けの数を集計し，一人に満たない質問を選択する
    A->>A: 方式ごとに順に一件ずつ抽出し，同じトピックの質問を別の方式から選択しない（12件まで）
    A->>DB: answer_assignment を追加（順を固定）
  end
  A-->>W: 割り付けた順から回答済みを除外した一覧
  W->>A: mark_shown（最初に表示した時刻を記録）
  W-->>O: 質問の画面（原文の中の強調，質問文，回答できるかの確認，回答欄）．方式名は表示しない
  O->>W: POST /a/answer（回答できるか，選択式の回答，数値，記述，使用条件）
  W->>A: save_answer
  A->>DB: answer を追加
  W-->>O: 303 /a/task（次の質問．残りがなければ「質問は以上です」）
  O->>W: POST /a/finish
  W->>A: finish（終了したセッションの未回答の質問は，ほかの人に割り付け直せるようになる）
```

<a id="answer-figure-1"></a>

図1　使用経験者が質問に回答する処理

<a id="answer-section-4-5"></a>

### 研究1の処理

　図2は研究1の条件別の旧評価案の処理であり，現在の計画（A1）では使用条件の入力，表示群・基準群，第二段階（/j）を使用しない．研究1の二つの段階の処理を図2に示します．

```mermaid
flowchart TB
  subgraph ST1["第一段階：使用経験者（/o）"]
    O1["招待コードを入力する"] --> O2["使用条件を入力する（期間，場面，使い方）．<br/>使用確認の質問に回答する（設定した計画だけ）"]
    O2 --> O3["照合に使用する条件の値ごとに，表示群と基準群へ割り付ける<br/>（条件の保存と同じトランザクション）"]
    O3 --> O4["レビューの言及ごとに，問1（経験と一致するか）と<br/>問2（条件によって異なるか）に回答する．<br/>反応と，その言及の使用条件を同時に保存する．ほかの人の反応は表示しない"]
    O4 --> O5["確定して，振り返りに回答する"]
  end
  subgraph ST2["第二段階：購入検討者（/j）"]
    J0["研究者が計画を作成する（study judge create）．<br/>表示群の集計と基準群の回答をこの時点で固定する"]
    J1["招待コードを入力し，説明を読む"] --> J2["状況を読み，言及ごとに，その状況で成り立つかと確信度を回答する．<br/>表示は D1（役に立った件数），D2（反応の件数），D3（条件ごとの内訳）のいずれか"]
    J0 --> J1
  end
  O5 --> J0
  J2 --> SM["基準との一致率などを集計する（study judge summary）"]
```

<a id="answer-figure-2"></a>

図2　研究1の処理
