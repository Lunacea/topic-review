# システム構成

作成日：2026-10-05

　予備調査と本実験に使用する試作（`study/`）の構成を示します．操作方法は [`README.md`](../../../../study/README.md) に，研究の設計は [`../docs/planning/request-design.md`](../docs/planning/request-design.md)（研究2）と [`../docs/study1/overview.md`](../docs/study1/overview.md)（研究1）にあります．

## 1. 全体の構成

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
    A["/a 研究2 第二段階<br/>依頼への回答"]
    O["/o 研究1 第一段階<br/>使用経験者の反応"]
    J["/j 研究1 第二段階<br/>当てはまりの判断"]
    R["/research 研究者の画面<br/>計画，招待，集計，CSV"]
    L["/rate /judge /interpret /code<br/>以前の設計の画面<br/>（質問項目の評定，参照判定，受け手の解釈，採点）"]
  end
  CLI["コマンドライン cli.py<br/>インポート，計画，招待，<br/>集計，エクスポート，study power"]
  subgraph CORE["処理のモジュール"]
    T["trial.py<br/>研究2の計画，記録，集計"]
    Q["requests.py<br/>依頼の候補の推定"]
    AN["answer.py<br/>依頼の割り付けと回答"]
    TG["targets.py<br/>言及，記述のない話題，条件の語彙"]
    DG["digest.py<br/>要約と特徴"]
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
  DB[("SQLite（db.py）<br/>study.db，版10<br/>記録の表は更新と削除を拒否する")]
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

図1　システムの全体の構成

　表1に，構成の要点を示します．

表1　構成の要点

| 部分 | 要点 |
| --- | --- |
| 画面 | サーバ側で表示を生成します．JavaScript は，ページを再読み込みせずに一部を置換することと，操作の時刻を送信することだけに使用します．JavaScript がない環境でも，通常のフォームの送信として同様に動作します |
| 保存 | 記録は追加と取り消しを行の追加で表し，更新と削除は SQLite のトリガーで拒否します．版の異なるデータベースのファイルは開きません |
| 実験の画面の固定 | 商品ページの内容（レビュー，要約，言及，記述のない話題，語彙，画面の設定）は，計画を作成した時点で snapshot に固定します．実施中に素材を修正しても，その実験の画面は変わりません |
| 言語モデル | 接続先とモデルは環境変数（`STUDY_PROVIDER`，`STUDY_BASE_URL`，`STUDY_CHAT_MODEL` など）だけで切り替えます．失敗しても別のモデルへ自動では切り替えません．呼び出しは，採用しなかった出力も含めて `llm_run` に記録します |
| 言語モデルを使用する箇所 | 要約と特徴の草案（`digest.py`），質問項目の草案（`generate.py`），既存の記述に答えがあるかの判定（`assess.py`．関連する記述は `index.py` の埋め込みで検索する），依頼の候補の推定（`requests.py`）の四つです．参加者の操作中に呼び出されうるのは，推定の方式が `model` の計画での依頼の候補の推定だけです．要約と質問項目の草案は，研究者が確認してから画面に表示します |
| 依頼の候補の推定 | 規則による方式（`template`）では言語モデルを呼び出しません．言語モデルによる方式（`model`）で使用できない出力が返ったときは規則の候補を使用し，実際に使用した方式を `fallback:理由` として記録します |
| 研究者の画面 | 既定では誰でも開けます．参加者と同じサーバで運用する場合は `STUDY_RESEARCH_TOKEN` を設定します |

## 2. 研究2のデータの流れ

　研究2の三段階と，各段階で使用する表を図2に示します．

```mermaid
flowchart LR
  M["素材<br/>material，document，span<br/>mention，absent_topic，condition_vocab<br/>review_digest，scenario"] --> PL["計画<br/>trial_plan，product_slot<br/>snapshot（画面の固定）"]
  PL --> S1["第一段階：購入検討者（/p）<br/>trial_session，trial_record，trial_event"]
  S1 --> RQ["依頼<br/>request<br/>（推定の候補，確認，実際に使用した方式）"]
  RQ --> AS["割り付け<br/>answer_assignment<br/>（開始時に固定．一つの依頼に一人）"]
  AS --> S2["第二段階：使用経験者（/a）<br/>answer_session，answer，answer_event"]
  S2 --> CSV["エクスポート<br/>requests.csv，answers.csv，<br/>参加者ごとの集計"]
  CSV --> S3["第三段階：採点<br/>予備調査ではエクスポートした表で行う"]
```

