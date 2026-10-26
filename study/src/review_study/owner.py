"""研究1：使用経験者の反応と，購入検討者による当てはまりの判断.

第一段階では，対象の商品と同じ型番を使っている人（使用経験者）が，レビューの文ごとに
二つの問いに答える．問1は，自分の使用条件での経験と一致するか（一致する，異なる，
経験していない・覚えていない）．問2は任意で，使用条件によって結果が異なると思うか
（条件の種類を複数選ぶ）．反応は，その文について思い浮かべた使用条件と対応づけて
記録する．使用条件は最初に一度入力し，文ごとに直せる．

使用経験者は，使用条件を入力した時点で，照合に使う条件の値（既定では主な使用場面）
ごとに，表示群と基準群へ交互に割り付ける（2人のまとまりの中の順は無作為）．表示群の
反応からは購入検討者に示す集計を，基準群の反応からは当てはまりの判断の照合先を作る．
同じ人の反応を表示と照合先の両方に使うと，一致率を楽観的に評価するおそれがあるため
である．第一段階では，ほかの使用経験者の反応を見せない．

第二段階では，状況を指定した購入検討者が，文ごとにその状況でも成り立つかを判断する．
表示条件は三つである．D1 はデータセットに記録されたレビュー単位の「役に立った」の件数，
D2 は表示群の問1と問2の件数，D3 は D2 に使用条件の値ごとの内訳と問2の種類の内訳を
加えたものである．D2 と D3 は同じ反応から作り，使用条件との対応の有無だけを変える．
表示する集計は計画を作った時点で固定する．

照合先（基準の判断）は，状況と同じ使用条件の値を文ごとの使用条件とした基準群の問1から
定める．「経験していない・覚えていない」を除いた回答が min_n 件以上あり，一方が share
以上なら，その側を基準の判断とする．満たさない文は基準を定めない．基準一致率は，同じ
使用条件の独立した使用経験者の判断との一致の度合いであり，個人への当てはまりの正しさ
ではない．検定は書き出した行で行う．
"""

from __future__ import annotations

import random
import secrets
import sqlite3
import statistics
from collections import Counter
from typing import Any

from . import db
from .ids import checksum, content_id, random_id
from .trial import TrialError, _seconds, require_open

CONSISTENCY = {
    "consistent": "経験と一致する",
    "inconsistent": "経験と異なる",
    "not_experienced": "経験していない・覚えていない",
}
"""問1：この記述は，あなたの使用条件での経験と一致するか."""

DEPENDS = {
    "scene": "使用場面・環境",
    "period": "使用した期間",
    "usage": "使い方・設定",
    "person": "使用する人の特性",
}
"""問2：使用条件によって結果が異なると思うか．当てはまる条件の種類を複数選べる."""

CONDITION_FIELDS = {
    "period": "使用した期間",
    "scene": "主な使用場面と環境",
    "usage": "主な使い方と設定",
}
"""使用経験者が入力する使用条件．値は計画ごとの一覧から選ぶ．個人を特定できない粒度にする."""

Q1_TEXT = "この記述は，あなたの使用条件での経験と一致しますか．"
Q2_TEXT = "使用条件によって結果が異なると思いますか（任意）．当てはまる条件の種類をすべて選んでください．"

REFLECTION_QUESTIONS = {
    "missing": "選択肢では表せなかったことはありましたか．あれば書いてください．",
    "hard": "答えるときに，迷ったことや答えにくかったことがあれば書いてください．",
    "unwritten": "レビューに書かれていなかった経験で，購入を考えている人に伝えたいことがあれば書いてください．",
}
REFLECTION_MAX_CHARS = 600

OWNER_METHODS = ("role", "reactions")
OWNER_METHOD_LABELS_JA = {
    "role": "立場別の反応（提案）",
    "reactions": "汎用の反応（先行研究の6種類）",
}
"""第一段階で使用経験者が使う方式．本実験は立場別の反応だけを使う．汎用の反応は，研究2と
対称な比較を予備調査で試すために置く（反応の対象は文のまま）．自由記述は独立した方式にせず，
事後の振り返りの設問（unwritten）と，立場別の反応の画面の「レビューに書かれていないこと」の
入口で集める．第二段階の表示（D2，D3）は立場別の反応からしか作れないので，群（表示群・
基準群）は立場別の反応の参加者だけに割り付ける．
"""
TARGET_UNITS = ("mention", "sentence")
OTHER_TOPIC = "ほかのトピック"
COMMENT_MAX_CHARS = 300

DISPLAYS = ("D1", "D2", "D3")
DISPLAY_LABELS_JA = {
    "D1": "「役に立った」の件数",
    "D2": "使用経験者の反応の件数",
    "D3": "使用経験者の反応の件数と，使用条件ごとの内訳",
}
ANSWERS = {"holds": "成り立つ", "not_holds": "成り立たない", "unknown": "判断できない"}
CONFIDENCE = {1: "まったく自信がない", 2: "あまり自信がない", 3: "どちらともいえない", 4: "やや自信がある", 5: "とても自信がある"}

REFERENCE_MIN_N = 5
REFERENCE_SHARE = 0.7
"""基準の判断を定める条件の初期値．予備調査の後，本実験の前に固定する."""


# --- 計画（第一段階） ----------------------------------------------------------


def _check_conditions(conditions: dict[str, list[str]], match_on: str) -> dict[str, list[str]]:
    """使用条件の選択肢を確かめる．空なら使用条件を尋ねない計画（A1の主評価．T15）."""
    if not conditions:
        return {}
    out = {}
    for field, label in CONDITION_FIELDS.items():
        values = [str(v).strip() for v in conditions.get(field, [])]
        if not values or any(not v for v in values) or len(set(values)) != len(values):
            raise TrialError(f"使用条件「{label}」の選択肢を，空にせず重複させずに指定する")
        out[field] = values
    if set(conditions) - set(CONDITION_FIELDS):
        raise TrialError(f"使用条件にない項目: {sorted(set(conditions) - set(CONDITION_FIELDS))}")
    if match_on not in CONDITION_FIELDS:
        raise TrialError(f"照合に使う使用条件は {', '.join(CONDITION_FIELDS)} のいずれか")
    return out


