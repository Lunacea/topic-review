# 研究ごとのデータの流れ

更新日：2026-10-05

　図とデータモデルは現行試作の実装を示している．現在の提案では使用条件の説明を任意としているが，試作の研究1と研究2の回答者画面には最初の条件入力が残っている．提案どおりに改修済みとは扱わない．差は[実装状態](implementation-status.md)に記載している．

　実験の段階と，データベースに記録する情報を対応づける．ER図は[データモデル](data-model.md)，処理の条件分岐は[処理フロー](processing-flow.md)にある．

<a id="section-2"></a>

## 研究2のデータの流れ

　研究2の三段階と，各段階で使用する表を図1に示します．

```mermaid
flowchart LR
  M["素材<br/>material，document，span<br/>mention，absent_topic，condition_vocab<br/>review_digest，scenario"] --> PL["計画<br/>trial_plan，product_slot<br/>snapshot（画面の固定）"]
  PL --> S1["第一段階：購入検討者（/p）<br/>trial_session，trial_record，trial_event"]
  S1 --> RQ["質問<br/>request<br/>（推定の候補，確認，実際に使用した方式）"]
  RQ --> AS["割り付け<br/>answer_assignment<br/>（開始時に固定．一つの質問に一人）"]
  AS --> S2["第二段階：使用経験者（/a）<br/>answer_session，answer，answer_event"]
  S2 --> CSV["エクスポート<br/>requests.csv，answers.csv，<br/>参加者ごとの集計"]
  CSV --> S3["第三段階：採点<br/>予備調査ではエクスポートした表で行う"]
```

<a id="figure-1"></a>

図1　研究2のデータの流れ

<a id="section-3"></a>

## 研究1のデータの流れ

　研究1の二段階と，各段階で使用する表を図2に示します．

```mermaid
flowchart LR
  M["素材<br/>material，document，span"] --> OP["第一段階の計画<br/>owner_plan，owner_invite<br/>（提示するレビューと使用条件の選択肢を固定）"]
  OP --> O1["第一段階：使用経験者（/o）<br/>owner_condition，owner_reaction，<br/>owner_answer，owner_event<br/>（表示群と基準群に割り付け）"]
  O1 --> JP["第二段階の計画<br/>judge_plan，judge_invite<br/>（表示群の集計と基準群の回答を固定）"]
  JP --> J2["第二段階：購入検討者（/j）<br/>judgement，judge_event<br/>（表示 D1〜D3 のいずれか）"]
  J2 --> SM["集計<br/>study judge summary，CSV"]
```

<a id="figure-2"></a>

図2　研究1のデータの流れ
