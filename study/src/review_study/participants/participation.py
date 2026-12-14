"""使用経験者の1回の参加：研究1の記述への回答と研究2の質問への回答を，一つの招待コードで続けて行う（B1）.

研究1（owner.py）と研究2の質問への回答（answer.py）は，それぞれ商品ごとのセッションに記録する．この
モジュールは，それらを一人の参加（participation）としてまとめる．招待（participation_invite）を作るときに，
商品ごとに研究1の招待（owner_invite）と研究2の回答の招待（answer_invite）を作り，参加を始めたときに，
商品ごとの owner_session と answer_session を participation_id を付けて作る．子の招待のコードは配らない．
こうすると，研究1と研究2の記録と集計（owner.py，answer.py，scoring.py）は，以前の単独の招待と同じ表のまま使える．

参加の流れは次のとおりである．

1. 参加者の記録（レビューの投稿経験は一度だけ，使用期間と使用頻度は商品ごと）を一つの画面で回答してもらう．
   回答は商品ごとの owner_profile に記録する（投稿経験は同じ値を各商品の行に残す）
2. 研究1：商品ごとに，記述への回答と振り返り
3. 研究2：両商品の質問を合わせて割り付けた順に回答する（answer.assign）

2と3の順（study_order）は，招待の作成時に，同じ研究2の計画の招待の中で研究1が先（owner_first）と研究2が先
（answer_first）が半数ずつになるよう決める（2件ごとのまとまりの中の順は無作為．D84(4)，D88(2)，修士論文7.3.3）．
研究2の部分に入った時点で割り付けられる質問がなければ，その部分を飛ばし，理由を記録する（answer.skip）．
参加の間は，ほかの参加者の回答や集計を示さない．
"""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Mapping
from typing import Any

from review_study.core import db
from review_study.core import recruitment as core_recruitment
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, invitation_code, random_id
from review_study.studies.study1 import design as study1_design
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import planning as study2_planning

ORDERS = ("owner_first", "answer_first")
ORDER_LABELS_JA = {"owner_first": "研究1が先", "answer_first": "研究2が先"}


def _code_hash(code: str) -> str:
    return checksum(f"participation-invite:{code}")


def _parts(
    conn: sqlite3.Connection, answer_experiment_id: str, owner_experiments: list[str]
) -> list[dict[str, Any]]:
    """商品ごとの研究1の計画と，研究2の計画の商品の番号の対応．研究2の商品の順に並べる."""
    plan = study2_planning.plan(conn, answer_experiment_id)
    if plan["ui"]["design"] != "within":
        raise TrialError("研究2の計画は参加者内比較（within）にする")
    slot_of = {s["material_id"]: s["ord"] for s in plan["slots"]}
    parts: list[dict[str, Any]] = []
    for experiment_id in dict.fromkeys(e for e in owner_experiments if e):
        owner_plan = owner.owner_plan(conn, experiment_id)
        if owner_plan["material_id"] not in slot_of:
            raise TrialError(
                f"研究1の計画「{owner_plan['name']}」の商品が，研究2の計画の商品にない"
            )
        if owner.collects_conditions(owner_plan):
            raise TrialError(
                f"研究1の計画「{owner_plan['name']}」は使用条件を尋ねる以前の案の計画なので，まとめた参加には使わない"
            )
        owner._require_choices(
            owner._page_from_snapshot(conn, owner_plan["snapshot_id"])
        )
        parts.append(
            {
                "owner_experiment_id": experiment_id,
                "slot_ord": slot_of[owner_plan["material_id"]],
            }
        )
    if not parts:
        raise TrialError("研究1の計画を一つ以上指定する")
    if len({p["slot_ord"] for p in parts}) != len(parts):
        raise TrialError("同じ商品の研究1の計画を二つ指定しない")
    return sorted(parts, key=lambda p: p["slot_ord"])


def _next_order(conn: sqlite3.Connection, answer_experiment_id: str) -> str:
    """研究1が先と研究2が先の招待の数をそろえる．同数なら無作為に決める（2件ごとのまとまりの中の順が無作為になる）."""
    counts = {o: 0 for o in ORDERS}
    for r in conn.execute(
        "SELECT study_order FROM participation_invite WHERE answer_experiment_id = ?",
        (answer_experiment_id,),
    ):
        counts[r["study_order"]] += 1
    if counts["owner_first"] != counts["answer_first"]:
        return min(ORDERS, key=lambda o: counts[o])
    return random.SystemRandom().choice(ORDERS)