def create_owner_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    material_id: str,
    conditions: dict[str, list[str]],
    match_on: str = "scene",
    note: str = "",
    usage_questions: list[dict[str, str]] | None = None,
    target_unit: str = "mention",
) -> str:
    """第一段階の計画を作る．見せるレビュー，文の区切り，言及，記述のないトピックを固定する.

    target_unit は立場別の反応の対象の単位である．mention（既定）は研究2と同じ言及を対象にし，
    レビューごとのトピックのボタンで強調して選ぶ．汎用の反応の対象は単位によらず文である．
    """
    from .targets import absent_topics_of, mentions_of

    conditions = _check_conditions(conditions, match_on)
    if target_unit not in TARGET_UNITS:
        raise TrialError(f"反応の対象の単位は {', '.join(TARGET_UNITS)} のいずれか")
    questions = []
    for q in usage_questions or []:
        key, text = str(q.get("key", "")).strip(), str(q.get("text", "")).strip()
        if not key or not text or key in {v["key"] for v in questions}:
            raise TrialError("使用確認の質問には重複しないkeyと，空でないtextを指定する")
        questions.append({"key": key, "text": text})
    material = conn.execute("SELECT * FROM material WHERE id = ?", (material_id,)).fetchone()
    if material is None:
        raise TrialError(f"商品がない: {material_id}")
    experiment_id = content_id("exp", name)
    if conn.execute("SELECT 1 FROM owner_plan WHERE experiment_id = ?", (experiment_id,)).fetchone():
        raise TrialError(f"同じ名前の計画がすでにある: {name}")
    reviews = [
        dict(d)
        for d in conn.execute(
            "SELECT id, external_id, rating, posted_at, text, ord FROM document "
            "WHERE material_id = ? AND scope = '' AND kind = 'review' ORDER BY ord",
            (material_id,),
        )
    ]
    spans = [
        dict(s)
        for s in conn.execute(
            "SELECT s.id, s.document_id, s.ord, s.start, s.\"end\" AS \"end\" FROM span s "
            "JOIN document d ON d.id = s.document_id "
            "WHERE d.material_id = ? AND d.scope = '' AND d.kind = 'review' ORDER BY d.ord, s.ord",
            (material_id,),
        )
    ]
    mentions = mentions_of(conn, material_id) if target_unit == "mention" else []
    if target_unit == "mention" and not mentions:
        raise TrialError("言及を反応の対象にする計画だが，商品に言及がない（study mentions で取り込む）")
    if target_unit == "mention":
        from .targets import require_full_coverage

        require_full_coverage(conn, material_id)
    payload = {
        "kind": "owner_page",
        "target_unit": target_unit,
        "mentions": mentions,
        "absent_topics": absent_topics_of(conn, material_id) if target_unit == "mention" else [],
        "material": {
            "id": material["id"],
            "name": material["name"],
            "category": material["category"],
            "spec_text": material["spec_text"],
            "description": material["description"],
            "edited": bool(material["edited"]),
        },
        "reviews": reviews,
        "spans": spans,
        "usage_questions": questions,
    }
    body = db.jdump(payload)
    snapshot_id = content_id("snp", experiment_id, material_id, checksum(body))
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone():
            db.insert(conn, "experiment", {"id": experiment_id, "name": name, "note": note, "created_at": db.now()})
        db.insert(
            conn,
            "snapshot",
            {
                "id": snapshot_id,
                "experiment_id": experiment_id,
                "material_id": material_id,
                "label": f"{name}：使用経験者に見せるレビュー",
                "payload": body,
                "checksum": checksum(body),
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "owner_plan",
            {
                "experiment_id": experiment_id,
                "material_id": material_id,
                "snapshot_id": snapshot_id,
                "conditions": db.jdump(conditions),
                "match_on": match_on,
                "target_unit": target_unit,
                "created_at": db.now(),
            },
        )
    return experiment_id


def owner_plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM owner_plan WHERE experiment_id = ?", (experiment_id,)).fetchone()
    if row is None:
        raise TrialError(f"研究1の計画がない: {experiment_id}")
    experiment = conn.execute("SELECT * FROM experiment WHERE id = ?", (experiment_id,)).fetchone()
    return {
        **dict(row),
        "name": experiment["name"],
        "conditions": db.jload(row["conditions"], {}),
    }


def owner_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.material_id, "
            "(SELECT COUNT(*) FROM owner_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN owner_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


def _page_from_snapshot(conn: sqlite3.Connection, snapshot_id: str) -> dict[str, Any]:
    snap = conn.execute("SELECT * FROM snapshot WHERE id = ?", (snapshot_id,)).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定したレビューが見つからないか，内容が保存時と一致しない")
    payload = db.jload(snap["payload"], {})
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for span in payload["spans"]:
        by_doc.setdefault(span["document_id"], []).append(span)
    reviews = []
    for doc in payload["reviews"]:
        sentences = [
            {"id": s["id"], "text": doc["text"][s["start"] : s["end"]]}
            for s in sorted(by_doc.get(doc["id"], []), key=lambda x: x["ord"])
        ]
        reviews.append({**doc, "sentences": sentences})
    from .trial import spec_rows

    material = payload["material"]
    ratings = [r["rating"] for r in reviews if r.get("rating")]
    unit = payload.get("target_unit", "sentence")
    by_id = {r["id"]: r for r in reviews}
    mentions = {}
    for m in payload.get("mentions") or []:
        mentions[m["id"]] = {
            **m,
            "target_text": "…".join(r["text"] for r in m["targets"]),
            "context_text": "…".join(r["text"] for r in m["contexts"]),
        }
    sentence_text = {s["id"]: s["text"] for r in reviews for s in r["sentences"]}
    sentence_review = {s["id"]: r for r in reviews for s in r["sentences"]}
    if unit == "mention":
        role_text = {mid: m["target_text"] for mid, m in mentions.items()}
        role_review = {mid: by_id[m["document_id"]] for mid, m in mentions.items() if m["document_id"] in by_id}
    else:
        role_text, role_review = sentence_text, sentence_review
    return {
        "target_unit": unit,
        "mentions": mentions,
        "absent_topics": payload.get("absent_topics") or [],
        "role_text": role_text,
        "role_review": role_review,
        "material": material,
        "spec_rows": spec_rows(material.get("spec_text") or ""),
        "description_paragraphs": [p.strip() for p in (material.get("description") or "").split("\n") if p.strip()],
        "rating_average": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "rating_count": len(ratings),
        "reviews": reviews,
        "sentence_text": sentence_text,
        "sentence_review": sentence_review,
        "usage_questions": payload.get("usage_questions", []),
    }


# --- 招待とセッション（第一段階） ---------------------------------------------------


def _code_hash(code: str) -> str:
    return checksum(f"owner-invite:{code}")


def create_owner_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
    method: str = "role",
) -> str:
    owner_plan(conn, experiment_id)
    if method not in OWNER_METHODS:
        raise TrialError(f"方式は {', '.join(OWNER_METHODS)} のいずれか")
    require_open(conn, experiment_id, "owner")
    code = code or secrets.token_urlsafe(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_invite",
            {
                "id": random_id("oiv"),
                "code_hash": _code_hash(code),
                "experiment_id": experiment_id,
                "method": method,
                "label": label,
                "reusable": int(reusable),
                "created_at": db.now(),
            },
        )
    return code


def start_owner_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM owner_invite WHERE code_hash = ?", (_code_hash(code.strip()),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM owner_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1", (invite["id"],)
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "owner")
    session_id = random_id("oss")
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "method": invite["method"],
                "grp": None,
                "stratum": "",
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_owner_session(conn, session_id)


def get_owner_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM owner_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _log(conn: sqlite3.Connection, session_id: str, name: str, payload: dict[str, Any] | None = None) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_event",
            {
                "id": random_id("oev"),
                "session_id": session_id,
                "name": name,
                "payload": db.jdump(payload or {}),
                "created_at": db.now(),
            },
        )


def _event_time(conn: sqlite3.Connection, session_id: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM owner_event WHERE session_id = ? AND name = ? ORDER BY rowid LIMIT 1",
        (session_id, name),
    ).fetchone()
    return row["created_at"] if row else None


OWNER_STEPS = ("conditions", "task", "reflection", "done")


def collects_conditions(plan: dict[str, Any]) -> bool:
    """使用条件を尋ねる計画か．尋ねない計画では，使用確認の質問だけを最初に出す（なければ省く）."""
    return bool(plan["conditions"])


def _setup_done(conn: sqlite3.Connection, session_id: str, plan: dict[str, Any]) -> bool:
    if collects_conditions(plan):
        return base_condition(conn, session_id) is not None
    if _page_from_snapshot(conn, plan["snapshot_id"])["usage_questions"]:
        return _event_time(conn, session_id, "usage_answers") is not None
    return True


def owner_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_owner_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _setup_done(conn, session_id, owner_plan(conn, session["experiment_id"])):
        return "conditions"
    if not _event_time(conn, session_id, "task_confirmed"):
        return "task"
    return "reflection"


def _require(conn: sqlite3.Connection, session_id: str, *steps: str) -> sqlite3.Row:
    step = owner_step(conn, session_id)
    if step not in steps:
        raise TrialError(f"いまはこの操作はできない（現在：{step}）")
    return get_owner_session(conn, session_id)


