# 研究1のER図

更新日：2026-10-05

　図とデータモデルは現行試作の実装を示している．現在の提案では使用条件の説明を任意としているが，試作の研究1と研究2の回答者画面には最初の条件入力が残っている．提案どおりに改修済みとは扱わない．差は[実装状態](implementation-status.md)に記載している．

　現行の[db.py](../../study/src/review_study/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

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

　[データモデルの入口](data-model.md)に戻る．
