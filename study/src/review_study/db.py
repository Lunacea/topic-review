"""SQLiteの接続とスキーマ.

方針は二つある．

一つは追記のみで記録することである．状態が変わる対象（質問項目の公開，
購入検討者の要求，セッションの進行）は，行を書き換えずに出来事を追加し，
現在の状態は最後の行から導く．こうすると，実験中に何が起きたかを後から
復元できる．

もう一つは，実験に使った素材と判定を書き換えられなくすることである．
原文・区間・質問項目・AI判定・人手参照判定・snapshotには，更新と削除を
禁じるトリガーを置く．参加者が見た内容と，後で集計する内容が食い違う
ことを防ぐ．
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = "20"

# 書き換えを禁じる表．実験の記録そのものであり，訂正は新しい行の追加で表す．
FROZEN_TABLES = (
    "material",
    "document",
    "span",
    "item_set",
    "aspect",
    "item",
    "item_publication",
    "assessment",
    "assessment_element",
    "reference_judgment",
    "item_rating",
    "llm_run",
    "snapshot",
    "demand_event",
    "reaction_event",
    "supplement",
    "event",
    "review_digest",
    "scenario",
    "scenario_need",
    "trial_plan",
    "product_slot",
    "trial_invite",
    "trial_record",
    "trial_event",
    "trial_rating",
    "recall_item",
    "trial_answer",
    "interpretation",
    "coding",
    "coding_extra",
    "interview_note",
    "owner_plan",
    "owner_invite",
    "owner_condition",
    "owner_reaction",
    "owner_note",
    "owner_event",
    "owner_answer",
    "judge_plan",
    "judge_invite",
    "judgement",
    "judge_event",
    "mention",
    "mention_range",
    "absent_topic",
    "condition_vocab",
    "request",
    "answer_invite",
    "answer_assignment",
    "answer",
    "answer_event",
    "answer_frame",
    "score",
    "posted_judgment",
    "recruitment_close",
    "mention_choice",
    "owner_profile",
    "participation_invite",
    "answer_decline",
    "frame_mapping",
    "posted_pass",
    "need_rubric",
    "rubric_freeze",
    "answer_judgment",
    "question_adequacy",
    "buyer_survey",
    "buyer_feedback",
    "buyer_feedback_event",
    "regeneration",
    "regeneration_judgment",
    "question_presentation",
    "withdrawal",
)

REQUEST_INPUTS = ("free_text", "reactions", "items")
"""旧実験基盤の入力方法．現在の研究2は trial.METHODS を使う.

- `free_text`  自由記述だけ
- `reactions`  レビューを文単位に分け，各文に選択式の反応を付ける（先行研究の方式）
- `items`      側面ごとに整理した質問項目から選ぶ（以前の提案）

以前は「入力方法」と「対象の単位」を別の設定にしていたが，対象の単位は
入力方法から決まるうえ，画面が読んでいなかった．一つにまとめてある．
"""

EVIDENCE_ACCESS = ("off", "second_stage", "always")
"""根拠の案内をいつ見せるか．実験2の二段階化のための設定.

- `off`          見せない。表明そのものだけを比べる第一段階に使う
- `second_stage` 第一段階を確定したあとだけ見せる
- `always`       いつでも見せる

以前は常に見せていた。A条件だけが根拠へ移動できるため，表明のしやすさと，
途中で疑問が解けた効果が混ざっていた。
"""

REQUEST_INPUT_LABELS_JA = {
    "free_text": "自由記述のみ",
    "reactions": "文単位の反応（先行研究）",
    "items": "質問項目から選ぶ（提案）",
}

ELEMENT_STATES = ("supported", "conditional", "contradicted", "absent", "unverified")

# 同じ要素について複数のまとまりから判定が返ったとき，どれを採るか．
# 食い違いは根拠の有無より優先する．見つかったことは，見つからなかったことより優先する．
ELEMENT_PRECEDENCE = {"contradicted": 4, "supported": 3, "conditional": 2, "absent": 1, "unverified": 0}


def derive_status(states: list[str]) -> str:
    """要素の状態から，質問項目全体の状態を導く.

    モデルに項目全体の可否を答えさせない。導出にすることで，要素が欠けて
    いるのに「全部回答できる」になる経路をなくす。
    """
    if not states:
        return "undetermined"
    if "unverified" in states or "contradicted" in states:
        return "undetermined"
    if all(state == "supported" for state in states):
        return "answerable"
    if any(state in ("supported", "conditional") for state in states):
        return "partial"
    return "not_found"


STATUSES = ("answerable", "partial", "not_found", "undetermined")
"""回答可能性．全部回答可能／一部回答可能／回答を確認できない／判定不能.