def owner_page(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    plan = owner_plan(conn, session["experiment_id"])
    return {**_page_from_snapshot(conn, plan["snapshot_id"]), "plan": plan}


def _check_values(plan: dict[str, Any], values: dict[str, str]) -> dict[str, str]:
    if not collects_conditions(plan):
        return {}
    out = {}
    for field, label in CONDITION_FIELDS.items():
        value = str(values.get(field, "")).strip()
        if value not in plan["conditions"][field]:
            raise TrialError(f"「{label}」を選択肢から選んでください")
        out[field] = value
    return out


def _assign_group(conn: sqlite3.Connection, experiment_id: str, stratum: str) -> str:
    """書き込みトランザクション内で，条件別の割付人数を均衡させる.

    招待を開いた順と条件を保存する順は異なるため，セッションの作成順は使わない．
    """
    assigned = [
        r["grp"]
        for r in conn.execute(
            "SELECT grp FROM owner_session WHERE experiment_id = ? AND stratum = ? AND grp IS NOT NULL "
            "ORDER BY rowid",
            (experiment_id, stratum),
        )
    ]
    if assigned.count("display") != assigned.count("reference"):
        return "display" if assigned.count("display") < assigned.count("reference") else "reference"
    return random.SystemRandom().choice(("display", "reference"))


def usage_answers(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """使用に関する確認質問への回答．真偽の自動判定は行わない."""
    row = conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'usage_answers' ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return db.jload(row["payload"], {}) if row else {}


def save_conditions(
    conn: sqlite3.Connection, session_id: str, values: dict[str, str],
    *, usage_responses: dict[str, str] | None = None,
) -> None:
    """全体の使用条件を保存する．初めて保存したときに群を割り付ける."""
    session = _require(conn, session_id, "conditions", "task")
    plan = owner_plan(conn, session["experiment_id"])
    checked = _check_values(plan, values)
    questions = _page_from_snapshot(conn, plan["snapshot_id"])["usage_questions"]
    responses = usage_answers(conn, session_id) if usage_responses is None else usage_responses
    responses = {q["key"]: str(responses.get(q["key"], "")).strip() for q in questions}
    if any(not value or len(value) > REFLECTION_MAX_CHARS for value in responses.values()):
        raise TrialError(f"使用に関する確認の質問に，それぞれ1〜{REFLECTION_MAX_CHARS}文字で回答してください")
    if not collects_conditions(plan):
        # 使用条件を尋ねない計画：使用確認の回答だけを残す．群の割り付け（A2の表示群・基準群）もしない．
        if questions:
            with db.transaction(conn):
                db.insert(
                    conn, "owner_event",
                    {"id": random_id("oev"), "session_id": session_id, "name": "usage_answers",
                     "payload": db.jdump(responses), "created_at": db.now()},
                )
        return
    with db.transaction(conn):
        # 条件の保存と割付を一緒に確定する．別の参加者の同時保存が割り込まないようにする．
        session = _require(conn, session_id, "conditions", "task")
        # 修正前の版7には文ごとの条件を保存していない反応がある．初期値変更の前に保護する．
        per_span = sentence_conditions(conn, session_id)
        for span_id, reaction in current_reactions(conn, session_id).items():
            if span_id not in per_span:
                db.insert(
                    conn, "owner_condition",
                    {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id,
                     **reaction["condition"], "created_at": db.now()},
                )
        if session["grp"] is None and session["method"] == "role":
            stratum = checked[plan["match_on"]]
            grp = _assign_group(conn, session["experiment_id"], stratum)
            conn.execute(
                "UPDATE owner_session SET grp = ?, stratum = ? WHERE id = ? AND grp IS NULL",
                (grp, stratum, session_id),
            )
        db.insert(
            conn,
            "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": None, **checked, "created_at": db.now()},
        )
        db.insert(
            conn, "owner_event",
            {"id": random_id("oev"), "session_id": session_id, "name": "conditions_saved",
             "payload": db.jdump(checked), "created_at": db.now()},
        )
        if questions:
            db.insert(
                conn, "owner_event",
                {"id": random_id("oev"), "session_id": session_id, "name": "usage_answers",
                 "payload": db.jdump(responses), "created_at": db.now()},
            )


def base_condition(conn: sqlite3.Connection, session_id: str) -> dict[str, str] | None:
    row = conn.execute(
        "SELECT * FROM owner_condition WHERE session_id = ? AND span_id IS NULL ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return {f: row[f] for f in CONDITION_FIELDS} if row else None


def set_sentence_condition(
    conn: sqlite3.Connection, session_id: str, span_id: str, values: dict[str, str]
) -> None:
    """その対象（言及か文）について思い浮かべた経験の使用条件を，全体の使用条件から変える."""
    session = _require(conn, session_id, "task")
    page = owner_page(conn, session)
    if span_id not in page["role_text"] and span_id not in page["sentence_text"]:
        raise TrialError("このページの反応の対象ではない")
    if not collects_conditions(page["plan"]):
        raise TrialError("この計画では使用条件を尋ねない")
    checked = _check_values(page["plan"], values)
    with db.transaction(conn):
        db.insert(
            conn,
            "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id, **checked, "created_at": db.now()},
        )


def sentence_conditions(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, str]]:
    """文ごとに保存した使用条件．反応保存時の初期値と，個別に直した値を含む."""
    out: dict[str, dict[str, str]] = {}
    for row in conn.execute(
        "SELECT * FROM owner_condition WHERE session_id = ? AND span_id IS NOT NULL ORDER BY rowid",
        (session_id,),
    ):
        out[row["span_id"]] = {f: row[f] for f in CONDITION_FIELDS}
    return out


def mark_task_shown(conn: sqlite3.Connection, session_id: str) -> None:
    if not _event_time(conn, session_id, "task_shown"):
        _log(conn, session_id, "task_shown")


def mark_brief_shown(conn: sqlite3.Connection, session_id: str) -> None:
    """課題の指示を最初に出した時刻を残す."""
    if not _event_time(conn, session_id, "brief_shown"):
        _log(conn, session_id, "brief_shown")


def brief_done(conn: sqlite3.Connection, session_id: str) -> bool:
    """指示を読んだ操作をしたか．するまで商品ページとレビューを表示しない."""
    return _event_time(conn, session_id, "brief_done") is not None


def complete_brief(conn: sqlite3.Connection, session_id: str) -> None:
    """指示を読んだ操作．この時点でレビューを表示するので，課題の開始時刻もここで残す."""
    if not brief_done(conn, session_id):
        _log(conn, session_id, "brief_done")
    mark_task_shown(conn, session_id)


def save_reaction(
    conn: sqlite3.Connection,
    session_id: str,
    span_id: str,
    consistency: str,
    depends: list[str],
    *,
    condition: dict[str, str] | None = None,
) -> None:
    """反応とその時点の条件を一緒に保存する．問1を空にすると反応を取り消す.

    全体の初期値を後で変えても，保存済みの経験報告の条件は変更しない．
    """
    session = _require(conn, session_id, "task")
    if session["method"] != "role":
        raise TrialError("この方式では使えない操作である")
    page = owner_page(conn, session)
    if span_id not in page["role_text"]:
        raise TrialError("このページの反応の対象ではない")
    if consistency and consistency not in CONSISTENCY:
        raise TrialError("問1の答えが不正である")
    chosen = [d for d in DEPENDS if d in set(depends)]
    if len(chosen) != len(set(depends)):
        raise TrialError("問2の条件の種類が不正である")
    if not consistency and chosen:
        raise TrialError("問2だけを答えることはできない．問1も選んでください")
    checked = _check_values(page["plan"], condition) if condition is not None else None
    with db.transaction(conn):
        _require(conn, session_id, "task")
        effective = checked or sentence_conditions(conn, session_id).get(span_id) or base_condition(conn, session_id)
        if consistency and effective:
            db.insert(
                conn, "owner_condition",
                {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id,
                 **effective, "created_at": db.now()},
            )
        db.insert(
            conn,
            "owner_reaction",
            {
                "id": random_id("orc"),
                "session_id": session_id,
                "span_id": span_id,
                "consistency": consistency,
                "depends": ",".join(chosen),
                "created_at": db.now(),
            },
        )


def current_reactions(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, Any]]:
    """文ごとの現在の反応と，対応づけた使用条件."""
    latest: dict[str, sqlite3.Row] = {}
    for row in conn.execute(
        "SELECT * FROM owner_reaction WHERE session_id = ? ORDER BY rowid", (session_id,)
    ):
        latest[row["span_id"]] = row
    base = base_condition(conn, session_id) or {}
    per_span = sentence_conditions(conn, session_id)
    return {
        span_id: {
            "consistency": row["consistency"],
            "depends": [d for d in row["depends"].split(",") if d],
            "condition": per_span.get(span_id, base),
            "condition_changed": per_span.get(span_id, base) != base,
        }
        for span_id, row in latest.items()
        if row["consistency"]
    }


def _note_target(conn: sqlite3.Connection, session_id: str, span_id: str, method: str) -> sqlite3.Row:
    session = _require(conn, session_id, "task")
    if session["method"] != method:
        raise TrialError("この方式では使えない操作である")
    if span_id not in owner_page(conn, session)["sentence_text"]:
        raise TrialError("このページのレビューの文ではない")
    return session


def _note_condition(conn: sqlite3.Connection, session_id: str, span_id: str) -> None:
    """記録した時点の使用条件を，文ごとの条件として残す（立場別の反応と同じ扱い）."""
    effective = sentence_conditions(conn, session_id).get(span_id) or base_condition(conn, session_id)
    if effective:
        db.insert(
            conn, "owner_condition",
            {"id": random_id("ocd"), "session_id": session_id, "span_id": span_id, **effective, "created_at": db.now()},
        )