図2　研究2のデータの流れ

## 3. 研究1のデータの流れ

　研究1の二段階と，各段階で使用する表を図3に示します．

```mermaid
flowchart LR
  M["素材<br/>material，document，span"] --> OP["第一段階の計画<br/>owner_plan，owner_invite<br/>（提示するレビューと使用条件の選択肢を固定）"]
  OP --> O1["第一段階：使用経験者（/o）<br/>owner_condition，owner_reaction，<br/>owner_answer，owner_event<br/>（表示群と基準群に割り付け）"]
  O1 --> JP["第二段階の計画<br/>judge_plan，judge_invite<br/>（表示群の集計と基準群の回答を固定）"]
  JP --> J2["第二段階：購入検討者（/j）<br/>judgement，judge_event<br/>（表示 D1〜D3 のいずれか）"]
  J2 --> SM["集計<br/>study judge summary，CSV"]
```

図3　研究1のデータの流れ

## 4. 処理のフロー

　研究者の準備からエクスポートまでの流れ（4.1節），購入検討者のセッションの段階（4.2節），反応から依頼を生成する処理（4.3節），使用経験者が依頼に回答する処理（4.4節），研究1の処理（4.5節）を示します．

### 4.1 研究者の準備からエクスポートまで

　研究2の実験は，図4の順に準備して実施します．括弧内はコマンドラインの操作です．要約と質問項目は言語モデルで草案を生成できますが，研究者が確認してからインポートします．

```mermaid
flowchart TB
  I["素材をインポートする<br/>（study import）"] --> M["言及と記述のない話題，条件の語彙をインポートする<br/>（study mentions，study vocab）"]
  I --> D["要約と特徴を生成し，確認してインポートする<br/>（study digest generate / import / show）"]
  I --> G["質問項目を生成し，確認して公開する<br/>（study generate，study publish）"]
  I --> SC["状況の文と指定要求をインポートする<br/>（study scenario）"]
  M --> PL["計画を作成する．商品ページの内容を snapshot に固定する<br/>（study plan create．画面の設定：対象の単位，追加できる情報，確認，推定の方式）"]
  D --> PL
  G --> PL
  SC --> PL
  PL --> IV["招待を作成する<br/>購入検討者：study plan invites（層ごと，方式と商品の順をそろえる）<br/>使用経験者：study answer invites（商品ごと）"]
  IV --> SV["画面を起動する（study serve）"]
  SV --> S1["第一段階：購入検討者が /p で記録する"]
  S1 --> S2["第二段階：使用経験者が /a で依頼に回答する"]
  S2 --> EX["エクスポートする<br/>requests.csv，answers.csv，参加者ごとの集計（study compare），<br/>ZIP（study export）"]
  EX --> SC3["第三段階：採点者がエクスポートした表で採点する"]
```

図4　研究者の準備からエクスポートまで

### 4.2 購入検討者のセッションの段階

　購入検討者のセッションは，図5の段階を順に進みます．保存する操作は，いまの段階と方式に合っているかをサーバ側で確認します．前半を確定したあとは，前半には記録できません．

```mermaid
stateDiagram-v2
  [*] --> intro: 招待コードを入力する（POST /p）
  intro --> task1: 説明を読む
  task1 --> rating: 前半を確定する（状況の文で指定した要求）
  rating --> task2: 記録のしかたを5段階で評価する
  task2 --> recall: 後半を確定する（自分の関心）
  recall --> reflection: 知りたかったことを書き出す
  reflection --> profile: 記録ごとの理由に回答する
  profile --> done: 属性に回答する
  done --> [*]
```

図5　購入検討者のセッションの段階

### 4.3 反応から依頼を生成する処理