def create_invite(
    conn: sqlite3.Connection,
    answer_experiment_id: str,
    owner_experiments: list[str],
    *,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
    route: str = "",
    relation: str = "",
    study_order: str | None = None,
) -> str:
    """一人の使用経験者の参加の招待コードを作る．研究1と研究2の順は，指定しなければ半数ずつになるよう決める.

    owner_experiments は商品ごとの研究1の計画（両商品か，一方の商品だけ．D88(3)）．route（募集の経路）と
    relation（筆者との関係．yes か no）は研究者が記入する．study_order の指定はデモと試験のためにある．
    """
    parts = _parts(conn, answer_experiment_id, owner_experiments)
    route, relation = route.strip(), relation.strip()
    if relation and relation not in study1_design.INVITE_RELATIONS:
        raise TrialError(
            f"筆者との関係は {', '.join(study1_design.INVITE_RELATIONS)} のいずれか"
        )
    if len(route) > study1_design.INVITE_ROUTE_MAX_CHARS:
        raise TrialError(
            f"募集の経路は{study1_design.INVITE_ROUTE_MAX_CHARS}文字までにする"
        )
    if study_order is not None and study_order not in ORDERS:
        raise TrialError(f"順は {', '.join(ORDERS)} のいずれか")
    core_recruitment.require_open(conn, answer_experiment_id, "answer")
    for part in parts:
        core_recruitment.require_open(conn, part["owner_experiment_id"], "owner")
    code = code or invitation_code(6)
    now = db.now()
    with db.transaction(conn):
        # 順の決定と招待の保存を一緒に確定する．別の招待の同時作成が割り込まないようにする．
        order = study_order or _next_order(conn, answer_experiment_id)
        for part in parts:
            part["owner_invite_id"], part["answer_invite_id"] = (
                random_id("oiv"),
                random_id("aiv"),
            )
            db.insert(
                conn,
                "owner_invite",
                {
                    "id": part["owner_invite_id"],
                    "code_hash": owner._code_hash(invitation_code(16)),
                    "experiment_id": part["owner_experiment_id"],
                    "method": "role",
                    "label": label,
                    "reusable": 0,
                    "created_at": now,
                    "route": route,
                    "relation": relation,
                },
            )
            db.insert(
                conn,
                "answer_invite",
                {
                    "id": part["answer_invite_id"],
                    "code_hash": answer._code_hash(invitation_code(16)),
                    "experiment_id": answer_experiment_id,
                    "slot_ord": part["slot_ord"],
                    "label": label,
                    "reusable": 0,
                    "created_at": now,
                },
            )
        db.insert(
            conn,
            "participation_invite",
            {
                "id": random_id("piv"),
                "code_hash": _code_hash(code),
                "answer_experiment_id": answer_experiment_id,
                "parts": db.jdump(parts),
                "study_order": order,
                "label": label,
                "reusable": int(reusable),
                "route": route,
                "relation": relation,
                "created_at": now,
            },
        )
    return code


def create_invites(
    conn: sqlite3.Connection,
    answer_experiment_id: str,
    owner_experiments: list[str],
    count: int,
    **kwargs: Any,
) -> list[dict[str, str]]:
    """招待を count 件作る．戻り値は招待ごとの code と study_order."""
    out = []
    for _ in range(count):
        code = create_invite(conn, answer_experiment_id, owner_experiments, **kwargs)
        out.append({"code": code, "study_order": invite_of(conn, code)["study_order"]})
    return out


def invite_of(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM participation_invite WHERE code_hash = ?",
        (_code_hash(code.strip()),),
    ).fetchone()
    if row is None:
        raise TrialError("招待コードが見つからない")
    return row


