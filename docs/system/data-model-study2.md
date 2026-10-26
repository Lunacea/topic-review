# 研究2のER図

更新日：2026-10-05

　図とデータモデルは現行試作の実装を示している．現在の提案では使用条件の説明を任意としているが，試作の研究1と研究2の回答者画面には最初の条件入力が残っている．提案どおりに改修済みとは扱わない．差は[実装状態](implementation-status.md)に記載している．

　現行の[db.py](../../study/src/review_study/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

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

　`request`は同じ記録について履歴を追記し，最後の状態を使用する．`answer_assignment`の主キーはセッションIDと順序を併せた複合キーであり，セッション内の質問も重複を禁止する．一つの質問に一人を割り付ける規則は，この外部キーだけでは保証されず，`answer.py`の割り付け処理で管理する．

　二群の参加者内比較では，`trial_invite`と`trial_session`の`grp`（g1かg2）と`conditions`（前半・後半の条件のJSON配列）で相ごとの条件を表す．`arm_id`と`method`は前半の画面の方式である．`answer_frame`は第一の群の招待ごとに生成の前に抽出した回答枠である．`score.unit_id`は質問文の識別子（`scoring.question_id`）か`answer.id`であり，外部キーではない．枠と質問・回答の対応は採点から`scoring.py`で導き，表には保存しない．

　[データモデルの入口](data-model.md)に戻る．

## 原文・トピック・質問・回答の参照関係

　質問は`request.record_id`から元の`trial_record`を参照する．原文のある記述への入力は`mention_id`から言及と原文をたどり，未掲載のトピックへの入力は記録のトピック情報とセッションの商品を参照する．回答は`answer.request_id`から実際に提示した質問を参照する．未確認と確認後の履歴を混ぜず，最終状態を使用する．

　この保存関係があることと，購入検討者が質問・回答を元の記述やトピックとともに閲覧できる機能があることは別である．後者は現在の提案であり，試作の実装済み機能としては扱わない．

　受付の締め切りは `recruitment_close` に，購入検討者（buyer）と使用経験者（answer）ごとに一行だけ追記する．締め切った後は招待とセッションを作らず，研究者の画面は締め切るまで条件の比較を表示しない（D54）．