def set_generic_reaction(conn: sqlite3.Connection, session_id: str, span_id: str, reaction: str, on: bool) -> None:
    """汎用の反応（先行研究の6種類）を付ける・外す．一つの文に複数付けられる."""
    from .trial import REACTIONS

    _note_target(conn, session_id, span_id, "reactions")
    if reaction not in REACTIONS:
        raise TrialError("反応の種類が不正である")
    if (reaction in current_notes(conn, session_id)["reactions"].get(span_id, set())) == on:
        return
    with db.transaction(conn):
        if on:
            _note_condition(conn, session_id, span_id)
        db.insert(
            conn, "owner_note",
            {"id": random_id("ont"), "session_id": session_id, "span_id": span_id, "kind": "reaction",
             "action": "add" if on else "remove", "value": reaction, "text": "", "created_at": db.now()},
        )


def add_unwritten(conn: sqlite3.Connection, session_id: str, topic: str, text: str) -> str:
    """レビューに書かれていない事柄について，自分の経験を書く（立場別の反応の画面の入口）.

    トピックは，記述のないトピック（研究者が原文を確かめたもの）か「ほかのトピック」である．「ほかのトピック」の
    ときは，本文の先頭に何についての経験かを書いてもらう．記録した時点の全体の使用条件を残す．
    """
    session = _require(conn, session_id, "task")
    if session["method"] != "role":
        raise TrialError("この方式では使えない操作である")
    page = owner_page(conn, session)
    if topic != OTHER_TOPIC and topic not in page["absent_topics"]:
        raise TrialError("記述のないトピックから選んでください")
    body = text.strip()
    if not body:
        raise TrialError("経験の内容が空である")
    if len(body) > COMMENT_MAX_CHARS:
        raise TrialError(f"1件は{COMMENT_MAX_CHARS}文字までにする")
    note_id = random_id("ont")
    with db.transaction(conn):
        db.insert(
            conn, "owner_note",
            {"id": note_id, "session_id": session_id, "span_id": None, "topic": topic, "kind": "unwritten",
             "action": "add", "value": db.jdump(base_condition(conn, session_id) or {}), "text": body,
             "created_at": db.now()},
        )
    return note_id


def remove_unwritten(conn: sqlite3.Connection, session_id: str, note_id: str) -> None:
    _require(conn, session_id, "task")
    items = {n["id"]: n for n in current_notes(conn, session_id)["unwritten"]}
    if note_id not in items:
        raise TrialError("取り消す記録が見つからない")
    db.insert(
        conn, "owner_note",
        {"id": random_id("ont"), "session_id": session_id, "span_id": None, "topic": items[note_id]["topic"],
         "kind": "unwritten", "action": "remove", "value": note_id, "text": "", "created_at": db.now()},
    )


def active_unwritten_topic(conn: sqlite3.Connection, session_id: str) -> str:
    row = conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'unwritten_topic' ORDER BY rowid DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_unwritten_topic(conn: sqlite3.Connection, session_id: str, topic: str) -> None:
    session = _require(conn, session_id, "task")
    if topic and topic != OTHER_TOPIC and topic not in owner_page(conn, session)["absent_topics"]:
        raise TrialError("記述のないトピックから選んでください")
    _log(conn, session_id, "unwritten_topic", {"topic": topic})