def start(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """招待コードから参加を始める．同じコードなら同じ参加に戻る（使い回せる招待は，終えた後に新しく始める）."""
    invite = invite_of(conn, code)
    existing = conn.execute(
        "SELECT * FROM participation WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    parts = db.jload(invite["parts"], [])
    core_recruitment.require_open(conn, invite["answer_experiment_id"], "answer")
    for part in parts:
        core_recruitment.require_open(conn, part["owner_experiment_id"], "owner")
    participation_id = random_id("ptc")
    now = db.now()
    with db.transaction(conn):
        db.insert(
            conn,
            "participation",
            {
                "id": participation_id,
                "invite_id": invite["id"],
                "study_order": invite["study_order"],
                "started_at": now,
                "ended_at": None,
            },
        )
        for part in parts:
            db.insert(
                conn,
                "owner_session",
                {
                    "id": random_id("oss"),
                    "invite_id": part["owner_invite_id"],
                    "experiment_id": part["owner_experiment_id"],
                    "method": "role",
                    "grp": None,
                    "stratum": "",
                    "started_at": now,
                    "ended_at": None,
                    "participation_id": participation_id,
                },
            )
            db.insert(
                conn,
                "answer_session",
                {
                    "id": random_id("ass"),
                    "invite_id": part["answer_invite_id"],
                    "experiment_id": invite["answer_experiment_id"],
                    "slot_ord": part["slot_ord"],
                    "conditions": None,
                    "started_at": now,
                    "ended_at": None,
                    "participation_id": participation_id,
                },
            )
    return get(conn, participation_id)


def get(conn: sqlite3.Connection, participation_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM participation WHERE id = ?", (participation_id,)
    ).fetchone()
    if row is None:
        raise TrialError("参加の記録が見つからない")
    return row


def owner_sessions(
    conn: sqlite3.Connection, participation_id: str
) -> list[sqlite3.Row]:
    """研究1のセッション（研究2の計画の商品の順）."""
    invite = conn.execute(
        "SELECT i.parts FROM participation p JOIN participation_invite i ON i.id = p.invite_id WHERE p.id = ?",
        (participation_id,),
    ).fetchone()
    order = {
        part["owner_invite_id"]: i
        for i, part in enumerate(db.jload(invite["parts"], []) if invite else [])
    }
    sessions = conn.execute(
        "SELECT * FROM owner_session WHERE participation_id = ? ORDER BY rowid",
        (participation_id,),
    )
    return sorted(sessions, key=lambda s: order.get(s["invite_id"], len(order)))


def answer_sessions(
    conn: sqlite3.Connection, participation_id: str
) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM answer_session WHERE participation_id = ? ORDER BY slot_ord, rowid",
            (participation_id,),
        )
    )


def parts_order(study_order: str) -> tuple[str, str]:
    return ("owner", "answer") if study_order == "owner_first" else ("answer", "owner")


def step(conn: sqlite3.Connection, participation_id: str) -> dict[str, str]:
    """いまの段階．step は profile，owner（session_id は研究1のセッション），answer（session_id は研究2の
    回答のまとまりの最初のセッション），done のいずれか.

    研究2の部分に入った時点で割り付けられる質問がなければ，その部分を飛ばして記録する（answer.skip）．
    すべてを終えたら参加を終える．
    """
    participation = get(conn, participation_id)
    if (
        participation["ended_at"]
        or conn.execute(
            "SELECT 1 FROM withdrawal WHERE kind = 'participation' AND subject_id = ?",
            (participation_id,),
        ).fetchone()
    ):
        return {"step": "done"}  # 撤回した参加は先へ進めない（割り当ても行わない）
    owners = owner_sessions(conn, participation_id)
    if any(owner.owner_step(conn, s["id"]) == "conditions" for s in owners):
        return {"step": "profile"}
    for part in parts_order(participation["study_order"]):
        if part == "owner":
            for s in owners:
                if owner.owner_step(conn, s["id"]) != "done":
                    return {"step": "owner", "session_id": s["id"]}
            continue
        answers = answer_sessions(conn, participation_id)
        if not answers or all(a["ended_at"] for a in answers):
            continue
        first = answers[0]["id"]
        if not answer.brief_done(conn, first) and not answer.assign(conn, first):
            answer.skip(conn, first, "no_questions")
            continue
        return {"step": "answer", "session_id": first}
    conn.execute(
        "UPDATE participation SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (db.now(), participation_id),
    )
    return {"step": "done"}


# --- 参加者の記録 ------------------------------------------------------------