　購入検討者が言及に「もっと詳しく知りたい」を付与してから，依頼が確定するまでの処理を図6に示します．画面のフォームは通常の送信として実装し，JavaScript（`static/app.js`）があるときは，送信の結果のページから特定の領域だけを置換します．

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
  T->>Q: candidates_for（反応，言及の話題と文脈，場合，情報の形）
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
  T->>DB: 確認していない依頼に，先頭の候補を使用した request を追加（origin = unconfirmed）
  W-->>B: 次の段階（記録のしかたの評価）へ
```

図6　反応から依頼を生成する処理

　汎用の反応では，「詳細希望」と「難解／不自然」を付与した時点で，同じ推定で候補を一つ生成し，確認せずに依頼にします（origin = inferred）．自由記述では，記述した質問をそのまま依頼にします（origin = written）．

### 4.4 使用経験者が依頼に回答する処理

　使用経験者が招待コードを入力してから回答を終了するまでの処理を図7に示します．依頼の割り付けは，最初に依頼を受け取る時点で一度だけ決定します．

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
    A->>T: final_requests（その商品を前半に見た購入検討者の確定した依頼）
    A->>A: 依頼ごとの回答と割り付けの数を集計し，一人に満たない依頼を選択する
    A->>A: 方式ごとに順に一件ずつ抽出し，同じ話題の依頼を別の方式から選択しない（12件まで）
    A->>DB: answer_assignment を追加（順を固定）
  end
  A-->>W: 割り付けた順から回答済みを除外した一覧
  W->>A: mark_shown（最初に表示した時刻を記録）
  W-->>O: 依頼の画面（原文の中の強調，依頼の文，回答できるかの確認，回答欄）．方式名は表示しない
  O->>W: POST /a/answer（回答できるか，選択式の回答，数値，記述，使用条件）
  W->>A: save_answer
  A->>DB: answer を追加
  W-->>O: 303 /a/task（次の依頼．残りがなければ「質問は以上です」）
  O->>W: POST /a/finish
  W->>A: finish（終了したセッションの未回答の依頼は，ほかの人に割り付け直せるようになる）
```

図7　使用経験者が依頼に回答する処理

### 4.5 研究1の処理

　研究1の二つの段階の処理を図8に示します．

```mermaid
flowchart TB
  subgraph ST1["第一段階：使用経験者（/o）"]
    O1["招待コードを入力する"] --> O2["使用条件を入力する（期間，場面，使い方）．<br/>使用確認の質問に回答する（設定した計画だけ）"]
    O2 --> O3["照合に使用する条件の値ごとに，表示群と基準群へ割り付ける<br/>（条件の保存と同じトランザクション）"]
    O3 --> O4["レビューの文ごとに，問1（経験と一致するか）と<br/>問2（条件によって異なるか）に回答する．<br/>反応と，その文の使用条件を同時に保存する．ほかの人の反応は表示しない"]
    O4 --> O5["確定して，振り返りに回答する"]
  end
  subgraph ST2["第二段階：購入検討者（/j）"]
    J0["研究者が計画を作成する（study judge create）．<br/>表示群の集計と基準群の回答をこの時点で固定する"]
    J1["招待コードを入力し，説明を読む"] --> J2["状況を読み，文ごとに，その状況で成り立つかと確信度を回答する．<br/>表示は D1（役に立った件数），D2（反応の件数），D3（条件ごとの内訳）のいずれか"]
    J0 --> J1
  end
  O5 --> J0
  J2 --> SM["基準一致率などを集計する（study judge summary）"]
```

図8　研究1の処理

## 5. 以前の設計の部品

　次の部品は，以前の設計（質問項目の評定，受け手の解釈による採点，旧来の表示条件）で使用したものです．現在の研究2の評価には使用しませんが，既存の記述に答えがあるかの判定（研究3の前処理）や，過去の記録のエクスポートのために保持しています．

| 部品 | 内容 |
| --- | --- |
| `generate.py`，`analysis.py` | 質問項目の生成と，実験1（質問項目の出所による違い）の集計 |
| `assess.py`，`reference.py` | 既存の記述に答えがあるかの自動判定と人手の参照判定（画面は `/judge`） |
| `experiment.py`，`participant.py` | 旧来の表示条件と，投稿の受け付け |
| `/rate`，`/interpret`，`/code` の画面 | 質問項目の評定，受け手の解釈，採点 |