def active_review_topics(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """レビューごとに選んだトピック（研究2の立場別の反応と同じ操作）."""
    out: dict[str, str] = {}
    for row in conn.execute(
        "SELECT payload FROM owner_event WHERE session_id = ? AND name = 'review_topic' ORDER BY rowid", (session_id,)
    ):
        payload = db.jload(row["payload"], {})
        out[str(payload.get("review", ""))] = str(payload.get("topic", ""))
    return out


def set_review_topic(conn: sqlite3.Connection, session_id: str, review_id: str, topic: str) -> None:
    from .trial import review_topics

    session = _require(conn, session_id, "task")
    page = owner_page(conn, session)
    if review_id not in {r["id"] for r in page["reviews"]}:
        raise TrialError("このページのレビューではない")
    if topic and topic not in review_topics(page).get(review_id, []):
        raise TrialError("このレビューに言及のないトピックである")
    _log(conn, session_id, "review_topic", {"review": review_id, "topic": topic})


def current_notes(conn: sqlite3.Connection, session_id: str) -> dict[str, dict[str, Any]]:
    """自由記述のコメントと汎用の反応の現在の状態（文ごと）."""
    reactions: dict[str, set[str]] = {}
    comments: dict[str, list[dict[str, str]]] = {}
    unwritten: list[dict[str, str]] = []
    removed: set[str] = set()
    rows = conn.execute("SELECT * FROM owner_note WHERE session_id = ? ORDER BY rowid", (session_id,)).fetchall()
    for row in rows:
        if row["kind"] in ("comment", "unwritten") and row["action"] == "remove":
            removed.add(row["value"])
    for row in rows:
        if row["kind"] == "reaction":
            keys = reactions.setdefault(row["span_id"], set())
            (keys.add if row["action"] == "add" else keys.discard)(row["value"])
        elif row["action"] == "add" and row["id"] not in removed:
            if row["kind"] == "unwritten":
                unwritten.append({"id": row["id"], "topic": row["topic"], "text": row["text"]})
            else:
                comments.setdefault(row["span_id"], []).append({"id": row["id"], "text": row["text"]})
    return {"reactions": {k: v for k, v in reactions.items() if v}, "comments": comments, "unwritten": unwritten}


def answered_spans(conn: sqlite3.Connection, session: sqlite3.Row) -> set[str]:
    """記録のある文．方式によらず，答えた文の数として数える."""
    if session["method"] == "role":
        return set(current_reactions(conn, session["id"]))
    notes = current_notes(conn, session["id"])
    return set(notes["reactions"]) | set(notes["comments"])


def confirm_owner_task(conn: sqlite3.Connection, session_id: str) -> None:
    session = _require(conn, session_id, "task")
    _log(conn, session_id, "task_confirmed", {"method": session["method"], "answered": len(answered_spans(conn, session))})


def save_owner_reflection(conn: sqlite3.Connection, session_id: str, values: dict[str, str]) -> None:
    """振り返り（任意の自由記述）を保存し，セッションを終える."""
    _require(conn, session_id, "reflection")
    rows = []
    for key, value in values.items():
        if key not in REFLECTION_QUESTIONS:
            raise TrialError(f"質問にない項目: {key}")
        value = str(value).strip()
        if len(value) > REFLECTION_MAX_CHARS:
            raise TrialError(f"1つの欄は{REFLECTION_MAX_CHARS}文字までにする")
        if value:
            rows.append((key, value))
    with db.transaction(conn):
        for key, value in rows:
            db.insert(
                conn,
                "owner_answer",
                {"id": random_id("oan"), "session_id": session_id, "question": key, "value": value, "created_at": db.now()},
            )
    _log(conn, session_id, "reflection_done")
    conn.execute(
        "UPDATE owner_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.now(), session_id)
    )


# --- 第一段階の集計 ------------------------------------------------------------


def owner_rows(
    conn: sqlite3.Connection, experiment_id: str, *, group: str | None = None, finished_only: bool = True
) -> list[dict[str, Any]]:
    """使用経験者1人 × 文1つごとの反応．分析（仮説1）と書き出しに使う."""
    plan = owner_plan(conn, experiment_id)
    out = []
    for session in conn.execute(
        "SELECT * FROM owner_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        if finished_only and not session["ended_at"]:
            continue
        if group and session["grp"] != group:
            continue
        for span_id, r in current_reactions(conn, session["id"]).items():
            out.append(
                {
                    "session_id": session["id"],
                    "group": session["grp"],
                    "span_id": span_id,
                    "consistency": r["consistency"],
                    "depends": r["depends"],
                    "condition_changed": r["condition_changed"],
                    **{f"condition_{f}": r["condition"].get(f, "") for f in CONDITION_FIELDS},
                    "match_value": r["condition"].get(plan["match_on"], ""),
                }
            )
    return out


def aggregate(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """文ごとの集計．問1の件数，問2の件数と種類の内訳，照合に使う条件の値ごとの問1の件数."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        a = out.setdefault(
            r["span_id"],
            {"counts": Counter(), "depends": 0, "depends_types": Counter(), "by_condition": {}},
        )
        a["counts"][r["consistency"]] += 1
        if r["depends"]:
            a["depends"] += 1
            a["depends_types"].update(r["depends"])
        if r["consistency"] != "not_experienced":
            a["by_condition"].setdefault(r["match_value"], Counter())[r["consistency"]] += 1
    return {
        span: {
            "counts": {k: a["counts"].get(k, 0) for k in CONSISTENCY},
            "depends": a["depends"],
            "depends_types": {k: a["depends_types"][k] for k in DEPENDS if a["depends_types"][k]},
            "by_condition": {
                value: {"consistent": c.get("consistent", 0), "inconsistent": c.get("inconsistent", 0)}
                for value, c in sorted(a["by_condition"].items())
            },
        }
        for span, a in out.items()
    }


def _pairs(n: int) -> int:
    return n * (n - 1) // 2


def _disagreement(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """文ごとの，同じ使用条件の組と異なる使用条件の組の不一致率と，「条件によって異なる」の付与率.

    rows の各要素は owner（元の使用経験者の識別子）を持つ．同じ使用経験者どうしの組
    （再標本化で重複したもの）は数えない．同じ使用経験者の組は必ず答えが同じで，使用条件も
    同じなので，同じ使用条件の組の数からだけ引けばよい．組を一つずつ作らず，件数から求める．
    """
    by_span: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_span.setdefault(r["span_id"], []).append(r)
    out = {}
    for span_id, group in by_span.items():
        answered = [r for r in group if r["consistency"] != "not_experienced"]
        by_value: dict[str, Counter] = {}
        owners: dict[str, Counter] = {}
        for r in answered:
            by_value.setdefault(r["match_value"], Counter())[r["consistency"]] += 1
            owners.setdefault(r["match_value"], Counter())[r["owner"]] += 1
        c_all = sum(c["consistent"] for c in by_value.values())
        i_all = sum(c["inconsistent"] for c in by_value.values())
        within_dis = sum(c["consistent"] * c["inconsistent"] for c in by_value.values())
        within_pairs = sum(
            _pairs(sum(c.values())) - sum(_pairs(k) for k in owners[v].values()) for v, c in by_value.items()
        )
        between_pairs = _pairs(len(answered)) - sum(_pairs(sum(c.values())) for c in by_value.values())
        between_dis = c_all * i_all - within_dis
        out[span_id] = {
            "respondents": len(group),
            "answered": len(answered),
            "depends_rate": sum(1 for r in group if r["depends"]) / len(group) if group else None,
            "within_pairs": within_pairs,
            "between_pairs": between_pairs,
            "within_disagreement": within_dis / within_pairs if within_pairs else None,
            "between_disagreement": between_dis / between_pairs if between_pairs else None,
        }
    for v in out.values():
        w, b = v["within_disagreement"], v["between_disagreement"]
        v["excess"] = b - w if w is not None and b is not None else None
    return out


def _slope(points: list[tuple[float, float]]) -> float | None:
    if len(points) < 2:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx


def h1_analysis(
    conn: sqlite3.Connection, experiment_id: str, *, bootstrap: int = 1000, seed: int = 0
) -> dict[str, Any]:
    """仮説1：「条件によって異なる」の付与率が高い文ほど，異なる使用条件の組の不一致率が
    同じ使用条件の組の不一致率を上回る程度（excess）が大きいか.

    文ごとの excess を付与率に回帰した傾きを求める．同じ使用経験者を含む組は独立で
    ないので，使用経験者と文の両方を単位として再標本化し，傾きの95%区間と片側の
    p 値（傾きが0以下になった割合）を求める．
    """
    rows = [{**r, "owner": r["session_id"]} for r in owner_rows(conn, experiment_id)]
    per_span = _disagreement(rows)
    points = [
        (v["depends_rate"], v["excess"]) for v in per_span.values() if v["excess"] is not None
    ]
    observed = _slope(points)
    owners = sorted({r["owner"] for r in rows})
    spans = sorted(per_span)
    rng = random.Random(seed)
    slopes = []
    cell = {(r["owner"], r["span_id"]): r for r in rows}
    for _ in range(bootstrap if owners and spans else 0):
        picked_spans = [rng.choice(spans) for _ in spans]
        picked_owners = [rng.choice(owners) for _ in owners]
        sample = []
        for k, span_id in enumerate(picked_spans):
            for owner in picked_owners:
                r = cell.get((owner, span_id))
                if r is not None:
                    sample.append({**r, "span_id": f"{span_id}#{k}"})
        stats = _disagreement(sample)
        s = _slope([(v["depends_rate"], v["excess"]) for v in stats.values() if v["excess"] is not None])
        if s is not None:
            slopes.append(s)
    slopes.sort()
    ci = (
        (round(slopes[int(0.025 * len(slopes))], 4), round(slopes[min(int(0.975 * len(slopes)), len(slopes) - 1)], 4))
        if slopes
        else None
    )
    return {
        "per_span": per_span,
        "sentences_used": len(points),
        "owners": len(owners),
        "slope": round(observed, 4) if observed is not None else None,
        "bootstrap": len(slopes),
        "ci95": ci,
        "p_one_sided": round(sum(1 for s in slopes if s <= 0) / len(slopes), 4) if slopes else None,
        "note": (
            "excess は，異なる使用条件の組の不一致率から同じ使用条件の組の不一致率を引いた値．"
            "「経験していない・覚えていない」は組に含めない．関連を調べるものであり，使用条件が"
            "原因であることは示さない．"
        ),
    }


def group_counts(conn: sqlite3.Connection, experiment_id: str) -> dict[str, dict[str, int]]:
    """照合に使う条件の値ごと，群ごとの人数（使用条件を入力した人）."""
    out: dict[str, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT stratum, grp, COUNT(*) AS n, SUM(ended_at IS NOT NULL) AS finished FROM owner_session "
        "WHERE experiment_id = ? AND grp IS NOT NULL GROUP BY stratum, grp",
        (experiment_id,),
    ):
        entry = out.setdefault(r["stratum"], {"display": 0, "reference": 0, "display_finished": 0, "reference_finished": 0})
        entry[r["grp"]] = r["n"]
        entry[f"{r['grp']}_finished"] = r["finished"]
    return out


def owner_time(conn: sqlite3.Connection, session_id: str) -> float | None:
    """レビューの初回表示から確定までの課題時間．純粋な入力時間ではない."""
    return _seconds(_event_time(conn, session_id, "task_shown"), _event_time(conn, session_id, "task_confirmed"))


def owner_session_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """反応0件・未完了者も含むセッションごとの時間と使用確認の回答."""
    owner_plan(conn, experiment_id)
    return [
        {"session_id": s["id"], "method": s["method"], "group": s["grp"], "stratum": s["stratum"],
         "finished": bool(s["ended_at"]), "task_sec": owner_time(conn, s["id"]),
         "reactions": len(answered_spans(conn, s)),
         "usage_answers": usage_answers(conn, s["id"])}
        for s in conn.execute("SELECT * FROM owner_session WHERE experiment_id = ? ORDER BY rowid", (experiment_id,))
    ]


# --- 第二段階 ---------------------------------------------------------------


def create_judge_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    owner_experiment_id: str,
    situations: list[dict[str, str]],
    span_ids: list[str] | None = None,
    helpful: dict[str, int] | None = None,
    min_n: int = REFERENCE_MIN_N,
    share: float = REFERENCE_SHARE,
    note: str = "",
) -> str:
    """第二段階の計画を作る．表示群の集計と，基準群の回答を固定する.

    `situations` の各要素は key，text（状況の文），condition（照合に使う使用条件の値）を持つ．
    `helpful` はレビューの external_id ごとの「役に立った」の件数（データセットの値）．
    省くと D1 は使わない．D1を使う場合は対象レビューすべての票数が必要である．
    `span_ids` を省くと，表示群の反応がある文をすべて使う．
    """
    plan = owner_plan(conn, owner_experiment_id)
    options = plan["conditions"][plan["match_on"]]
    keys = [str(s.get("key", "")).strip() for s in situations]
    if not situations or any(not k for k in keys) or len(set(keys)) != len(keys):
        raise TrialError("状況の key は空にせず，重複させない")
    for s in situations:
        if not str(s.get("text", "")).strip():
            raise TrialError(f"{s.get('key')}：状況の文が空である")
        if s.get("condition") not in options:
            raise TrialError(f"{s.get('key')}：condition は照合に使う使用条件の選択肢から選ぶ（{', '.join(options)}）")
    if not 1 <= int(min_n) or not 0.5 < float(share) <= 1:
        raise TrialError("min_n は1以上，share は0.5より大きく1以下にする")
    page = _page_from_snapshot(conn, plan["snapshot_id"])
    display_rows = owner_rows(conn, owner_experiment_id, group="display")
    display_sessions = sorted({r["session_id"] for r in display_rows})
    agg = aggregate(display_rows)
    targets = list(span_ids) if span_ids else [s for s in page["role_text"] if s in agg]
    if not targets:
        raise TrialError("判断してもらう文がない（表示群の反応がまだない）")
    unknown = [s for s in targets if s not in page["role_text"]]
    if unknown:
        raise TrialError(f"このページのレビューの文ではない: {unknown}")
    if len(set(targets)) != len(targets):
        raise TrialError("判断してもらう文を重複させない")
    if helpful is not None:
        required = {page["role_review"][s]["external_id"] for s in targets}
        if required - helpful.keys():
            raise TrialError("D1の票数がないレビューがある．欠測を0件にせず，対象のレビューすべての票数を指定する")
        if any(type(helpful[k]) is not int or helpful[k] < 0 for k in required):
            raise TrialError("D1の票数は0以上の整数で指定する")
    displays = list(DISPLAYS) if helpful is not None else ["D2", "D3"]
    empty = {"counts": dict.fromkeys(CONSISTENCY, 0), "depends": 0, "depends_types": {}, "by_condition": {}}
    target_rows = []
    for span_id in targets:
        review = page["role_review"][span_id]
        target_rows.append(
            {
                "span_id": span_id,
                "text": page["role_text"][span_id],
                "review_id": review["id"],
                "review_text": review["text"],
                "helpful": helpful[review["external_id"]] if helpful is not None else None,
                "aggregate": agg.get(span_id, empty),
            }
        )
    payload = {
        "kind": "judge_page",
        "material": page["material"],
        "match_on": plan["match_on"],
        "targets": target_rows,
    }
    body = db.jdump(payload)
    experiment_id = content_id("exp", name)
    if conn.execute("SELECT 1 FROM judge_plan WHERE experiment_id = ?", (experiment_id,)).fetchone():
        raise TrialError(f"同じ名前の計画がすでにある: {name}")
    snapshot_id = content_id("snp", experiment_id, plan["material_id"], checksum(body))
    settings = {
        "situations": [{"key": k, "text": str(s["text"]).strip(), "condition": s["condition"]} for k, s in zip(keys, situations, strict=True)],
        "displays": displays,
        "min_n": int(min_n),
        "share": float(share),
        "display_sessions": display_sessions,
        # 表示だけでなく照合先も固定する．後から第一段階の回答が増えても得点を変えない．
        "reference_rows": owner_rows(conn, owner_experiment_id, group="reference"),
    }
    with db.transaction(conn):
        if not conn.execute("SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)).fetchone():
            db.insert(conn, "experiment", {"id": experiment_id, "name": name, "note": note, "created_at": db.now()})
        db.insert(
            conn,
            "snapshot",
            {
                "id": snapshot_id,
                "experiment_id": experiment_id,
                "material_id": plan["material_id"],
                "label": f"{name}：判断してもらう文と表示する集計",
                "payload": body,
                "checksum": checksum(body),
                "created_at": db.now(),
            },
        )
        db.insert(
            conn,
            "judge_plan",
            {
                "experiment_id": experiment_id,
                "owner_experiment_id": owner_experiment_id,
                "snapshot_id": snapshot_id,
                "settings": db.jdump(settings),
                "created_at": db.now(),
            },
        )
    return experiment_id


def judge_plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM judge_plan WHERE experiment_id = ?", (experiment_id,)).fetchone()
    if row is None:
        raise TrialError(f"研究1の第二段階の計画がない: {experiment_id}")
    snap = conn.execute("SELECT * FROM snapshot WHERE id = ?", (row["snapshot_id"],)).fetchone()
    if snap is None or checksum(snap["payload"]) != snap["checksum"]:
        raise TrialError("固定した集計が見つからないか，内容が保存時と一致しない")
    experiment = conn.execute("SELECT * FROM experiment WHERE id = ?", (experiment_id,)).fetchone()
    return {
        **dict(row),
        "name": experiment["name"],
        "settings": db.jload(row["settings"], {}),
        "page": db.jload(snap["payload"], {}),
    }


def judge_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.owner_experiment_id, "
            "(SELECT COUNT(*) FROM judge_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN judge_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )


def _judge_code_hash(code: str) -> str:
    return checksum(f"judge-invite:{code}")


def create_judge_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    display: str,
    situation: str,
    seq: int = 0,
    code: str | None = None,
    reusable: bool = False,
) -> str:
    plan = judge_plan(conn, experiment_id)
    if display not in plan["settings"]["displays"]:
        raise TrialError(f"この計画で使わない表示条件: {display}")
    if situation not in {s["key"] for s in plan["settings"]["situations"]}:
        raise TrialError(f"この計画にない状況: {situation}")
    require_open(conn, experiment_id, "judge")
    code = code or secrets.token_urlsafe(6)
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_invite",
            {
                "id": random_id("jiv"),
                "code_hash": _judge_code_hash(code),
                "experiment_id": experiment_id,
                "display": display,
                "situation": situation,
                "seq": seq,
                "reusable": int(reusable),
                "created_at": db.now(),
            },
        )
    return code


def create_judge_invites(
    conn: sqlite3.Connection, experiment_id: str, *, blocks: int = 1, seed: int | None = None
) -> list[dict[str, Any]]:
    """表示条件と状況の組をそろえた招待のまとまりを作る．まとまりの中の順は無作為."""
    plan = judge_plan(conn, experiment_id)
    if blocks < 1:
        raise TrialError("まとまりの数は1以上")
    start = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS n FROM judge_invite WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()["n"]
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    out = []
    for _ in range(blocks):
        block = [(d, s["key"]) for d in plan["settings"]["displays"] for s in plan["settings"]["situations"]]
        rng.shuffle(block)
        for display, situation in block:
            start += 1
            code = create_judge_invite(conn, experiment_id, display=display, situation=situation, seq=start)
            out.append({"seq": start, "code": code, "display": display, "situation": situation})
    return out


def start_judge_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    invite = conn.execute(
        "SELECT * FROM judge_invite WHERE code_hash = ?", (_judge_code_hash(code.strip()),)
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM judge_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1", (invite["id"],)
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "judge")
    session_id = random_id("jss")
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "display": invite["display"],
                "situation": invite["situation"],
                "started_at": db.now(),
                "ended_at": None,
            },
        )
    return get_judge_session(conn, session_id)


def get_judge_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM judge_session WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def _judge_log(conn: sqlite3.Connection, session_id: str, name: str) -> None:
    with db.transaction(conn):
        db.insert(
            conn,
            "judge_event",
            {"id": random_id("jev"), "session_id": session_id, "name": name, "payload": "{}", "created_at": db.now()},
        )


def _judge_event_time(conn: sqlite3.Connection, session_id: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM judge_event WHERE session_id = ? AND name = ? ORDER BY rowid LIMIT 1",
        (session_id, name),
    ).fetchone()
    return row["created_at"] if row else None


def judge_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_judge_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _judge_event_time(conn, session_id, "intro_done"):
        return "intro"
    return "task"


def complete_judge_intro(conn: sqlite3.Connection, session_id: str) -> None:
    if judge_step(conn, session_id) == "intro":
        _judge_log(conn, session_id, "intro_done")


def judge_view(conn: sqlite3.Connection, session: sqlite3.Row) -> dict[str, Any]:
    """購入検討者に見せる内容．表示条件ごとに，示す情報を変える."""
    plan = judge_plan(conn, session["experiment_id"])
    situation = next(s for s in plan["settings"]["situations"] if s["key"] == session["situation"])
    targets = []
    for t in plan["page"]["targets"]:
        a = t["aggregate"]
        info: dict[str, Any] = {"display": session["display"]}
        if session["display"] == "D1":
            info["helpful"] = t["helpful"]
        else:
            info["counts"] = a["counts"]
            info["depends"] = a["depends"]
            if session["display"] == "D3":
                info["by_condition"] = a["by_condition"]
                info["depends_types"] = {DEPENDS[k]: v for k, v in a["depends_types"].items()}
        targets.append({"span_id": t["span_id"], "text": t["text"], "review_text": t["review_text"], "info": info})
    return {
        "plan": plan,
        "situation": situation,
        "targets": targets,
        "material": plan["page"]["material"],
        "match_label": CONDITION_FIELDS[plan["page"]["match_on"]],
    }


def save_judgements(
    conn: sqlite3.Connection, session_id: str, answers: dict[str, tuple[str, int]]
) -> None:
    """すべての文の判断と確信度を保存し，セッションを終える."""
    if judge_step(conn, session_id) != "task":
        raise TrialError("いまはこの操作はできない")
    session = get_judge_session(conn, session_id)
    view = judge_view(conn, session)
    expected = {t["span_id"] for t in view["targets"]}
    if set(answers) != expected:
        raise TrialError("すべての文について判断してください")
    for answer, confidence in answers.values():
        if answer not in ANSWERS:
            raise TrialError("判断は「成り立つ」「成り立たない」「判断できない」から選ぶ")
        if int(confidence) not in CONFIDENCE:
            raise TrialError("確信度は1〜5で選ぶ")
    with db.transaction(conn):
        for span_id, (answer, confidence) in answers.items():
            db.insert(
                conn,
                "judgement",
                {
                    "id": random_id("jdg"),
                    "session_id": session_id,
                    "span_id": span_id,
                    "answer": answer,
                    "confidence": int(confidence),
                    "created_at": db.now(),
                },
            )
    _judge_log(conn, session_id, "task_confirmed")
    conn.execute("UPDATE judge_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (db.now(), session_id))


def reference_judgements(conn: sqlite3.Connection, experiment_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    """計画作成時の基準群の回答から，状況と同じ条件の文の基準を求める."""
    plan = judge_plan(conn, experiment_id)
    settings = plan["settings"]
    rows = settings.get("reference_rows")
    if rows is None:
        # 既存の版7の計画には保存されていない．作成時点で終了していた人に限定して復元する．
        eligible = {r["id"] for r in conn.execute(
            "SELECT id FROM owner_session WHERE experiment_id = ? AND ended_at <= ?",
            (plan["owner_experiment_id"], plan["created_at"]),
        )}
        rows = [r for r in owner_rows(conn, plan["owner_experiment_id"], group="reference")
                if r["session_id"] in eligible]
    out = {}
    for situation in settings["situations"]:
        for t in plan["page"]["targets"]:
            relevant = [
                r
                for r in rows
                if r["span_id"] == t["span_id"]
                and r["match_value"] == situation["condition"]
                and r["consistency"] != "not_experienced"
            ]
            n = len(relevant)
            consistent = sum(1 for r in relevant if r["consistency"] == "consistent")
            reference = None
            if n >= settings["min_n"]:
                if consistent / n >= settings["share"]:
                    reference = "holds"
                elif (n - consistent) / n >= settings["share"]:
                    reference = "not_holds"
            out[(situation["key"], t["span_id"])] = {
                "n": n,
                "consistent_share": round(consistent / n, 4) if n else None,
                "reference": reference,
            }
    return out


def judge_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """判断1件ごとの行．混合モデル（表示条件，参加者と文の変量効果）の分析に書き出す."""
    references = reference_judgements(conn, experiment_id)
    out = []
    for session in conn.execute(
        "SELECT * FROM judge_session WHERE experiment_id = ? ORDER BY started_at", (experiment_id,)
    ):
        for j in conn.execute(
            "SELECT * FROM judgement WHERE session_id = ? ORDER BY rowid", (session["id"],)
        ):
            ref = references[(session["situation"], j["span_id"])]
            out.append(
                {
                    "session_id": session["id"],
                    "display": session["display"],
                    "situation": session["situation"],
                    "span_id": j["span_id"],
                    "answer": j["answer"],
                    "confidence": j["confidence"],
                    "reference": ref["reference"] or "",
                    "reference_n": ref["n"],
                    "reference_share": ref["consistent_share"],
                    # 「判断できない」は不一致に数える．基準を定めない文は主分析から除く
                    "agree": (int(j["answer"] == ref["reference"]) if ref["reference"] else None),
                }
            )
    return out


def judge_summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """表示条件ごとの記述統計．検定は judge_rows を書き出して行う."""
    plan = judge_plan(conn, experiment_id)
    rows = judge_rows(conn, experiment_id)
    references = reference_judgements(conn, experiment_id)
    by_display = {}
    for display in plan["settings"]["displays"]:
        mine = [r for r in rows if r["display"] == display]
        determined = [r for r in mine if r["agree"] is not None]
        undetermined = [r for r in mine if r["agree"] is None]

        def unknown_rate(group: list[dict[str, Any]]) -> float | None:
            return round(sum(1 for r in group if r["answer"] == "unknown") / len(group), 4) if group else None

        def mean_conf(group: list[dict[str, Any]]) -> float | None:
            return round(statistics.mean(r["confidence"] for r in group), 3) if group else None

        by_display[display] = {
            "label": DISPLAY_LABELS_JA[display],
            "sessions": len({r["session_id"] for r in mine}),
            "judgements": len(mine),
            "agreement": round(statistics.mean(r["agree"] for r in determined), 4) if determined else None,
            "unknown_rate_determined": unknown_rate(determined),
            "unknown_rate_undetermined": unknown_rate(undetermined),
            "confidence_agree": mean_conf([r for r in determined if r["agree"] == 1]),
            "confidence_disagree": mean_conf([r for r in determined if r["agree"] == 0]),
        }
    total = len(references)
    determined_n = sum(1 for v in references.values() if v["reference"])
    return {
        "experiment_id": experiment_id,
        "settings": {k: plan["settings"][k] for k in ("min_n", "share", "displays")},
        "reference_coverage": {"pairs": total, "determined": determined_n, "excluded": total - determined_n},
        "by_display": by_display,
        "note": (
            "agreement は基準群の判断との一致率（基準を定めた文だけ．「判断できない」は不一致）．"
            "基準を定められない文は，「判断できない」の割合（unknown_rate_undetermined）の副次分析に使う．"
            "D1 との比較は表示する情報の単位と内容が同時に異なる総合的な比較である．"
        ),
    }


# --- A1：直接依頼した回答と，投稿済みレビューの言及の集計の比較（研究1の主評価） ---------------

POSTED_LABELS = {"same": "同じ経験", "different": "異なる経験", "undecidable": "判断できない"}
POSTED_CONSENSUS = "consensus"
POSTED_CODERS = 2
A1_MIN_DIRECT = 2
"""直接回答で予測に使える回答（除いた一人以外の一致・異なる）の最小数．これ未満は照合不能（評価計画で固定）."""
A1_MIN_POSTED = 1
"""言及の集計で割合を計算するのに要る判定（同じ・異なる）の最小数．未確定（Q16．予備調査後に固定する）."""


def import_posted(
    conn: sqlite3.Connection, material_id: str, rows: list[dict[str, Any]], *, coder: str = ""
) -> int:
    """投稿済みレビューから抽出した言及と判定を取り込む．戻り値は保存した行数.

    各行は mention（対象の言及の key），review（抽出したレビューの外部IDか文書ID），label
    （same，different，undecidable），excerpt（抽出した記述．任意），coder（行ごとの採点者．
    省略すると引数の coder）を持つ．対象の言及を含むレビュー自身は抽出元にできない．
    """
    mentions = {
        r["key"]: dict(r) for r in conn.execute("SELECT * FROM mention WHERE material_id = ?", (material_id,))
    }
    if not mentions:
        raise TrialError("この商品に言及がない（study mentions で取り込む）")
    docs: dict[str, str] = {}
    for d in conn.execute(
        "SELECT id, external_id FROM document WHERE material_id = ? AND scope = '' AND kind = 'review'",
        (material_id,),
    ):
        docs[d["id"]] = d["id"]
        if d["external_id"]:
            docs[str(d["external_id"])] = d["id"]
    out = []
    for i, row in enumerate(rows, start=1):
        who = str(row.get("coder") or coder).strip()
        key, review = str(row.get("mention", "")).strip(), str(row.get("review", "")).strip()
        label = str(row.get("label", "")).strip()
        if not who:
            raise TrialError(f"{i}件目：採点者がない")
        if key not in mentions:
            raise TrialError(f"{i}件目：この商品の言及ではない（{key}）")
        if review not in docs:
            raise TrialError(f"{i}件目：この商品のレビューではない（{review}）")
        if docs[review] == mentions[key]["document_id"]:
            raise TrialError(f"{i}件目：対象の言及を含むレビュー自身は比較用の集計に使わない（{key}）")
        if label not in POSTED_LABELS:
            raise TrialError(f"{i}件目：label は {', '.join(POSTED_LABELS)} のいずれか（{label}）")
        out.append(
            {
                "id": random_id("pjd"),
                "material_id": material_id,
                "mention_id": mentions[key]["id"],
                "document_id": docs[review],
                "excerpt": str(row.get("excerpt", "")).strip(),
                "coder": who,
                "label": label,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "posted_judgment", out)
    return len(out)


def posted_consolidated(conn: sqlite3.Connection, material_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    """対象の言及と抽出元のレビューの組ごとの判定.

    独立に判定した採点者（consensus 以外）のうち，抽出しなかった人は「抽出なし」とみなす．
    協議後の判定があればそれを使い，なければ全員が抽出して同じ判定なら agreed，そうでなければ
    disagree（協議待ち）とする．採点者が1名なら single とし，集計に使わない．
    """
    latest: dict[tuple[str, str], dict[str, str]] = {}
    coders: set[str] = set()
    for r in conn.execute(
        "SELECT * FROM posted_judgment WHERE material_id = ? ORDER BY rowid", (material_id,)
    ):
        latest.setdefault((r["mention_id"], r["document_id"]), {})[r["coder"]] = r["label"]
        if r["coder"] != POSTED_CONSENSUS:
            coders.add(r["coder"])
    out = {}
    for pair, labels in latest.items():
        independent = {c: labels.get(c, "") for c in sorted(coders)}
        if POSTED_CONSENSUS in labels:
            status, label = "consensus", labels[POSTED_CONSENSUS]
        elif len(coders) < POSTED_CODERS:
            status, label = "single", None
        elif len(set(independent.values())) == 1:
            status, label = "agreed", next(iter(independent.values()))
        else:
            status, label = "disagree", None
        out[pair] = {"status": status, "label": label, "coders": independent}
    return out


def posted_agreement(conn: sqlite3.Connection, material_id: str) -> dict[str, Any]:
    """協議前の一致．抽出の一致（両者が抽出したか）と，両者が抽出した組の判定の一致."""
    pairs = list(posted_consolidated(conn, material_id).values())
    multi = [p for p in pairs if len(p["coders"]) >= POSTED_CODERS]
    both = [p for p in multi if all(p["coders"].values())]
    return {
        "pairs": len(multi),
        "extraction_agreement": (len(both) / len(multi)) if multi else None,
        "label_agreement": (sum(len(set(p["coders"].values())) == 1 for p in both) / len(both)) if both else None,
        "pending": sum(p["status"] == "disagree" for p in pairs),
    }


def a1_analysis(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    min_direct: int = A1_MIN_DIRECT,
    min_posted: int = A1_MIN_POSTED,
) -> dict[str, Any]:
    """A1：除いた一人の使用経験者の一致（1）・異なる（0）を，二つの情報源で予測した誤差を比べる.

    直接回答の予測値は，同じ記述に答えたほかの使用経験者の一致の割合（一人を除く方法）である．
    言及の集計の予測値は，対象の言及を含むレビュー以外から抽出し，2名の判定がそろった（か協議
    した）同じ経験の割合である．誤差は差の二乗で，記述ごとに平均する．差は両方の情報源で予測
    できた共通の記述で比べ，情報源ごとに予測できた記述の数を，計画で固定した全記述の数を分母に
    して併記する．経験していない・覚えていない回答は分母から外して数を示す．照合を独立した
    標本数として扱わないため，区間の計算法は予備調査後に固定する（ここでは点推定と行を返す）．
    """
    plan = owner_plan(conn, experiment_id)
    page = _page_from_snapshot(conn, plan["snapshot_id"])
    if page["target_unit"] != "mention":
        raise TrialError("A1は言及を対象にした計画で行う")
    posted = posted_consolidated(conn, plan["material_id"])
    reports: dict[str, dict[str, int]] = {m: {} for m in page["mentions"]}
    not_experienced: Counter[str] = Counter()
    sessions = 0
    for s in conn.execute(
        "SELECT * FROM owner_session WHERE experiment_id = ? AND method = 'role' AND ended_at IS NOT NULL",
        (experiment_id,),
    ):
        sessions += 1
        for mention_id, r in current_reactions(conn, s["id"]).items():
            if mention_id not in reports:
                continue
            if r["consistency"] == "not_experienced":
                not_experienced[mention_id] += 1
            else:
                reports[mention_id][s["id"]] = int(r["consistency"] == "consistent")
    rows, mention_rows = [], []
    for mention_id, m in page["mentions"].items():
        labels = [p for (mid, _), p in posted.items() if mid == mention_id]
        same = sum(p["label"] == "same" for p in labels)
        different = sum(p["label"] == "different" for p in labels)
        posted_n = same + different
        posted_share = same / posted_n if posted_n >= min_posted and posted_n else None
        observed = reports[mention_id]
        errors_direct, errors_posted, errors_common = [], [], []
        for session_id, y in observed.items():
            others = [v for sid, v in observed.items() if sid != session_id]
            direct = sum(others) / len(others) if len(others) >= min_direct else None
            row = {
                "mention_id": mention_id,
                "mention_key": m["key"],
                "topic": m["topic"],
                "session_id": session_id,
                "observed": y,
                "direct_n": len(others),
                "direct_pred": direct,
                "posted_n": posted_n,
                "posted_pred": posted_share,
                "direct_error": (y - direct) ** 2 if direct is not None else None,
                "posted_error": (y - posted_share) ** 2 if posted_share is not None else None,
            }
            rows.append(row)
            if row["direct_error"] is not None:
                errors_direct.append(row["direct_error"])
            if row["posted_error"] is not None:
                errors_posted.append(row["posted_error"])
            if row["direct_error"] is not None and row["posted_error"] is not None:
                errors_common.append((row["direct_error"], row["posted_error"]))
        mention_rows.append(
            {
                "mention_id": mention_id,
                "mention_key": m["key"],
                "topic": m["topic"],
                "reports": len(observed),
                "not_experienced": not_experienced[mention_id],
                "direct_available": bool(errors_direct),
                "posted_same": same,
                "posted_different": different,
                "posted_undecidable": sum(p["label"] == "undecidable" for p in labels),
                "posted_pending": sum(p["label"] is None for p in labels),
                "posted_share": posted_share,
                "posted_available": posted_share is not None,
                "direct_error": statistics.mean(errors_direct) if errors_direct else None,
                "posted_error": statistics.mean(errors_posted) if errors_posted else None,
                "common_pairs": len(errors_common),
                "common_direct_error": statistics.mean(d for d, _ in errors_common) if errors_common else None,
                "common_posted_error": statistics.mean(p for _, p in errors_common) if errors_common else None,
            }
        )
    common = [r for r in mention_rows if r["common_pairs"]]
    diffs = [r["common_posted_error"] - r["common_direct_error"] for r in common]
    total = len(mention_rows)
    return {
        "experiment_id": experiment_id,
        "material_id": plan["material_id"],
        "settings": {"min_direct": min_direct, "min_posted": min_posted},
        "owners": sessions,
        "mentions_total": total,
        "coverage": {
            "direct": sum(r["direct_available"] for r in mention_rows),
            "posted": sum(r["posted_available"] for r in mention_rows),
            "both": len(common),
            "posted_no_mention": sum(r["posted_same"] + r["posted_different"] + r["posted_undecidable"] == 0 for r in mention_rows),
        },
        "error": {
            "common_mentions": len(common),
            "direct_mean": statistics.mean(r["common_direct_error"] for r in common) if common else None,
            "posted_mean": statistics.mean(r["common_posted_error"] for r in common) if common else None,
            "posted_minus_direct": statistics.mean(diffs) if diffs else None,
        },
        "posted_agreement": posted_agreement(conn, plan["material_id"]),
        "mentions": mention_rows,
        "rows": rows,
    }
