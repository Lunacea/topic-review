# 実験システムのデータモデル

更新日：2026-11-12

<a id="overview"></a>

　SQLiteのスキーマ版は21である．全列・外部キー・制約は[`core/schema.sql`](../../study/src/review_study/core/schema.sql)，移行は[`core/db.py`](../../study/src/review_study/core/db.py)を参照する．この文書では，現行の手順で使う表のまとまりを示す．以前の版14の図は[アーカイブ](../archive/s10-before-review-2026-11-12/data-model.md)に保存した．

<a id="materials"></a>

## 素材と計画

| 主な表 | 保存する内容 |
| --- | --- |
| `material`・`document`・`span` | 商品，レビュー，原文の区間 |
| `mention`・`mention_range`・`absent_topic` | 商品属性に関する言及と周辺の文脈，記述のない商品属性 |
| `review_digest`・`condition_vocab` | 要約とトピック，入力に使う語彙 |
| `scenario`・`scenario_need` | 購入検討者の状況，知りたい情報，必須情報の定義 |
| `snapshot`・`trial_plan`・`product_slot` | 提示内容の固定，研究2の方式・商品・シナリオ・設定 |
| `experiment`・`recruitment_close` | 実験のまとまりと募集を閉じた時刻 |

<a id="study1"></a>

## 研究1と使用経験者の参加

| 主な表 | 保存する内容 |
| --- | --- |
| `mention_choice` | 記述箇所の採否，選定理由，内容と反対の内容を表す文 |
| `owner_plan`・`owner_invite`・`owner_session` | 提示内容，招待，商品ごとのセッションと文の表示順 |
| `participation_invite`・`participation` | 両商品・両研究をまとめる招待，実施順序と一回の参加 |
| `owner_profile`・`owner_reaction`・`owner_event` | 使用経験と参加者の記録，記述箇所への選択，表示・操作の時刻 |
| `posted_pass` | 投稿済みレビューの2回の判定と食い違いの決め直し |

　`participation_id`で両商品の回答と研究2への回答を同じ人の記録として扱う．単独の招待ではセッションを一人とする．集計は採用した記述箇所の，最後に保存された選択を使う．`posted_judgment`や`judge_*`は旧設計の記録を読むために残す．

<a id="study2"></a>

## 研究2

| 主な表 | 保存する内容 |
| --- | --- |
| `trial_invite`・`trial_session` | 方式と商品の順序，購入検討者の招待と進行 |
| `answer_frame` | 招待時に登録する知りたい情報（各課題の全件） |
| `trial_record`・`request`・`trial_event` | 反応，候補と確定した質問，課題表示・終了・生成待ち等の時刻 |
| `frame_mapping` | 方式を伏せた質問と商品属性の2回の対応づけと決め直し |
| `question_presentation` | 使用経験者に示す前の確認，元の文と提示用の文，確認した時刻 |
| `answer_invite`・`answer_session`・`answer_assignment` | 質問への回答の招待・セッション・固定した割り付けと順序 |
| `answer`・`answer_decline`・`answer_event` | 回答，回答できない／辞退の区別，質問表示から保存までの時間 |
| `need_rubric`・`rubric_freeze` | 必須情報と採点例，採点前に固定した時刻 |
| `answer_judgment`・`question_adequacy` | 回答の2回の採点，対応づけと区別した質問の適切さの判定 |
| `answer_presentation` | 本人評価に回答を示す前の確認，元の文と提示用の文，示さない判断 |
| `buyer_survey`・`buyer_feedback`・`buyer_feedback_event` | 回答収集後の本人評価，提示と回収の件数・時刻 |
| `regeneration`・`regeneration_judgment` | 指定情報あり／なしで生成し直す補助分析と判定 |
| `llm_run` | モデル，指示文の版，入出力，失敗，待ち時間 |

　元の質問，提示用の文，分析用に個人情報を除いた文は区別する．分析は履歴の行数を数えず，最後の反応・確定した質問・最終判定から回答枠ごとの状態を導く．未完了，質問なし，回答できない，辞退，手続きの漏れ，採点待ちを混ぜない．

## 撤回と書き出し

　反応や判定の履歴は追記で保存する．`withdrawal`は対象の種類・ID・時刻・理由の区分を記録し，現在の分析・割り付け・アンケート・分析用の書き出しからその参加者を除く．連結した参加の撤回は未開始の子の招待にも及ぶ．`consent`は，画面で同意を得る設定（`STUDY_CONSENT=screen`）のときだけ，対象（購入検討者のセッション，連結した参加，予備調査のセッション）・説明文の版・時刻を記録する．紙で同意を得る既定の設定では記録しない．元DBの物理削除とサーバのログ削除はアプリ外の保存・削除手順による．

　予備調査（8.3）は `prestudy_*` の表に記録する．`prestudy_need` は書き出された知りたいことで，取り消しと見ていたレビュー要素の選び直しは列を書き換え，経過を `prestudy_event` に残す．`prestudy_check` は聞き取りと表14の確認で，追記だけを許し，最後の行を現在の内容とする．

　`study export --analysis`は撤回を除外し，未確認の自由記述を空にする．イベントは許可した構造の項目だけを残す．候補・ログ等の原記録を含む全件の書き出しとは用途が異なる．分析用のCSVを作る前に確認・置換する作業は必要であり，未確認を「個人情報なし」と扱わない．
