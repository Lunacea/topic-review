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

SCHEMA_VERSION = "24"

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
    "answer_presentation",
    "withdrawal",
    "consent",
    "accuracy_task",
    "accuracy_unit",
    "accuracy_item",
    "accuracy_pass_event",
    "accuracy_judgment",
    "prestudy",
    "prestudy_product",
    "prestudy_invite",
    "prestudy_event",
    "prestudy_check",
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
ELEMENT_PRECEDENCE = {
    "contradicted": 4,
    "supported": 3,
    "conditional": 2,
    "absent": 1,
    "unverified": 0,
}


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

_SCHEMA = (
    Path(__file__)
    .with_name("schema.sql")
    .read_text(encoding="utf-8")
    .format(STATUSES=STATUSES)
)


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


def connect(
    path: Path | str, *, create: bool = True, check_same_thread: bool = True
) -> sqlite3.Connection:
    path = Path(path)
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        path, isolation_level=None, check_same_thread=check_same_thread
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


class SchemaMismatch(RuntimeError):
    """既存のファイルの版が実装の版と違う."""


def _stored_version(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'version'"
        ).fetchone()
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
    # 版20 → 21：本人評価に示す回答の個人情報の確認．表の新設だけ．
    "20": (),
    # 版21 → 22：精度確認（質問の候補と記述箇所の分類）の課題・項目・判定（accuracy_*）．表の新設だけ．
    "21": (),
    # 版22 → 23：画面での同意（consent）．表の新設だけ．
    "22": (),
    # 版23 → 24：予備調査（prestudy_*）の表の新設と，同意の対象に予備調査（prestudy）を加える．
    # SQLite は CHECK を変えられないため，consent だけは同じ列の新しい表に行をそのまま写して置き換える
    # （行の内容は変えない）．
    "23": (
        "CREATE TABLE consent_v24 ("
        "id TEXT PRIMARY KEY, "
        "kind TEXT NOT NULL CHECK (kind IN ('buyer','participation','prestudy')), "
        "subject_id TEXT NOT NULL, version TEXT NOT NULL, created_at TEXT NOT NULL, "
        "UNIQUE (kind, subject_id))",
        "INSERT INTO consent_v24 (id, kind, subject_id, version, created_at) "
        "SELECT id, kind, subject_id, version, created_at FROM consent",
        "DROP TABLE consent",
        "ALTER TABLE consent_v24 RENAME TO consent",
    ),
}
"""前の版から次の版へ移す操作．列の追加と表の新設だけにし，既存の行は書き換えない．古い版から順に適用する."""

_NEXT_VERSION = {
    "12": "13",
    "13": "14",
    "14": "15",
    "15": "16",
    "16": "17",
    "17": "18",
    "18": "19",
    "19": "20",
    "20": "21",
    "21": "22",
    "22": "23",
    "23": "24",
}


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


def insert_many(
    conn: sqlite3.Connection, table: str, rows: Iterable[dict[str, object]]
) -> int:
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