`not_found` は「対象の資料のなかに回答を確認できなかった」という意味であり，
世の中に答えが存在しないという意味ではない．処理が終わらなかった場合は
`undetermined` を使い，`not_found` に混ぜない．
"""

STATUS_LABELS_JA = {
    "answerable": "全部回答できる",
    "partial": "一部しか回答できない",
    "not_found": "回答を確認できない",
    "undetermined": "判定できない",
}

ATTRIBUTE_LABELS_JA = {
    "search": "探索属性（仕様や商品説明で確かめられる）",
    "experience": "経験属性（使ってみないと分からない）",
    "unknown": "分類できない",
}

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS schema_meta (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- 一製品分の素材．取り込んだ時点で固定する．
CREATE TABLE IF NOT EXISTS material (
  id          TEXT PRIMARY KEY,
  product_id  TEXT NOT NULL,
  version     INTEGER NOT NULL,
  name        TEXT NOT NULL,
  category    TEXT NOT NULL,
  spec_text   TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  source      TEXT NOT NULL DEFAULT '',
  edited      INTEGER NOT NULL DEFAULT 0,
  note        TEXT NOT NULL DEFAULT '',
  checksum    TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  UNIQUE (product_id, version)
);

-- 原文．商品説明・レビュー・使用経験者の投稿を同じ形で持つ．
CREATE TABLE IF NOT EXISTS document (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  kind        TEXT NOT NULL CHECK (kind IN ('product_info','review','supplement')),
  external_id TEXT NOT NULL DEFAULT '',
  source      TEXT NOT NULL DEFAULT '',
  author_kind TEXT NOT NULL DEFAULT '',
  rating      INTEGER,
  posted_at   TEXT,
  scope       TEXT NOT NULL DEFAULT '',
  ord         INTEGER NOT NULL DEFAULT 0,
  text        TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS document_material ON document(material_id, scope, kind);

-- 原文の区間．位置はUnicodeコードポイント単位で，終了位置は含まない．
CREATE TABLE IF NOT EXISTS span (
  id          TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES document(id),
  ord         INTEGER NOT NULL,
  start       INTEGER NOT NULL,
  end         INTEGER NOT NULL,
  text        TEXT NOT NULL,
  UNIQUE (document_id, ord)
);

CREATE TABLE IF NOT EXISTS span_vector (
  span_id TEXT NOT NULL REFERENCES span(id),
  model   TEXT NOT NULL,
  dim     INTEGER NOT NULL,
  vec     BLOB NOT NULL,
  PRIMARY KEY (span_id, model)
);

-- 質問項目の生成単位．origin が実験1の比較条件にあたる．
CREATE TABLE IF NOT EXISTS item_set (
  id             TEXT PRIMARY KEY,
  material_id    TEXT NOT NULL REFERENCES material(id),
  origin         TEXT NOT NULL CHECK (origin IN ('product_info','review_derived','both')),
  label          TEXT NOT NULL DEFAULT '',
  model          TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '',
  params         TEXT NOT NULL DEFAULT '{{}}',
  input_hash     TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aspect (
  id          TEXT PRIMARY KEY,
  item_set_id TEXT NOT NULL REFERENCES item_set(id),
  ord         INTEGER NOT NULL,
  name        TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT ''
);

-- 質問項目．回答できるかどうかを判定できる最小の単位．
CREATE TABLE IF NOT EXISTS item (
  id                TEXT PRIMARY KEY,
  item_set_id       TEXT NOT NULL REFERENCES item_set(id),
  aspect_id         TEXT NOT NULL REFERENCES aspect(id),
  ord               INTEGER NOT NULL,
  text              TEXT NOT NULL,
  required_elements TEXT NOT NULL DEFAULT '[]',
  attribute_type    TEXT NOT NULL CHECK (attribute_type IN ('search','experience','unknown')),
  rationale         TEXT NOT NULL DEFAULT '',
  source_spans      TEXT NOT NULL DEFAULT '[]',
  flags             TEXT NOT NULL DEFAULT '[]',
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS item_set_idx ON item(item_set_id);

-- 公開・非公開は行の追加で表す．最後の行が現在の状態になる．
CREATE TABLE IF NOT EXISTS item_publication (
  id         TEXT PRIMARY KEY,
  item_id    TEXT NOT NULL REFERENCES item(id),
  published  INTEGER NOT NULL,
  actor      TEXT NOT NULL DEFAULT '',
  note       TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- 判定の対象となる原文の集合．投稿が加わるたびに revision を進める．
CREATE TABLE IF NOT EXISTS corpus (
  key         TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  revision    INTEGER NOT NULL DEFAULT 1,
  updated_at  TEXT NOT NULL
);

-- 自動判定の結果．
CREATE TABLE IF NOT EXISTS assessment (
  id              TEXT PRIMARY KEY,
  item_id         TEXT NOT NULL REFERENCES item(id),
  corpus_key      TEXT NOT NULL,
  corpus_revision INTEGER NOT NULL,
  status          TEXT NOT NULL CHECK (status IN {STATUSES!r}),
  evidence        TEXT NOT NULL DEFAULT '[]',
  missing         TEXT NOT NULL DEFAULT '[]',
  conflicts       TEXT NOT NULL DEFAULT '[]',
  explanation     TEXT NOT NULL DEFAULT '',
  coverage        TEXT NOT NULL DEFAULT '{{}}',
  evidence_source TEXT NOT NULL DEFAULT '',
  run_ids         TEXT NOT NULL DEFAULT '[]',
  failure         TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS assessment_item ON assessment(item_id, corpus_key, corpus_revision);

-- 要素ごとの判定．項目全体の状態はここから導く．
CREATE TABLE IF NOT EXISTS assessment_element (
  id            TEXT PRIMARY KEY,
  assessment_id TEXT NOT NULL REFERENCES assessment(id),
  ord           INTEGER NOT NULL,
  element_key   TEXT NOT NULL,
  element_text  TEXT NOT NULL,
  evidence_type TEXT NOT NULL CHECK (evidence_type IN ('instance','conditional','general')),
  state         TEXT NOT NULL CHECK (state IN ('supported','conditional','contradicted','absent','unverified')),
  evidence      TEXT NOT NULL DEFAULT '[]',
  note          TEXT NOT NULL DEFAULT '',
  UNIQUE (assessment_id, element_key)
);
CREATE INDEX IF NOT EXISTS assessment_element_idx ON assessment_element(assessment_id);

-- 人手による参照判定．自動判定を伏せた画面で入力する．
CREATE TABLE IF NOT EXISTS reference_judgment (
  id              TEXT PRIMARY KEY,
  item_id         TEXT NOT NULL REFERENCES item(id),
  corpus_key      TEXT NOT NULL,
  corpus_revision INTEGER NOT NULL,
  judge           TEXT NOT NULL,
  status          TEXT NOT NULL CHECK (status IN {STATUSES!r}),
  evidence        TEXT NOT NULL DEFAULT '[]',
  missing         TEXT NOT NULL DEFAULT '[]',
  note            TEXT NOT NULL DEFAULT '',
  duration_ms     INTEGER,
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reference_item ON reference_judgment(item_id, judge);

-- 実験1のための人手評定．出所を伏せた質問項目に対して付ける．
CREATE TABLE IF NOT EXISTS item_rating (
  id             TEXT PRIMARY KEY,
  item_id        TEXT NOT NULL REFERENCES item(id),
  judge          TEXT NOT NULL,
  attribute_type TEXT NOT NULL CHECK (attribute_type IN ('search','experience','unclear')),
  answerable     TEXT NOT NULL CHECK (answerable IN ('yes','partial','no','unsure')),
  relevance      INTEGER NOT NULL CHECK (relevance BETWEEN 1 AND 5),
  grounded       INTEGER NOT NULL DEFAULT 1,
  note           TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS item_rating_item ON item_rating(item_id, judge);

-- モデル呼び出しの記録．入力の取り違えを避けるため入力ハッシュを残す．endpoint は接続先（方式://名前:ポート．
-- 利用者名とパスワードは含めない．offline は接続しない仮の生成．空は版19までの行）．許可していない接続先には
-- 送らず，valid = 0 と理由（error）だけを残す．
CREATE TABLE IF NOT EXISTS llm_run (
  id                TEXT PRIMARY KEY,
  kind              TEXT NOT NULL,
  provider          TEXT NOT NULL DEFAULT '',
  model             TEXT NOT NULL DEFAULT '',
  endpoint          TEXT NOT NULL DEFAULT '',
  model_digest      TEXT NOT NULL DEFAULT '',
  prompt_version    TEXT NOT NULL DEFAULT '',
  schema_version    TEXT NOT NULL DEFAULT '',
  input_hash        TEXT NOT NULL,
  params            TEXT NOT NULL DEFAULT '{{}}',
  output            TEXT,
  valid             INTEGER NOT NULL DEFAULT 0,
  error             TEXT NOT NULL DEFAULT '',
  duration_ms       INTEGER NOT NULL DEFAULT 0,
  prompt_tokens     INTEGER,
  completion_tokens INTEGER,
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS llm_run_cache
  ON llm_run(kind, model, prompt_version, schema_version, input_hash, valid);

CREATE TABLE IF NOT EXISTS experiment (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  note       TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

-- 表示条件．実験で切り替える設定をここに集める．
CREATE TABLE IF NOT EXISTS condition (
  id                TEXT PRIMARY KEY,
  experiment_id     TEXT NOT NULL REFERENCES experiment(id),
  name              TEXT NOT NULL,
  material_id       TEXT NOT NULL REFERENCES material(id),
  item_set_id       TEXT REFERENCES item_set(id),
  request_input     TEXT NOT NULL CHECK (request_input IN ('free_text','reactions','items')),
  request_view      TEXT NOT NULL CHECK (request_view IN ('list','unanswered')),
  show_missing      INTEGER NOT NULL DEFAULT 1,
  allow_free_text   INTEGER NOT NULL DEFAULT 0,
  evidence_access   TEXT NOT NULL DEFAULT 'second_stage'
                    CHECK (evidence_access IN ('off','second_stage','always')),
  reaction_set      TEXT NOT NULL CHECK (reaction_set IN ('common','role')),
  display           TEXT NOT NULL CHECK (display IN ('frozen','live')),
  resolve_ui        INTEGER NOT NULL DEFAULT 1,
  snapshot_id       TEXT REFERENCES snapshot(id),
  enabled           INTEGER NOT NULL DEFAULT 1,
  created_at        TEXT NOT NULL
);

-- 参加者が見た内容を固定したもの．
CREATE TABLE IF NOT EXISTS snapshot (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  material_id   TEXT NOT NULL REFERENCES material(id),
  label         TEXT NOT NULL DEFAULT '',
  payload       TEXT NOT NULL,
  checksum      TEXT NOT NULL,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invite (
  id            TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL UNIQUE,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  condition_id  TEXT NOT NULL REFERENCES condition(id),
  role          TEXT NOT NULL CHECK (role IN ('buyer','owner')),
  label         TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session (
  id            TEXT PRIMARY KEY,
  invite_id     TEXT NOT NULL REFERENCES invite(id),
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  condition_id  TEXT NOT NULL REFERENCES condition(id),
  role          TEXT NOT NULL CHECK (role IN ('buyer','owner')),
  snapshot_id   TEXT REFERENCES snapshot(id),
  started_at    TEXT NOT NULL,
  ended_at      TEXT
);

-- 購入検討者が知りたいと表明した記録．状態の変更は行の追加で表す．
CREATE TABLE IF NOT EXISTS demand_event (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES session(id),
  item_id    TEXT NOT NULL REFERENCES item(id),
  state      TEXT NOT NULL CHECK (state IN ('pending','resolved','withdrawn')),
  source     TEXT NOT NULL CHECK (source IN ('suggested','free_text')),
  free_text  TEXT NOT NULL DEFAULT '',
  stage      INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS demand_lookup ON demand_event(item_id, session_id);

CREATE TABLE IF NOT EXISTS reaction_event (
  id          TEXT PRIMARY KEY,
  session_id  TEXT NOT NULL REFERENCES session(id),
  role        TEXT NOT NULL,
  document_id TEXT REFERENCES document(id),
  span_id     TEXT REFERENCES span(id),
  aspect_id   TEXT REFERENCES aspect(id),
  kind        TEXT NOT NULL,
  detail      TEXT NOT NULL DEFAULT '',
  stage       INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplement (
  id              TEXT PRIMARY KEY,
  session_id      TEXT NOT NULL REFERENCES session(id),
  item_id         TEXT NOT NULL REFERENCES item(id),
  document_id     TEXT NOT NULL REFERENCES document(id),
  body            TEXT NOT NULL,
  conditions      TEXT NOT NULL DEFAULT '',
  -- どの対象集合の，どの版から現れる投稿かを保存する。集計で「その間の投稿」を
  -- 正しく絞れるようにするため。以前は item_id だけで数えており，別の条件・
  -- 別の参加者の投稿まで混ざっていた。
  corpus_key      TEXT NOT NULL DEFAULT '',
  corpus_revision INTEGER NOT NULL DEFAULT 0,
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS supplement_corpus ON supplement(corpus_key, corpus_revision);

CREATE TABLE IF NOT EXISTS event (
  id         TEXT PRIMARY KEY,
  session_id TEXT REFERENCES session(id),
  name       TEXT NOT NULL,
  target     TEXT NOT NULL DEFAULT '',
  payload    TEXT NOT NULL DEFAULT '{{}}',
  client_ms  INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_session ON event(session_id, created_at);

-- ===== 実験2：質問項目の選択と自由記述の比較 =====

-- レビューの要約と特徴．どの方式の商品ページにも同じものを出す（共通の土台）．
-- features は [{{key, name, sentiment, summary, span_ids}}]．origin は model（生成），
-- manual（研究者が書いたか直したもの），demo（デモ用）のどれか．
CREATE TABLE IF NOT EXISTS review_digest (
  id             TEXT PRIMARY KEY,
  material_id    TEXT NOT NULL REFERENCES material(id),
  origin         TEXT NOT NULL CHECK (origin IN ('model','manual','demo')),
  model          TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '',
  run_id         TEXT NOT NULL DEFAULT '',
  summary        TEXT NOT NULL,
  features       TEXT NOT NULL DEFAULT '[]',
  note           TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS review_digest_material ON review_digest(material_id, created_at);

-- 模擬課題．購入の状況を書いた短い文．何を調べるべきかは書かない．
CREATE TABLE IF NOT EXISTS scenario (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  label       TEXT NOT NULL DEFAULT '',
  text        TEXT NOT NULL,
  author_note TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL
);

-- 課題に含めた知りたいこと（指定要求）．参加者には，状況の文のなかの cue の言葉で示す．
-- kind は要求の三種類（答えが書かれている，書かれているが足りない，書かれていない）．
-- 書かれているが足りない要求は，関連する記述（related_text），欠けている情報の種類
-- （lack_type），条件の値（condition_value）を持つ．条件の値があれば条件の水準でも採点する．
-- 採点者は text と key_points で判断する．answered は，商品ページ（説明，要約，レビュー）で
-- 十分に答えられると人手で確かめたもの．主の再現率の分母からは外し，対照として別に数える．
-- in_items は，実験で見せる質問項目の一覧にその事柄があるか．
-- topic は知りたい情報の商品属性（D92(1)）．質問を知りたい情報に対応づける判定に使う．空は版16までの行．
CREATE TABLE IF NOT EXISTS scenario_need (
  id          TEXT PRIMARY KEY,
  scenario_id TEXT NOT NULL REFERENCES scenario(id),
  ord         INTEGER NOT NULL,
  key         TEXT NOT NULL,
  text        TEXT NOT NULL,
  cue         TEXT NOT NULL,
  key_points  TEXT NOT NULL DEFAULT '',
  answered    INTEGER NOT NULL CHECK (answered IN (0,1)),
  in_items    INTEGER NOT NULL CHECK (in_items IN (0,1)),
  kind        TEXT NOT NULL DEFAULT 'unwritten'
              CHECK (kind IN ('answered','insufficient','unwritten')),
  lack_type   TEXT NOT NULL DEFAULT '',
  related_text    TEXT NOT NULL DEFAULT '',
  condition_value TEXT NOT NULL DEFAULT '',
  topic       TEXT NOT NULL DEFAULT '',
  UNIQUE (scenario_id, key)
);

-- 実験全体の設定．
CREATE TABLE IF NOT EXISTS trial_plan (
  experiment_id      TEXT PRIMARY KEY REFERENCES experiment(id),
  time_limit_minutes INTEGER NOT NULL,
  recall_max         INTEGER NOT NULL,
  ui                 TEXT NOT NULL DEFAULT '{{}}',
  created_at         TEXT NOT NULL
);

-- 比べる方式．enabled を 0 にすると，新しい招待の割り付けと集計の既定から外れる．
-- 先行研究の方式（reactions）を，ほかを変えずに外せるようにするための列である．
CREATE TABLE IF NOT EXISTS arm (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  method        TEXT NOT NULL CHECK (method IN ('role','items','free_text','reactions','comments')),
  enabled       INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
  created_at    TEXT NOT NULL,
  UNIQUE (experiment_id, method)
);

-- 実験で使う2件の商品．参加者ごとに前半と後半の順を入れ替える．
-- 商品ページの内容は snapshot に固定する．
CREATE TABLE IF NOT EXISTS product_slot (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  ord           INTEGER NOT NULL CHECK (ord IN (0,1)),
  material_id   TEXT NOT NULL REFERENCES material(id),
  item_set_id   TEXT NOT NULL REFERENCES item_set(id),
  scenario_id   TEXT NOT NULL REFERENCES scenario(id),
  snapshot_id   TEXT NOT NULL REFERENCES snapshot(id),
  digest_id     TEXT REFERENCES review_digest(id),
  created_at    TEXT NOT NULL,
  UNIQUE (experiment_id, ord)
);

-- 招待．どの方式で，どちらの商品を前半に見るかを，発行した時点で決める．
-- 招待コードそのものは保存しない．
CREATE TABLE IF NOT EXISTS trial_invite (
  id            TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL UNIQUE,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  arm_id        TEXT NOT NULL REFERENCES arm(id),
  first_slot    INTEGER NOT NULL CHECK (first_slot IN (0,1)),
  stratum       TEXT NOT NULL DEFAULT '',
  seq           INTEGER NOT NULL DEFAULT 0,
  label         TEXT NOT NULL DEFAULT '',
  reusable      INTEGER NOT NULL DEFAULT 0 CHECK (reusable IN (0,1)),
  created_at    TEXT NOT NULL,
  grp           TEXT NOT NULL DEFAULT '',
  conditions    TEXT NOT NULL DEFAULT ''
);
-- grp と conditions は参加者内比較（design = within）の招待だけが持つ．grp は g1．以前の第二の群（g2）の
-- 行は読み込めるが，新しく作らず，集計にも含めない（D76）．
-- conditions は前半・後半の生成条件の JSON 配列（例 ["role","free_text"]）．空なら arm の方式を両方に使う．

-- reusable の招待（デモ用）だけは，終わったセッションのあとに同じコードで
-- 新しいセッションを始められる．実験の招待では1コード1セッションである．
CREATE TABLE IF NOT EXISTS trial_session (
  id            TEXT PRIMARY KEY,
  invite_id     TEXT NOT NULL REFERENCES trial_invite(id),
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  arm_id        TEXT NOT NULL REFERENCES arm(id),
  method        TEXT NOT NULL,
  first_slot    INTEGER NOT NULL,
  started_at    TEXT NOT NULL,
  ended_at      TEXT,
  grp           TEXT NOT NULL DEFAULT '',
  conditions    TEXT NOT NULL DEFAULT ''
);

-- 参加者の記録．追加と取り消しを行の追加で表す．
-- buyer は立場別の反応の文への反応で，reaction は used（判断材料になった）か
-- detail（もっと詳しく知りたい）．detail の text には欠けている情報の種類を「,」で区切って入れる．
-- comment は自由記述の方式で文に付けるコメント．
-- topic は立場別の反応で，トピックについて「レビューにないことを知りたい」を付けたもの．
-- 反応の対象を言及にした計画では，span_id の代わりに mention_id を持つ．
-- detail は「どの場合について」（cases）と「どんな情報を」（forms），
-- 書かれていない事柄の属性（topic）を JSON で持つ．
CREATE TABLE IF NOT EXISTS trial_record (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  phase      INTEGER NOT NULL CHECK (phase IN (1,2)),
  kind       TEXT NOT NULL CHECK (kind IN ('item','free_text','reaction','no_match','buyer','comment','topic')),
  action     TEXT NOT NULL CHECK (action IN ('add','remove')),
  item_id    TEXT REFERENCES item(id),
  span_id    TEXT REFERENCES span(id),
  reaction   TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL DEFAULT '',
  target     TEXT NOT NULL DEFAULT '',
  mention_id TEXT REFERENCES mention(id),
  detail     TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trial_session_invite ON trial_session(invite_id);
CREATE INDEX IF NOT EXISTS trial_record_session ON trial_record(session_id, phase);

-- 進み具合と時刻．画面を出した時刻と確定した時刻から，記録にかかった時間を求める．
CREATE TABLE IF NOT EXISTS trial_event (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  phase      INTEGER NOT NULL DEFAULT 0,
  name       TEXT NOT NULL,
  payload    TEXT NOT NULL DEFAULT '{{}}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trial_event_session ON trial_event(session_id, name);

-- 前半の後に尋ねる，負担の主観的な評価（5段階）と，その理由（任意の自由記述）．
CREATE TABLE IF NOT EXISTS trial_rating (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  question   TEXT NOT NULL,
  value      INTEGER NOT NULL CHECK (value BETWEEN 1 AND 5),
  reason     TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (session_id, question)
);

-- 後半の後に，商品ページと記録を伏せた画面で書き出してもらった「知りたかったこと」．
-- 聞き取りの手がかりに使う．
CREATE TABLE IF NOT EXISTS recall_item (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  ord        INTEGER NOT NULL,
  text       TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS recall_session ON recall_item(session_id, ord);

-- 質問紙の回答．stage は reflection（記録ごとの理由と全体の感想）か
-- profile（参加者の属性）．記録ごとの問いでは record_id に記録の行を入れる．
CREATE TABLE IF NOT EXISTS trial_answer (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  stage      TEXT NOT NULL CHECK (stage IN ('reflection','profile')),
  question   TEXT NOT NULL,
  record_id  TEXT REFERENCES trial_record(id),
  value      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trial_answer_session ON trial_answer(session_id, stage);

-- 受け手の解釈．課題も指定要求も見ていない人が，前半の記録を読んで，何を尋ねられて
-- いるかを自分の言葉で書く．「他者に伝わったか」は，記録ではなくこの解釈で採点する．
CREATE TABLE IF NOT EXISTS interpretation (
  id         TEXT PRIMARY KEY,
  receiver   TEXT NOT NULL,
  record_id  TEXT NOT NULL REFERENCES trial_record(id),
  text       TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS interpretation_record ON interpretation(record_id, receiver);

-- 採点．採点者が，受け手の解釈が指定要求のそれぞれに当たるかを判断する．
-- level は種類の水準，condition は条件の水準（条件の値を持つ指定要求だけ．ほかは na）．
-- 訂正は新しい行の追加で表し，同じ採点者・解釈・知りたいことの最後の行を使う．
CREATE TABLE IF NOT EXISTS coding (
  id                TEXT PRIMARY KEY,
  coder             TEXT NOT NULL,
  interpretation_id TEXT NOT NULL REFERENCES interpretation(id),
  record_id         TEXT NOT NULL REFERENCES trial_record(id),
  need_id           TEXT NOT NULL REFERENCES scenario_need(id),
  level             TEXT NOT NULL CHECK (level IN ('match','partial','none')),
  condition         TEXT NOT NULL DEFAULT 'na' CHECK (condition IN ('match','none','na')),
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS coding_lookup ON coding(coder, interpretation_id);

-- 解釈に含まれる，指定要求のどれにも当たらない要求の数．適合率を要求の単位で
-- 数えるために使う（一件にまとめるか分けるかで適合率が変わらないようにする）．
CREATE TABLE IF NOT EXISTS coding_extra (
  id                TEXT PRIMARY KEY,
  coder             TEXT NOT NULL,
  interpretation_id TEXT NOT NULL REFERENCES interpretation(id),
  extra             INTEGER NOT NULL CHECK (extra >= 0),
  created_at        TEXT NOT NULL
);

-- 聞き取りのメモ．
CREATE TABLE IF NOT EXISTS interview_note (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  author     TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- 言及（反応の対象）．一つのレビューの中の，一つ以上の範囲．人が確かめた範囲を取り込む．
-- 異なるレビューの記述は一つの言及にまとめない．
CREATE TABLE IF NOT EXISTS mention (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  key         TEXT NOT NULL,
  topic       TEXT NOT NULL,
  document_id TEXT NOT NULL REFERENCES document(id),
  ord         INTEGER NOT NULL,
  note        TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL,
  UNIQUE (material_id, key)
);

-- レビューに記述のないトピック．研究者が商品のすべてのレビューの原文を確かめて，記述がないと
-- 判断したトピックだけを持つ．要約の特徴に選ばれなかったことは，記述がないことを意味しない．
CREATE TABLE IF NOT EXISTS absent_topic (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  topic       TEXT NOT NULL,
  note        TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL,
  UNIQUE (material_id, topic)
);

-- 言及の範囲．role は target（反応の対象）か context（解釈に必要な文脈）．
CREATE TABLE IF NOT EXISTS mention_range (
  id         TEXT PRIMARY KEY,
  mention_id TEXT NOT NULL REFERENCES mention(id),
  role       TEXT NOT NULL CHECK (role IN ('target','context')),
  start      INTEGER NOT NULL,
  "end"      INTEGER NOT NULL,
  text       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS mention_range_mention ON mention_range(mention_id);

-- 条件の語彙．購入検討者が知りたい場合と，使用経験者の条件に共通に使う．最後の行を使う．
CREATE TABLE IF NOT EXISTS condition_vocab (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  vocab       TEXT NOT NULL,
  created_at  TEXT NOT NULL
);

-- 依頼．購入検討者の記録から作る．同じ記録の最後の行を使う．
-- origin：pending（確認待ち），confirmed（候補を選んだ），own_text（どれでもなく自分で書いた），
-- unconfirmed（確認しないまま確定したので先頭の候補を使った），inferred（確認のない方式で推定した），
-- written（自由記述をそのまま使った）．
CREATE TABLE IF NOT EXISTS request (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES trial_session(id),
  phase      INTEGER NOT NULL,
  record_id  TEXT NOT NULL REFERENCES trial_record(id),
  candidates TEXT NOT NULL DEFAULT '[]',
  chosen     INTEGER,
  text       TEXT NOT NULL DEFAULT '',
  options    TEXT NOT NULL DEFAULT '[]',
  origin     TEXT NOT NULL CHECK (origin IN ('pending','confirmed','own_text','unconfirmed','inferred','written')),
  inference  TEXT NOT NULL DEFAULT '',
  run_id     TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS request_record ON request(record_id);
CREATE INDEX IF NOT EXISTS request_session ON request(session_id, phase);

-- 使用経験者が依頼に答える．招待は実験2の計画と商品（slot_ord）ごとに出す．
CREATE TABLE IF NOT EXISTS answer_invite (
  id            TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL UNIQUE,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  slot_ord      INTEGER NOT NULL CHECK (slot_ord IN (0,1)),
  label         TEXT NOT NULL DEFAULT '',
  reusable      INTEGER NOT NULL DEFAULT 0 CHECK (reusable IN (0,1)),
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS answer_session (
  id            TEXT PRIMARY KEY,
  invite_id     TEXT NOT NULL REFERENCES answer_invite(id),
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  slot_ord      INTEGER NOT NULL,
  conditions    TEXT,
  started_at    TEXT NOT NULL,
  ended_at      TEXT,
  participation_id TEXT NOT NULL DEFAULT ''
);
-- participation_id は，研究1と研究2の回答をまとめた1回の参加（participation）の id．空なら単独の招待（版15まで）．

-- 使用経験者に割り付けた依頼と，示す順．開始時に一度だけ決め，以後は変えない．
-- 回答済みの依頼を除いて，この順に示す．
CREATE TABLE IF NOT EXISTS answer_assignment (
  session_id TEXT NOT NULL REFERENCES answer_session(id),
  ord        INTEGER NOT NULL,
  request_id TEXT NOT NULL REFERENCES request(id),
  topic_key  TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (session_id, ord),
  UNIQUE (session_id, request_id)
);

-- 回答．gate は答えられるかの確認（can：経験したので答えられる，differs：自分の使い方は違う，
-- unknown：経験していない・分からない）．conditions は回答者の使用条件（元のレビューの条件や
-- 購入検討者が知りたい場合とは別）．
CREATE TABLE IF NOT EXISTS answer (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES answer_session(id),
  request_id TEXT NOT NULL REFERENCES request(id),
  gate       TEXT NOT NULL CHECK (gate IN ('can','differs','unknown')),
  choice     TEXT NOT NULL DEFAULT '',
  number     TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL DEFAULT '',
  conditions TEXT NOT NULL DEFAULT '{{}}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS answer_session_idx ON answer(session_id);

CREATE TABLE IF NOT EXISTS answer_event (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES answer_session(id),
  name       TEXT NOT NULL,
  payload    TEXT NOT NULL DEFAULT '{{}}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS answer_event_session ON answer_event(session_id, name);

-- 使用経験者が質問への回答を明示的に断ったもの（回答しない．D73，修士論文8.3.5）．回答できない（answer.gate =
-- unknown）とも，割り付けたが回収されなかったもの（行がない）とも区別する．回答時間は，質問を示した時刻
-- （answer_event の request_shown）からこの行の時刻までとする．
CREATE TABLE IF NOT EXISTS answer_decline (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES answer_session(id),
  request_id TEXT NOT NULL REFERENCES request(id),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS answer_decline_session ON answer_decline(session_id);

-- 回答を求める知りたい情報の枠．招待を作る時点（生成の前）に各相の知りたい情報をすべて登録する（D84）．
-- 質問が作られなかった枠も分母に残す．
CREATE TABLE IF NOT EXISTS answer_frame (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  invite_id     TEXT NOT NULL REFERENCES trial_invite(id),
  phase         INTEGER NOT NULL CHECK (phase IN (1,2)),
  need_id       TEXT NOT NULL REFERENCES scenario_need(id),
  created_at    TEXT NOT NULL,
  UNIQUE (invite_id, phase, need_id)
);

-- 採点．unit は question（質問文と事前の質問内容の一致）か answer（回答が必須情報を含むか）．
-- unit_id は質問なら質問文の識別子（scoring.question_id），回答なら answer.id．
-- 訂正は行の追加で表し，同じ採点者・対象・質問内容の最後の行を使う．協議後の判定は coder = consensus．
CREATE TABLE IF NOT EXISTS score (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  coder         TEXT NOT NULL,
  unit          TEXT NOT NULL CHECK (unit IN ('question','answer')),
  unit_id       TEXT NOT NULL,
  need_id       TEXT NOT NULL REFERENCES scenario_need(id),
  level         TEXT NOT NULL CHECK (level IN ('match','partial','none')),
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS score_unit ON score(experiment_id, unit, unit_id);

-- 質問と知りたい情報の対応づけ（D2，D90，D92(1)(2)）．筆者1人が，質問が尋ねている商品属性によって，質問
-- （question_id は scoring.question_id）がその相のどの知りたい情報に対応するかを判定する．need_id が空なら
-- どれにも対応しない．pass は 1（1回目），2（1回目を伏せ，順序を改めた2回目），final（2回の判定が異なった
-- 質問の決め直し）．訂正は行の追加で表し，同じ pass・質問の最後の行を使う．
CREATE TABLE IF NOT EXISTS frame_mapping (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  pass          TEXT NOT NULL CHECK (pass IN ('1','2','final')),
  question_id   TEXT NOT NULL,
  need_id       TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS frame_mapping_question ON frame_mapping(experiment_id, question_id);

-- 必須情報と採点の例（E1，D92(2)）．計画（研究2）の知りたい情報ごとに，回答に含まれるべき情報（required）と
-- 採点の例（examples）を登録する．訂正は行の追加で表し，知りたい情報ごとに最後の行を使う．固定した後は登録しない．
CREATE TABLE IF NOT EXISTS need_rubric (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  need_id       TEXT NOT NULL REFERENCES scenario_need(id),
  required      TEXT NOT NULL,
  examples      TEXT NOT NULL,
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS need_rubric_need ON need_rubric(experiment_id, need_id);

-- 必須情報と採点の例を固定した日時．計画ごとに一度だけ記録し，取り消さない．digest は固定した内容
-- （知りたい情報ごとの最後の登録）のハッシュ値．固定する前は回答の採点を取り込まない．
CREATE TABLE IF NOT EXISTS rubric_freeze (
  experiment_id TEXT PRIMARY KEY REFERENCES experiment(id),
  frozen_at     TEXT NOT NULL,
  digest        TEXT NOT NULL,
  needs         INTEGER NOT NULL,
  note          TEXT NOT NULL DEFAULT ''
);

-- 回答の採点（E1，D90，D92(2)）．筆者1人が，回答（answer_id）が知りたい情報（need_id）の必須情報を含むかを
-- 採点する（match＝すべて含む，partial＝一部，none＝含まない）．pass は 1，2（1回目を伏せ，順序を改めた2回目），
-- final（2回の採点が異なった回答の決め直し）．同じ pass・回答・知りたい情報の最後の行を使う．
-- 版17までの計画（frame_link を持たない計画）は，2名の採点（score）を読む．
CREATE TABLE IF NOT EXISTS answer_judgment (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  pass          TEXT NOT NULL CHECK (pass IN ('1','2','final')),
  answer_id     TEXT NOT NULL REFERENCES answer(id),
  need_id       TEXT NOT NULL REFERENCES scenario_need(id),
  level         TEXT NOT NULL CHECK (level IN ('match','partial','none')),
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS answer_judgment_answer ON answer_judgment(experiment_id, answer_id);

-- 質問の適切さ（E2，補助指標．D86(4)，D92(1)）．対応づけた知りたい情報（need_id）について，質問
-- （question_id は scoring.question_id）が必要な情報と条件を表しているか（adequate = 1）を，対応づけとは別の
-- 判定表で筆者が判定する．1回だけ判定する．同じ質問・知りたい情報の最後の行を使う．
CREATE TABLE IF NOT EXISTS question_adequacy (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  question_id   TEXT NOT NULL,
  need_id       TEXT NOT NULL REFERENCES scenario_need(id),
  adequate      INTEGER NOT NULL CHECK (adequate IN (0,1)),
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS question_adequacy_question ON question_adequacy(experiment_id, question_id);

-- 購入検討者への回答の提示（F1，D88(4)，D92(3)）．研究者がアンケートを開く（open）・閉じる（close）．
-- 最後の行で状態を決める．開くのは使用経験者の受付を締め切った後だけ．
CREATE TABLE IF NOT EXISTS buyer_survey (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  action        TEXT NOT NULL CHECK (action IN ('open','close')),
  created_at    TEXT NOT NULL
);

-- 購入検討者本人の判断．回答枠（frame_id）ごとに，示した回答（answer_id）から知りたいことが得られたか
-- （obtained＝得られた，partial＝一部だけ得られた，not_obtained＝得られなかった）．訂正は行の追加で表し，
-- 枠ごとに最後の行を使う．session_id は購入検討者のセッション（trial_session）．
CREATE TABLE IF NOT EXISTS buyer_feedback (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  session_id    TEXT NOT NULL REFERENCES trial_session(id),
  frame_id      TEXT NOT NULL REFERENCES answer_frame(id),
  request_id    TEXT NOT NULL REFERENCES request(id),
  answer_id     TEXT NOT NULL REFERENCES answer(id),
  judgment      TEXT NOT NULL CHECK (judgment IN ('obtained','partial','not_obtained')),
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS buyer_feedback_session ON buyer_feedback(session_id);

-- アンケートの出来事．name は shown（示した回答枠を payload の frames に記録．最初の行で示した件数を決める）か
-- submitted（送信）．
CREATE TABLE IF NOT EXISTS buyer_feedback_event (
  id            TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  session_id    TEXT NOT NULL REFERENCES trial_session(id),
  name          TEXT NOT NULL CHECK (name IN ('shown','submitted')),
  payload       TEXT NOT NULL DEFAULT '{{}}',
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS buyer_feedback_event_session ON buyer_feedback_event(session_id, name);

-- 補助分析（D76，D84(5)，D93．修士論文8.5）：提案の方式の課題のうち最初の生成の起点が記述箇所だった課題の，
-- 最初に示された記述箇所（record_id）について，記述箇所の情報を入力する（with）・入力しない（without）入力で
-- 参加者なしに候補を生成し直した記録．rep は1からの繰り返しの番号．spec は生成の入力から共通入力（商品情報・
-- レビュー・言及・トピック一覧）を除いた部分，input_hash は共通入力を含む入力全体のハッシュ．run_id は llm_run．
CREATE TABLE IF NOT EXISTS regeneration (
  id             TEXT PRIMARY KEY,
  experiment_id  TEXT NOT NULL REFERENCES experiment(id),
  session_id     TEXT NOT NULL REFERENCES trial_session(id),
  phase          INTEGER NOT NULL,
  record_id      TEXT NOT NULL REFERENCES trial_record(id),
  condition      TEXT NOT NULL CHECK (condition IN ('with','without')),
  rep            INTEGER NOT NULL,
  spec           TEXT NOT NULL,
  input_hash     TEXT NOT NULL,
  inference      TEXT NOT NULL,
  run_id         TEXT,
  model          TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '',
  candidates     TEXT NOT NULL,
  wait_ms        INTEGER,
  created_at     TEXT NOT NULL,
  UNIQUE (experiment_id, record_id, condition, rep)
);

-- 補助分析の判定：生成し直した候補の1位が，記述箇所に対応づけた知りたい情報を尋ねているか（asks = 1）．
-- 条件を伏せて無作為に並べた判定表で，筆者が1回だけ判定する．同じ生成の最後の行を使う．
CREATE TABLE IF NOT EXISTS regeneration_judgment (
  id              TEXT PRIMARY KEY,
  experiment_id   TEXT NOT NULL REFERENCES experiment(id),
  regeneration_id TEXT NOT NULL REFERENCES regeneration(id),
  asks            INTEGER NOT NULL CHECK (asks IN (0,1)),
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS regeneration_judgment_run ON regeneration_judgment(experiment_id, regeneration_id);

-- 研究1：投稿済みレビューの言及の判定（A1の比較対象）．対象の言及ごとに，ほかのレビューの
-- 同じトピックの記述を採点者が抽出し，同じ経験（same）・異なる経験（different）・判断できない
-- （undecidable）を判定する．レビュー1件を1件の報告として数える．協議後は coder = consensus．
CREATE TABLE IF NOT EXISTS posted_judgment (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  mention_id  TEXT NOT NULL REFERENCES mention(id),
  document_id TEXT NOT NULL REFERENCES document(id),
  excerpt     TEXT NOT NULL DEFAULT '',
  coder       TEXT NOT NULL,
  label       TEXT NOT NULL CHECK (label IN ('same','different','undecidable')),
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS posted_judgment_mention ON posted_judgment(mention_id, coder);

-- 研究1：投稿済みのレビューの集計の判定（筆者1人．A3，D90，D92(2)）．採用した言及（mention_id）ごとに，その言及を
-- 含まないレビュー（document_id）のうち同じ商品属性の言及があるものを候補とし，対象の言及で述べられた経験と
-- 同じ（same）・異なる（different）・判断できない（undecidable）・対象の経験について述べていない（unrelated）を
-- 判定する．レビュー1件を1件として数える．pass は 1，2（1回目を伏せ，順序を改めた2回目），final（決め直し）．
-- 同じ pass・言及・レビューの最後の行を使う．この表に行がある商品では，2名の判定（posted_judgment）を読まない．
CREATE TABLE IF NOT EXISTS posted_pass (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  pass        TEXT NOT NULL CHECK (pass IN ('1','2','final')),
  mention_id  TEXT NOT NULL REFERENCES mention(id),
  document_id TEXT NOT NULL REFERENCES document(id),
  label       TEXT NOT NULL CHECK (label IN ('same','different','undecidable','unrelated')),
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS posted_pass_mention ON posted_pass(material_id, mention_id);

-- 研究1：記述箇所（言及）ごとの回答の選択肢と採否（D88，D92(4)，D69）．採用（adopted）した言及は，
-- 記述の内容を表す文（content）と反対の内容を表す文（opposite）を持つ．除外（excluded）した言及は，
-- 満たさなかった基準の番号（failed．1 具体的，2 主張が一つ，3 条件が含まれる，4 二つの文で経験を
-- 分けられる．「,」で区切る）か，除外の理由（note）を持つ．訂正は行の追加で表し，言及ごとに最後の行を使う．
CREATE TABLE IF NOT EXISTS mention_choice (
  id          TEXT PRIMARY KEY,
  material_id TEXT NOT NULL REFERENCES material(id),
  mention_id  TEXT NOT NULL REFERENCES mention(id),
  decision    TEXT NOT NULL CHECK (decision IN ('adopted','excluded')),
  content     TEXT NOT NULL DEFAULT '',
  opposite    TEXT NOT NULL DEFAULT '',
  failed      TEXT NOT NULL DEFAULT '',
  note        TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS mention_choice_mention ON mention_choice(mention_id);

-- 受付の締め切り．実験と参加者の種類（role）ごとに一度だけ記録し，取り消さない．
-- 締め切った後は新しい招待もセッションも作らない．始まっていたセッションは最後まで記録できる．
-- role は buyer（研究2の購入検討者），answer（研究2の使用経験者），owner（研究1の使用経験者），
-- judge（研究1の第二段階の購入検討者）．
CREATE TABLE IF NOT EXISTS recruitment_close (
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  role          TEXT NOT NULL CHECK (role IN ('buyer','answer','owner','judge')),
  closed_at     TEXT NOT NULL,
  note          TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (experiment_id, role)
);

-- 研究1：使用経験者の反応．
-- 使用経験者に見せるレビューは snapshot に固定し，使用条件の選択肢は plan に持つ．
CREATE TABLE IF NOT EXISTS owner_plan (
  experiment_id TEXT PRIMARY KEY REFERENCES experiment(id),
  material_id   TEXT NOT NULL REFERENCES material(id),
  snapshot_id   TEXT NOT NULL REFERENCES snapshot(id),
  conditions    TEXT NOT NULL,
  match_on      TEXT NOT NULL DEFAULT 'scene',
  target_unit   TEXT NOT NULL DEFAULT 'mention' CHECK (target_unit IN ('sentence','mention')),
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS owner_invite (
  id            TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL UNIQUE,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  method        TEXT NOT NULL DEFAULT 'role' CHECK (method IN ('role','free_text','reactions')),
  label         TEXT NOT NULL DEFAULT '',
  reusable      INTEGER NOT NULL DEFAULT 0 CHECK (reusable IN (0,1)),
  created_at    TEXT NOT NULL,
  route         TEXT NOT NULL DEFAULT '',
  relation      TEXT NOT NULL DEFAULT ''
);

-- 招待の route は募集の経路，relation は筆者との関係の有無（yes，no．空は未記入）．研究者が招待の作成時に記入する（D69）．

-- 群（表示群か基準群か）は，使用条件を入力した時点で，照合に使う条件の値ごとに割り付ける．
CREATE TABLE IF NOT EXISTS owner_session (
  id            TEXT PRIMARY KEY,
  invite_id     TEXT NOT NULL REFERENCES owner_invite(id),
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  method        TEXT NOT NULL DEFAULT 'role' CHECK (method IN ('role','free_text','reactions')),
  grp           TEXT CHECK (grp IN ('display','reference')),
  stratum       TEXT NOT NULL DEFAULT '',
  started_at    TEXT NOT NULL,
  ended_at      TEXT,
  participation_id TEXT NOT NULL DEFAULT ''
);
-- participation_id は，研究1と研究2の回答をまとめた1回の参加の id．空なら単独の招待（版15まで）．

-- 使用経験者の1回の参加（B1，D84(3)(4)，D88(2)）．一つの招待コードで，参加者の記録を一度だけ回答し，
-- 研究1の記述への回答（商品ごとの owner_session）と研究2の質問への回答（商品ごとの answer_session）を続けて行う．
-- study_order は owner_first（研究1が先）か answer_first（研究2が先）で，招待の作成時に，同じ研究2の計画の
-- 招待の中で半数ずつになるよう決める．parts は商品ごとの owner_experiment_id，slot_ord，owner_invite_id，
-- answer_invite_id を持つ要素の配列（JSON）．子の招待のコードは参加者に配らない．route と relation は owner_invite と同じ．
CREATE TABLE IF NOT EXISTS participation_invite (
  id                   TEXT PRIMARY KEY,
  code_hash            TEXT NOT NULL UNIQUE,
  answer_experiment_id TEXT NOT NULL REFERENCES experiment(id),
  parts                TEXT NOT NULL,
  study_order          TEXT NOT NULL CHECK (study_order IN ('owner_first','answer_first')),
  label                TEXT NOT NULL DEFAULT '',
  reusable             INTEGER NOT NULL DEFAULT 0 CHECK (reusable IN (0,1)),
  route                TEXT NOT NULL DEFAULT '',
  relation             TEXT NOT NULL DEFAULT '',
  created_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS participation (
  id          TEXT PRIMARY KEY,
  invite_id   TEXT NOT NULL REFERENCES participation_invite(id),
  study_order TEXT NOT NULL CHECK (study_order IN ('owner_first','answer_first')),
  started_at  TEXT NOT NULL,
  ended_at    TEXT
);

-- 使用条件．span_id が空なら全体の使用条件，反応の対象の id（計画の単位により文か言及）が
-- あれば，その対象について思い浮かべた使用条件．訂正は行の追加で表し，最後の行を使う．
CREATE TABLE IF NOT EXISTS owner_condition (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES owner_session(id),
  span_id    TEXT,
  period     TEXT NOT NULL,
  scene      TEXT NOT NULL,
  usage      TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owner_condition_session ON owner_condition(session_id, span_id);

-- 反応の対象（計画の単位により文か言及．span_id にその id を持つ）への反応．consistency は
-- 問1（consistent，inconsistent，not_experienced．空は取り消し），depends は問2の条件の種類を
-- 「,」で区切ったもの．最後の行を使う．
CREATE TABLE IF NOT EXISTS owner_reaction (
  id          TEXT PRIMARY KEY,
  session_id  TEXT NOT NULL REFERENCES owner_session(id),
  span_id     TEXT NOT NULL,
  consistency TEXT NOT NULL CHECK (consistency IN ('consistent','inconsistent','not_experienced','')),
  depends     TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL,
  choice_order TEXT NOT NULL DEFAULT ''
);
-- choice_order は，記述の内容を表す文（content）と反対の内容を表す文（opposite）を表示した順
-- （「content,opposite」か「opposite,content」）．content を選んだ回答を consistent，opposite を
-- 選んだ回答を inconsistent として記録する（D88）．版14までの行と文を対象にした行は空．
CREATE INDEX IF NOT EXISTS owner_reaction_session ON owner_reaction(session_id, span_id);

-- 問1・問2以外の記録．kind は reaction（汎用の反応．span_id は文，value は反応の種類），
-- unwritten（レビューに書かれていない事柄についての経験．topic と text を持ち，span_id は空），
-- comment（以前の自由記述の方式）．取り消しは action = remove の行の追加で表す
-- （unwritten と comment の取り消しは value に取り消す行の id を持つ）．
CREATE TABLE IF NOT EXISTS owner_note (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES owner_session(id),
  span_id    TEXT,
  topic      TEXT NOT NULL DEFAULT '',
  kind       TEXT NOT NULL CHECK (kind IN ('comment','reaction','unwritten')),
  action     TEXT NOT NULL CHECK (action IN ('add','remove')),
  value      TEXT NOT NULL DEFAULT '',
  text       TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owner_note_session ON owner_note(session_id, span_id);

CREATE TABLE IF NOT EXISTS owner_event (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES owner_session(id),
  name       TEXT NOT NULL,
  payload    TEXT NOT NULL DEFAULT '{{}}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owner_event_session ON owner_event(session_id, name);

-- 使用経験者の参加者の記録（D69）．レビューの投稿経験（yes，no），対象の商品の使用期間と使用頻度
-- （owner.PROFILE_QUESTIONS の選択肢の符号）．訂正は行の追加で表し，最後の行を使う．
CREATE TABLE IF NOT EXISTS owner_profile (
  id              TEXT PRIMARY KEY,
  session_id      TEXT NOT NULL REFERENCES owner_session(id),
  posted_review   TEXT NOT NULL CHECK (posted_review IN ('yes','no')),
  usage_period    TEXT NOT NULL,
  usage_frequency TEXT NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owner_profile_session ON owner_profile(session_id);

CREATE TABLE IF NOT EXISTS owner_answer (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES owner_session(id),
  question   TEXT NOT NULL,
  value      TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- 研究1の第二段階：購入検討者による当てはまりの判断．
-- 表示する集計（D2，D3）は，計画を作った時点の表示群の反応から作り，snapshot に固定する．
CREATE TABLE IF NOT EXISTS judge_plan (
  experiment_id       TEXT PRIMARY KEY REFERENCES experiment(id),
  owner_experiment_id TEXT NOT NULL REFERENCES experiment(id),
  snapshot_id         TEXT NOT NULL REFERENCES snapshot(id),
  settings            TEXT NOT NULL,
  created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS judge_invite (
  id            TEXT PRIMARY KEY,
  code_hash     TEXT NOT NULL UNIQUE,
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  display       TEXT NOT NULL CHECK (display IN ('D1','D2','D3')),
  situation     TEXT NOT NULL,
  seq           INTEGER NOT NULL DEFAULT 0,
  reusable      INTEGER NOT NULL DEFAULT 0 CHECK (reusable IN (0,1)),
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS judge_session (
  id            TEXT PRIMARY KEY,
  invite_id     TEXT NOT NULL REFERENCES judge_invite(id),
  experiment_id TEXT NOT NULL REFERENCES experiment(id),
  display       TEXT NOT NULL,
  situation     TEXT NOT NULL,
  started_at    TEXT NOT NULL,
  ended_at      TEXT
);

-- span_id は判断の対象（第一段階の計画の単位により文か言及）の id．
CREATE TABLE IF NOT EXISTS judgement (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES judge_session(id),
  span_id    TEXT NOT NULL,
  answer     TEXT NOT NULL CHECK (answer IN ('holds','not_holds','unknown')),
  confidence INTEGER NOT NULL CHECK (confidence BETWEEN 1 AND 5),
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS judgement_session ON judgement(session_id, span_id);

CREATE TABLE IF NOT EXISTS judge_event (
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES judge_session(id),
  name       TEXT NOT NULL,
  payload    TEXT NOT NULL DEFAULT '{{}}',
  created_at TEXT NOT NULL
);

-- 使用経験者に示す前の個人の情報の確認（倫理の文書の表1，D70．S10.9）．研究者が，対応づけの判定表の
-- personal_info と presentation_text の欄で，質問（question_id は scoring.question_id）ごとに示し方を決める．
-- decision は as_is（そのまま示す），redact（個人の情報を削除または一般的な表現に置き換えた presentation_text を
-- 示す），withhold（示さない．割り当てない）．original_text は確認した時点の元の文．訂正は行の追加で表し，
-- 質問ごとに最後の行を使う．採点と分析には元の文を使う．
CREATE TABLE IF NOT EXISTS question_presentation (
  id                TEXT PRIMARY KEY,
  experiment_id     TEXT NOT NULL REFERENCES experiment(id),
  question_id       TEXT NOT NULL,
  decision          TEXT NOT NULL CHECK (decision IN ('as_is','redact','withhold')),
  original_text     TEXT NOT NULL,
  presentation_text TEXT NOT NULL DEFAULT '',
  created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS question_presentation_question ON question_presentation(experiment_id, question_id);

-- 参加者の撤回（倫理の文書の撤回，S10.9）．記録は消さず（書き換えと削除を禁じる設計を保つ），撤回した参加者を
-- この表に一度だけ記録する．kind は buyer（研究2の購入検討者．subject_id は trial_session.id），participation
-- （研究1と研究2をまとめた使用経験者の参加．participation.id），owner_session（研究1だけの招待），answer_session
-- （研究2の回答だけの招待）．reason は理由の区分（withdrawal.REASONS）．撤回した参加者の記録は，分析，判定表，
-- 割り当て，アンケート，分析用の書き出しから除き，全件の書き出しでは印を付ける．
CREATE TABLE IF NOT EXISTS withdrawal (
  id          TEXT PRIMARY KEY,
  kind        TEXT NOT NULL CHECK (kind IN ('buyer','participation','owner_session','answer_session')),
  subject_id  TEXT NOT NULL,
  reason      TEXT NOT NULL CHECK (reason IN ('participant_request','consent_issue','ineligible','other')),
  created_at  TEXT NOT NULL,
  UNIQUE (kind, subject_id)
);

-- 現在の状態を導く view．
CREATE VIEW IF NOT EXISTS item_current AS
SELECT
  i.*,
  COALESCE((SELECT p.published FROM item_publication p
            WHERE p.item_id = i.id ORDER BY p.rowid DESC LIMIT 1), 0) AS published
FROM item i;

CREATE VIEW IF NOT EXISTS demand_current AS
SELECT d.session_id, d.item_id, d.state, d.source, d.free_text, d.created_at
FROM demand_event d
WHERE d.rowid = (
  SELECT MAX(d2.rowid) FROM demand_event d2
  WHERE d2.session_id = d.session_id AND d2.item_id = d.item_id
);

-- 第一段階を終えた時点の要求。根拠を見たあとの変更を混ぜずに分析するため。
CREATE VIEW IF NOT EXISTS demand_at_stage1 AS
SELECT d.session_id, d.item_id, d.state, d.source, d.free_text, d.created_at
FROM demand_event d
WHERE d.stage = 1
  AND d.rowid = (
    SELECT MAX(d2.rowid) FROM demand_event d2
    WHERE d2.session_id = d.session_id AND d2.item_id = d.item_id AND d2.stage = 1
  );

CREATE VIEW IF NOT EXISTS assessment_current AS
SELECT a.*
FROM assessment a
WHERE a.rowid = (
  SELECT MAX(a2.rowid) FROM assessment a2
  WHERE a2.item_id = a.item_id AND a2.corpus_key = a.corpus_key
);
"""