def person_answers(conn: sqlite3.Connection, participation_id: str) -> dict[str, str]:
    """参加者ごとの属性（PERSON_QUESTIONS）の保存済みの値．商品ごとの owner_answer に同じ値を保存している."""
    out: dict[str, str] = {}
    for s in owner_sessions(conn, participation_id):
        for r in conn.execute(
            "SELECT question, value FROM owner_answer WHERE session_id = ? ORDER BY rowid",
            (s["id"],),
        ):
            if r["question"] in study1_design.PERSON_QUESTIONS:
                out[r["question"]] = r["value"]
        if out:
            break
    return out


def profile_form(conn: sqlite3.Connection, participation_id: str) -> dict[str, Any]:
    """参加者の記録の画面の内容．性別と年齢は一度だけ，投稿経験・使用期間・使用頻度・使用確認の質問は商品ごとに尋ねる.

    投稿経験は「この商品のレビューを投稿したか」であり，潜在的レビュアー（修士論文7.5）を商品ごとに定める．
    """
    products = []
    for s in owner_sessions(conn, participation_id):
        page = owner.owner_page(conn, s)
        products.append(
            {
                "session_id": s["id"],
                "name": page["material"]["name"],
                "profile": owner.owner_profile(conn, s["id"]) or {},
                "usage_questions": page["usage_questions"],
                "usage_answers": owner.usage_answers(conn, s["id"]),
            }
        )
    return {
        "person": study1_design.PERSON_QUESTIONS,
        "person_values": person_answers(conn, participation_id),
        "age_range": study1_design.AGE_RANGE,
        "per_product": study1_design.PROFILE_QUESTIONS,
        "products": products,
    }


def _check_person(form: Mapping[str, str]) -> dict[str, str]:
    out = {}
    for key, (_, options) in study1_design.PERSON_QUESTIONS.items():
        value = str(form.get(key, "")).strip()
        if options is None:
            low, high = study1_design.AGE_RANGE
            if not value.isdigit() or not low <= int(value) <= high:
                raise TrialError(f"年齢を{low}〜{high}の数字で入力してください")
            value = str(int(value))
        elif value not in options:
            raise TrialError("性別を選んでください")
        out[key] = value
    return out


def save_profile(
    conn: sqlite3.Connection, participation_id: str, form: Mapping[str, str]
) -> None:
    """参加者の記録を保存する．性別と年齢は一度だけ，商品ごとの値は「項目:セッション」の鍵で受け取る.

    すべての商品の回答を確かめてから保存する．保存は商品ごとの owner_profile，使用確認の回答，
    属性の owner_answer（商品ごとに同じ値）．
    """
    if step(conn, participation_id)["step"] != "profile":
        raise TrialError("いまはこの操作はできない")
    person = _check_person(form)
    sessions = owner_sessions(conn, participation_id)
    planned = []
    for s in sessions:
        profile = {
            key: str(form.get(f"{key}:{s['id']}", "")).strip()
            for key in study1_design.PROFILE_QUESTIONS
        }
        checked = owner._check_profile(profile)
        questions = owner.owner_page(conn, s)["usage_questions"]
        responses = {
            q["key"]: str(form.get(f"usage:{s['id']}:{q['key']}", "")).strip()
            for q in questions
        }
        if any(
            not v or len(v) > study1_design.REFLECTION_MAX_CHARS
            for v in responses.values()
        ):
            raise TrialError(
                f"商品の使用についての質問に，それぞれ1〜{study1_design.REFLECTION_MAX_CHARS}文字で回答してください"
            )
        planned.append((s["id"], checked, responses))
    for session_id, checked, responses in planned:
        owner.save_conditions(
            conn, session_id, {}, usage_responses=responses, profile=checked
        )
        with db.transaction(conn):
            for key, value in person.items():
                db.insert(
                    conn,
                    "owner_answer",
                    {
                        "id": random_id("oan"),
                        "session_id": session_id,
                        "question": key,
                        "value": value,
                        "created_at": db.now(),
                    },
                )


# --- 書き出し --------------------------------------------------------------


def invite_counts(
    conn: sqlite3.Connection, answer_experiment_id: str
) -> dict[str, int]:
    """研究2の計画ごとの，順ごとの招待の数."""
    counts = {o: 0 for o in ORDERS}
    for r in conn.execute(
        "SELECT study_order, COUNT(*) AS n FROM participation_invite WHERE answer_experiment_id = ? GROUP BY study_order",
        (answer_experiment_id,),
    ):
        counts[r["study_order"]] = r["n"]
    return counts
