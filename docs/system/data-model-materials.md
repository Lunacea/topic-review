# 素材と言及のER図

更新日：2026-10-05

　現行の[db.py](../../study/src/review_study/db.py)（スキーマ版14）の定義を基に，主な表とキーを図1に示す．列は関係を理解するためのものを抜粋した．図の関係はSQLiteに定義された外部キーであり，任意の参照は0または1とする．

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

　[データモデルの入口](data-model.md)に戻る．