def _frozen_triggers() -> str:
    out = []
    for table in FROZEN_TABLES:
        out.append(
            f"""
CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table}
BEGIN SELECT RAISE(ABORT, '{table} は書き換えられない（訂正は新しい行の追加で表す）'); END;
CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table}
BEGIN SELECT RAISE(ABORT, '{table} は削除できない'); END;
"""
        )
    return "\n".join(out)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def connect(path: Path | str, *, create: bool = True) -> sqlite3.Connection:
    path = Path(path)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


class SchemaMismatch(RuntimeError):
    """既存のファイルの版が実装の版と違う."""


def _stored_version(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


_MIGRATIONS = {
    # 版12 → 13：二群の参加者内比較の割り付け列．既存の行は空（参加者間の旧設計）として残る．
    "12": (
        "ALTER TABLE trial_invite ADD COLUMN grp TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE trial_invite ADD COLUMN conditions TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE trial_session ADD COLUMN grp TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE trial_session ADD COLUMN conditions TEXT NOT NULL DEFAULT ''",
    ),
    # 版13 → 14：受付の締め切り（recruitment_close）．表は _SCHEMA の CREATE TABLE IF NOT EXISTS で作る．
    "13": (),
    # 版14 → 15：研究1の二つの文の選択肢と採否（mention_choice），参加者の記録（owner_profile と招待の
    # 募集の経路・筆者との関係），表示した文の順（owner_reaction.choice_order）．既存の行は空のまま残る．
    "14": (
        "ALTER TABLE owner_invite ADD COLUMN route TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE owner_invite ADD COLUMN relation TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE owner_reaction ADD COLUMN choice_order TEXT NOT NULL DEFAULT ''",
    ),
    # 版15 → 16：研究1と研究2の回答をまとめた1回の参加（participation_invite，participation）と，回答しない
    # 選択（answer_decline）．既存のセッションの participation_id は空（単独の招待）のまま残る．
    "15": (
        "ALTER TABLE owner_session ADD COLUMN participation_id TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE answer_session ADD COLUMN participation_id TEXT NOT NULL DEFAULT ''",
    ),
    # 版16 → 17：知りたい情報の商品属性（scenario_need.topic）と，質問と知りたい情報の対応づけ（frame_mapping）．
    # 既存の知りたい情報の topic は空のまま残り，以前の計画は採点による結びつけで読む．
    "16": ("ALTER TABLE scenario_need ADD COLUMN topic TEXT NOT NULL DEFAULT ''",),
    # 版17 → 18：筆者1人の判定と採点の表（posted_pass，answer_judgment，question_adequacy），必須情報と採点の例と
    # その固定（need_rubric，rubric_freeze），購入検討者への回答の提示（buyer_survey，buyer_feedback，
    # buyer_feedback_event）．表の新設だけで，既存の行は書き換えない（表は _SCHEMA で作る）．
    "17": (),
    # 版18 → 19：補助分析の生成し直しとその判定（regeneration，regeneration_judgment）．表の新設だけ．
    "18": (),
    # 版19 → 20：モデル呼び出しの接続先（llm_run.endpoint），提示前の個人の情報の確認（question_presentation），
    # 撤回（withdrawal）．既存の llm_run の endpoint は空のまま残る．
    "19": ("ALTER TABLE llm_run ADD COLUMN endpoint TEXT NOT NULL DEFAULT ''",),
}
"""前の版から次の版へ移す操作．列の追加と表の新設だけにし，既存の行は書き換えない．古い版から順に適用する."""

_NEXT_VERSION = {"12": "13", "13": "14", "14": "15", "15": "16", "16": "17", "17": "18", "18": "19", "19": "20"}


def _column_exists(conn: sqlite3.Connection, statement: str) -> bool:
    """列を追加する操作で，その列がすでにあるか．列を持つ定義で表を作ったファイルも同じ手順で移せるようにする."""
    match = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", statement)
    if not match:
        return False
    table, column = match.groups()
    return column in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def init_db(conn: sqlite3.Connection) -> None:
    """表を作る．版が違う既存のファイルは開かない.

    表の定義は CREATE TABLE IF NOT EXISTS で作るため，古い版のファイルを開くと
    古い定義のまま残り，列や参照先が食い違う．黙って進めず，ここで止める．
    前の版（_MIGRATIONS にある版）は，列の追加と表の新設で順に移してから開く．
    """
    found = _stored_version(conn)
    while found in _MIGRATIONS:
        conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in _MIGRATIONS[found]:
                if not _column_exists(conn, statement):
                    conn.execute(statement)
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
        found = _NEXT_VERSION[found]
    if found is not None and found != SCHEMA_VERSION:
        raise SchemaMismatch(
            f"データベースの版（{found}）が実装の版（{SCHEMA_VERSION}）と違う．"
            "既存ファイルは保持し，STUDY_DBで別の新規ファイルを指定する．旧版のデータは旧版の実装で書き出す"
        )
    conn.executescript(_SCHEMA)
    conn.executescript(_frozen_triggers())
    conn.execute(
        "INSERT INTO schema_meta(key, value) VALUES('version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SCHEMA_VERSION,),
    )


def open_db(path: Path | str) -> sqlite3.Connection:
    conn = connect(path)
    init_db(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def insert(conn: sqlite3.Connection, table: str, row: dict[str, object]) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(row.values()))


def insert_many(conn: sqlite3.Connection, table: str, rows: Iterable[dict[str, object]]) -> int:
    rows = list(rows)
    if not rows:
        return 0
    cols = list(rows[0])
    marks = ", ".join("?" for _ in cols)
    conn.executemany(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({marks})",
        [tuple(r[c] for c in cols) for r in rows],
    )
    return len(rows)


def jdump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def jload(raw: str | None, default: object = None) -> object:
    if not raw:
        return default
    return json.loads(raw)
