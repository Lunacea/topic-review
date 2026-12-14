# 試作システムのデータモデル

更新日：2026-10-26

　試作システムのデータモデルを，素材，研究1，研究2に分けて記載する．

<a id="overview"></a>

## 現行試作のデータモデル

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　システムのデータモデルを，素材，研究2，研究1に分けて示す．巨大な一枚の図に全表を含めず，各研究の主要な関係を読む構成とする．各図は現行コードのSQLiteの定義に基づく．

| 図 | 内容 |
| --- | --- |
| [素材と言及のER図](data-model.md#materials) | 商品，レビュー，原文の区間，トピックごとの言及と文脈，条件の語彙 |
| [研究2のER図](data-model.md#study2) | 計画，割り付け，購入検討者の記録，質問，使用経験者の回答 |
| [研究1のER図](data-model.md#study1) | 使用経験者の反応と使用条件，表示群・基準群，購入検討者の判断 |

　多くの表では，履歴は行の更新ではなく追記で表す．参加者のセッションの表（`*_session`）は更新する．参加者が撤回した場合に記録を削除する手順はない（採用した設計との差．S10.8）．現在の状態を最後の行やviewから導く表があるため，すべての行をそのまま独立した観測として集計しない．

　反応や質問の履歴に加え，`trial_event`，`answer_event`，`owner_event`，`judge_event`には画面の進行や操作を記録する．`trial_rating`，`trial_answer`，`owner_answer`には質問紙等を記録する．ER図ではこれらと以前の実験の表を省略した．全列と制約は[スキーマ定義](../../../study/src/review_study/core/db.py)にある．

　条件は意味の違いを保持する．元のレビューの条件，購入検討者が知りたい場合，回答者の使用条件を，同じ値の語彙を使っても同じ欄に上書きしない．現在の記録形式と設計の差は[実装状態](status.md)で確認する．

　研究2の採点は，採点表を書き出して取り込み（`score`），回答枠の表（`frames.csv`）で枠ごとの結果を書き出す．H4の混合効果のモデル，H2の補助分析，H3の差と区間と欠測の感度分析，回答の負担の指標は未実装である（S10.6）．以前の`interpretation`と`coding`は受け手の解釈を評価する表であり，現在の回答の採点用の表として扱わない．

<a id="materials"></a>

## 素材と言及のER図

　現行の[db.py](../../../study/src/review_study/core/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

```mermaid
erDiagram
  material {
    string id PK
  }
  document {
    string id PK
    string material_id FK
  }
  span {
    string id PK
    string document_id FK
    int start
    int end_offset
  }
  mention {
    string id PK
    string material_id FK
    string topic
    string document_id FK
  }
  mention_range {
    string id PK
    string mention_id FK
    string role
    int start
    int end_offset
  }
  absent_topic {
    string id PK
    string material_id FK
    string topic
  }
  condition_vocab {
    string id PK
    string material_id FK
  }
  review_digest {
    string id PK
    string material_id FK
    string origin
  }
  snapshot {
    string id PK
    string experiment_id FK
    string material_id FK
  }
  scenario {
    string id PK
    string material_id FK
  }
  scenario_need {
    string id PK
    string scenario_id FK
  }
  material ||--o{ document : "material_id"
  document ||--o{ span : "document_id"
  document ||--o{ mention : "document_id"
  material ||--o{ mention : "material_id"
  mention ||--o{ mention_range : "mention_id"
  material ||--o{ absent_topic : "material_id"
  material ||--o{ condition_vocab : "material_id"
  material ||--o{ review_digest : "material_id"
  material ||--o{ snapshot : "material_id"
  material ||--o{ scenario : "material_id"
  scenario ||--o{ scenario_need : "scenario_id"
```

図1　素材と言及のER図

　別の図にある表への参照を表1に示す．

表1　図の外の表への参照

| 表 | 外部キー | 参照先 |
| --- | --- | --- |
| `snapshot` | `experiment_id` | `experiment` |

　`mention_range.role`は対象と文脈を区別し，範囲は原文の文字位置で保存する．図の`end_offset`は実装の列名`end`を意味する．トピックは`mention.topic`の文字列であり，独立したトピック表への外部キーではない．

　[データモデルの入口](data-model.md#overview)に戻る．

<a id="study1"></a>

## 研究1のER図

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　現行の[db.py](../../../study/src/review_study/core/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

```mermaid
erDiagram
  experiment {
    string id PK
  }
  owner_plan {
    string experiment_id PK,FK
    string material_id FK
    string snapshot_id FK
    string conditions
    string match_on
    string target_unit
  }
  owner_invite {
    string id PK
    string experiment_id FK
  }
  owner_session {
    string id PK
    string invite_id FK
    string experiment_id FK
    string grp
  }
  owner_condition {
    string id PK
    string session_id FK
  }
  owner_reaction {
    string id PK
    string session_id FK
    string consistency
    string depends
  }
  owner_note {
    string id PK
    string session_id FK
    string topic
  }
  judge_plan {
    string experiment_id PK,FK
    string owner_experiment_id FK
    string snapshot_id FK
  }
  judge_invite {
    string id PK
    string experiment_id FK
    string display
  }
  judge_session {
    string id PK
    string invite_id FK
    string experiment_id FK
    string display
  }
  judgement {
    string id PK
    string session_id FK
  }
  experiment |o--o| owner_plan : "experiment_id"
  experiment ||--o{ owner_invite : "experiment_id"
  experiment ||--o{ owner_session : "experiment_id"
  owner_invite ||--o{ owner_session : "invite_id"
  owner_session ||--o{ owner_condition : "session_id"
  owner_session ||--o{ owner_reaction : "session_id"
  owner_session ||--o{ owner_note : "session_id"
  experiment ||--o{ judge_plan : "owner_experiment_id"
  experiment |o--o| judge_plan : "experiment_id"
  experiment ||--o{ judge_invite : "experiment_id"
  experiment ||--o{ judge_session : "experiment_id"
  judge_invite ||--o{ judge_session : "invite_id"
  judge_session ||--o{ judgement : "session_id"
```

図1　研究1のER図

　別の図にある表への参照を表1に示す．

表1　図の外の表への参照

| 表 | 外部キー | 参照先 |
| --- | --- | --- |
| `owner_plan` | `snapshot_id` | `snapshot` |
| `owner_plan` | `material_id` | `material` |
| `judge_plan` | `snapshot_id` | `snapshot` |
| `posted_judgment` | `material_id`，`mention_id`，`document_id` | `material`，`mention`，`document` |

　`owner_plan`と`judge_plan`の`experiment_id`は単独の主キーなので，一つの実験を参照する計画は各表で最大一件となる．SQLiteの定義には`NOT NULL`がないため，図では計画から実験への参照も任意として示す．

　`owner_condition.span_id`，`owner_reaction.span_id`，`judgement.span_id`は，対象のIDを保持する文字列であり，`span`への外部キーではない．現在の提案方式では`owner_plan.target_unit = mention`とし，言及IDを保持する．この関係は計画とsnapshotを読む処理で確認する．汎用の反応は文を対象とする．

　A1の主評価では`owner_plan.conditions`を空（`{}`）にし，使用条件を尋ねない．このとき`owner_condition`の行は作らず，`owner_session.grp`も割り付けない．投稿済みレビューの言及の判定は`posted_judgment`に，対象の言及（`mention_id`）・抽出元のレビュー（`document_id`）・採点者・判定（same，different，undecidable）として追記する．協議後の判定は採点者を`consensus`とする．表は商品の素材に属し，計画には属さない．

　受付の締め切りは `recruitment_close` に，実験（`experiment_id`）と参加者の種類（owner，judge．研究2では buyer，answer）ごとに一行だけ追記する．締め切った後は招待とセッションを作らない（D54）．

　[データモデルの入口](data-model.md#overview)に戻る．

<a id="study2"></a>

## 研究2のER図

　図とデータモデルは現在の試作の実装を示す．研究2の参加者内比較（`design = within`）と研究1のA1の計画では使用経験者に使用条件を質問しないが，参加者間の旧設計（`between`）と研究1の条件別の旧評価案の計画には条件の入力が残っている．確定した設計（D59〜D73）との差は[研究本文の6章](../../research.md)の表12・表13と[見直しの計画のS10](../../management/rebuild-plan.md)に示し，改修するまでは図を採用した設計として扱わない．

　現行の[db.py](../../../study/src/review_study/core/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

```mermaid
erDiagram
  experiment {
    string id PK
  }
  trial_plan {
    string experiment_id PK,FK
  }
  arm {
    string id PK
    string experiment_id FK
  }
  product_slot {
    string id PK
    string experiment_id FK
    string material_id FK
    string item_set_id FK
    string scenario_id FK
    string snapshot_id FK
    string digest_id FK
  }
  trial_invite {
    string id PK
    string experiment_id FK
    string arm_id FK
    string grp
    string conditions
  }
  trial_session {
    string id PK
    string invite_id FK
    string experiment_id FK
    string arm_id FK
    string grp
    string conditions
  }
  answer_frame {
    string id PK
    string experiment_id FK
    string invite_id FK
    int phase
    string need_id FK
  }
  score {
    string id PK
    string experiment_id FK
    string coder
    string unit
    string unit_id
    string need_id FK
    string level
  }
  trial_record {
    string id PK
    string session_id FK
    int phase
    string item_id FK
    string span_id FK
    string mention_id FK
  }
  request {
    string id PK
    string session_id FK
    int phase
    string record_id FK
    string origin
  }
  answer_invite {
    string id PK
    string experiment_id FK
  }
  answer_session {
    string id PK
    string invite_id FK
    string experiment_id FK
    string conditions
  }
  answer_assignment {
    string session_id PK,FK
    int ord PK
    string request_id FK
  }
  answer {
    string id PK
    string session_id FK
    string request_id FK
    string gate
    string conditions
  }
  experiment |o--o| trial_plan : "experiment_id"
  experiment ||--o{ arm : "experiment_id"
  experiment ||--o{ product_slot : "experiment_id"
  arm ||--o{ trial_invite : "arm_id"
  experiment ||--o{ trial_invite : "experiment_id"
  arm ||--o{ trial_session : "arm_id"
  experiment ||--o{ trial_session : "experiment_id"
  trial_invite ||--o{ trial_session : "invite_id"
  trial_session ||--o{ trial_record : "session_id"
  trial_record ||--o{ request : "record_id"
  trial_session ||--o{ request : "session_id"
  experiment ||--o{ answer_invite : "experiment_id"
  experiment ||--o{ answer_session : "experiment_id"
  answer_invite ||--o{ answer_session : "invite_id"
  request ||--o{ answer_assignment : "request_id"
  answer_session ||--o{ answer_assignment : "session_id"
  request ||--o{ answer : "request_id"
  answer_session ||--o{ answer : "session_id"
  trial_invite ||--o{ answer_frame : "invite_id"
  experiment ||--o{ answer_frame : "experiment_id"
  experiment ||--o{ score : "experiment_id"
```

図1　研究2のER図

　別の図にある表への参照を表1に示す．

表1　図の外の表への参照

| 表 | 外部キー | 参照先 |
| --- | --- | --- |
| `product_slot` | `digest_id` | `review_digest` |
| `product_slot` | `snapshot_id` | `snapshot` |
| `product_slot` | `scenario_id` | `scenario` |
| `product_slot` | `item_set_id` | `item_set` |
| `product_slot` | `material_id` | `material` |
| `trial_record` | `mention_id` | `mention` |
| `trial_record` | `span_id` | `span` |
| `trial_record` | `item_id` | `item` |
| `answer_frame` | `need_id` | `scenario_need` |
| `score` | `need_id` | `scenario_need` |

　`trial_plan.experiment_id`は単独の主キーなので，一つの実験を参照する計画は最大一件となる．SQLiteの定義には`NOT NULL`がないため，図では計画から実験への参照も任意として示す．

　`request`は同じ記録について履歴を追記し，最後の状態を使用する．現在の試作では，同じ言及の詳細を入れ直すと新しい記録になり，一つの言及に一つの記録しか持てない．採用した設計では，一つの指定箇所の最初の生成を残し，同じ言及に複数の質問内容を置く（D68．S10.3）．`answer_assignment`の主キーはセッションIDと順序を併せた複合キーであり，セッション内の質問も重複を禁止する．一つの質問に一人を割り付ける規則は，この外部キーだけでは保証されず，`answer.py`の割り付け処理で管理する．

　二群の参加者内比較では，`trial_invite`と`trial_session`の`grp`（g1かg2）と`conditions`（前半・後半の条件のJSON配列）で相ごとの条件を表す．`arm_id`と`method`は前半の画面の方式である．`answer_frame`は第一の群の招待ごとに生成の前に抽出した回答枠である．`score.unit_id`は質問文の識別子（`scoring.question_id`）か`answer.id`であり，外部キーではない．現在の試作では，枠と質問・回答の対応は採点から`scoring.py`で導き，表には保存しない．採用した設計では，回答の前にトピックの単位で対応づけを記録する（D64，D68．S10.4）．

　[データモデルの入口](data-model.md#overview)に戻る．

### 原文・トピック・質問・回答の参照関係

　質問は`request.record_id`から元の`trial_record`を参照する．原文のある記述への入力は`mention_id`から言及と原文をたどり，未掲載のトピックへの入力は記録のトピック情報とセッションの商品を参照する．回答は`answer.request_id`から実際に提示した質問を参照する．未確認と確認後の履歴を混ぜず，最終状態を使用する．現在の試作では，確認しないまま確定した依頼の先頭の候補（`origin = unconfirmed`）も最終状態として割り付けに使う．採用した設計では，確認していない候補は送らない（D65．S10.2）．

　この保存関係があることと，購入検討者が質問・回答を元の記述やトピックとともに閲覧できる機能があることは別である．後者は現在の提案であり，試作の実装済み機能としては扱わない．

　受付の締め切りは `recruitment_close` に，購入検討者（buyer）と使用経験者（answer）ごとに一行だけ追記する．締め切った後は招待とセッションを作らず，研究者の画面は締め切るまで条件の比較を表示しない（D54）．
