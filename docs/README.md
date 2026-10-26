# 研究文書の入口

更新日：2026-10-26

　研究文書は，研究全体，各研究，システム，文献，進行管理に分けて配置する．一本化した詳細資料は[研究概要](research/outline.md)であり，背景から提案手法・評価までを論文形式で説明する．見直し中の各節の確定状況は[見直しの計画](management/rebuild-plan.md)で確認する．[研究の要約](research/core-logic-summary.md)，[論理構造図](research/core-logic-diagram.md)，[コアロジック](research/core-logic.md)等は，確定した内容を反映する要約や説明として参照する．

| 分類 | 入口 | 主な内容 |
| --- | --- | --- |
| 共通 | [記述ルール](writing-rules.md)，[用語](glossary.md) | 表記，構成，根拠の扱い，共通の定義 |
| 研究全体 | [全体概要](research/overview.md) | 研究のゴール（閲覧者と投稿者の好循環）と今回の範囲，社会的・技術的背景と意義，問題，目的，研究1〜3の位置づけと主張の範囲 |
| 統合した詳細資料 | [研究概要：研究1・研究2と全体構想](research/outline.md) | 背景，既存システムと問題点，関連研究，残された課題，提案手法，実装，評価実験を論文形式で詳述する本文．長い説明は補足資料を参照する |
| 見直しの計画 | [研究内容の見直しの計画](management/rebuild-plan.md) | 背景から一節ずつ見直すステップ（S1〜S11）と進め方，暫定の判断（D55〜D58） |
| 疑問の予備調査 | [疑問の予備調査](research/needs-pilot.md) | 本実験の前に購入検討者の疑問を集め，答えの所在・起点・表現を分類して研究の焦点を判断する（D56） |
| 関係者と課題 | [既存のレビューシステムの関係者と課題](research/stakeholders.md) | 購入検討者（比較・確認），レビューを書いた・書いていない使用経験者，販売者，運営者ごとの使われ方と課題，原因と本研究の対応 |
| 要約と図 | [要約版](research/core-logic-summary.md)，[論理構造図](research/core-logic-diagram.md) | 研究の論理と機能の情報の流れを分けて図示．原文・反応・質問・回答の参照先を明示 |
| 平易な説明 | [課題から提案手法まで](research/core-logic.md)，[設計の根拠](research/design-rationale.md) | 研究のゴールと今回の範囲，背景と先行研究，着目する課題，診断した状態と表示・補足，ゴールと評価の対応．既存研究から継承した要素と設計判断は設計の根拠に分離 |
| 論理と根拠 | [主張と根拠](research/claims.md)，[全体の仮説](research/hypotheses.md) | 各命題の根拠，[主張・機能・共通部分・比較の対応](research/design-rationale.md#claim-function-comparison)，未検証の部分 |
| 提案手法 | [共通の手法](research/method.md)，[反応の根拠](research/reaction-evidence.md) | 原文への直接回答と指定情報を用いる質問生成．共通基盤と今回追加しない機能を区別する |
| 共通の探索 | [規則の定義](research/identification-method.md)，[探索分析](research/identification-evaluation.md) | 関心と報告の重なりを既存の記録で整理する．主要な検証や本実験の開始条件にしない |
| 研究1 | [概要](study1/overview.md) | 原文への直接回答と言及の集計を比較するA1が中心．A2・A3の表示と追加関心は補助的な探索 |
| 研究2 | [概要](study2/overview.md) | H2は同じ操作・確認・モデルで指定情報の利用だけを比較する．別の群で自由記述との時間と実際の回答内容を確認する |
| 研究3（修了後の展望） | [構想](study3/overview.md)，[参加の動機](study3/motivation.md) | 投稿者への「まだ分からないこと」の提示，補完的な投稿，自発的な参加と継続．修士課程の期間では実施しない |
| システム | [構成図](system/architecture.md)，[ER図](system/data-model.md) | 現行試作の構成，データモデルと制約．提案との差を明示 |
| 処理 | [処理フロー](system/processing-flow.md)，[回答・判断のフロー](system/answer-flow.md) | 準備，記録，候補，割り付け，回答，集計 |
| 実装の状態 | [実装の確認](system/implementation-status.md)，[操作方法](../study/README.md) | 研究計画と試作の対応，実装済み・未実装の部分 |
| 文献 | [文献の入口](literature/README.md)，[一覧](literature/index.md)，[本文確認の優先順位](literature/review/reading-priorities.md) | 書誌，109件の詳細ノート，確認範囲，採用判断，次に確認する箇所 |
| 関連研究 | [構造](literature/related-work/README.md)，[文献との対応](literature/related-work/research-connections.md) | 文献の役割による階層，[情報の流れ](literature/related-work/information-flow.md)，目的別の比較，[構造の点検記録](literature/history/structure-review-2026-10-06.md) |
| 計画と作業 | [研究計画](management/plan.md)，[タスク](management/tasks.md) | 進め方，実験の開始条件，作業と完了条件 |
| 未決と決定 | [確認事項](management/open-questions.md)，[共通評価の設定](management/identification-questions.md)，[決定記録](management/decisions.md) | 答えを決める質問，確認の手順，残す記録，決定した理由 |
| データと倫理 | [利用計画](management/data-and-ethics.md) | 素材の利用条件，同意，参加者データ，倫理審査 |
| 発表・投稿 | [投稿計画](management/submissions.md)，[投稿前の確認](management/publication-checks.md) | 候補の調査記録，公式情報の再確認，原稿の完成条件 |
| 履歴 | [文書再構成の履歴](archive/reorganization-2026-10-05/README.md)，[以前の設計](archive/superseded-2026-10/README.md) | 当時の設計，引用番号，点検の記録 |

　背景の知見，設計上の推論，未検証の主張を区別する．現在は[主張・機能・比較の対応](research/design-rationale.md#claim-function-comparison)に沿って，研究1の情報源の比較と研究2の指定情報の利用を中心にする．2商品・二群の参加者内比較は維持し，第二の群の操作と確認を共通化した．研究1の完了は研究2の開始条件にしない．自動の不足判定・状態別の質問と相手選択・外部データの網羅率は必須から外し，共通の探索と投稿の構想は分ける．[D45〜D49](management/decisions.md)に理由を記録した．設計の更新は実装や実験の完了を意味しない．

　発展の起点となる先行研究の掲載版は[IPSJ-CN26127007.pdf](prior-work/IPSJ-CN26127007.pdf)に保存している．要約と本研究への位置づけは[文献ノートE01](literature/notes/E01.md)にある．

　研究内容の見直しは[研究概要](research/outline.md)の各節を基準に進め，確定後に関連文書へ反映する．未改訂の節や他文書には見直し前の説明が残るため，確定状況を見直しの計画と照合する．[評価計画の位置づけ](research/evaluation-status.md)では，設計・条件別の旧案・試作の差を整理している．

　詳しい内容は上表の各文書で管理する．原稿は投稿用の表記と引用番号を持つため，研究ノートの複製として更新するのではなく，各研究の現在の設計に基づいて改稿する．
