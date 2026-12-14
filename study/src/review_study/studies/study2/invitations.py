"""研究2の招待，四通りの順序の割り付けとセッションの開始．"""

from __future__ import annotations

import random
import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, invitation_code, random_id
from review_study.core.recruitment import require_open
from review_study.studies.study2.design import (
    CONDITION_METHOD,
    FRAME_KINDS,
    WITHIN_GROUP,
    WITHIN_PAIR,
)
from review_study.studies.study2.planning import enabled_methods, plan
from review_study.studies.study2.scenarios import load_scenario


def _code_hash(code: str) -> str:
    return checksum(f"trial-invite:{code}")


def session_conditions(session: sqlite3.Row | dict[str, Any]) -> list[str]:
    """前半・後半の条件．参加者間の旧設計では，両方とも割り付けた方式である."""
    raw = session["conditions"] if "conditions" in session.keys() else ""
    if raw:
        return list(db.jload(raw, []))
    return [session["method"], session["method"]]


def condition_of(session: sqlite3.Row | dict[str, Any], phase: int) -> str:
    return session_conditions(session)[phase - 1]


def method_of(session: sqlite3.Row | dict[str, Any], phase: int) -> str:
    """その相の画面の方式．以前の第二の群の role_blind は role と同じ画面を使う."""
    condition = condition_of(session, phase)
    return CONDITION_METHOD.get(condition, condition)


def is_within(session: sqlite3.Row | dict[str, Any]) -> bool:
    return bool(session["grp"]) if "grp" in session.keys() else False


def _check_order(conditions: list[str] | tuple[str, ...]) -> list[str]:
    pair = list(conditions)
    if sorted(pair) != sorted(WITHIN_PAIR) or len(pair) != 2:
        raise TrialError(
            f"条件は {'と'.join(WITHIN_PAIR)} を一つずつ前半・後半に割り付ける"
        )
    return pair


def _add_frames(
    conn: sqlite3.Connection, experiment_id: str, invite_id: str, first_slot: int
) -> None:
    """招待に，回答を求める知りたい情報の枠を登録する．生成の前に決めるので，作られた質問から選ばない.

    前半・後半のそれぞれで，課題の知りたい情報（FRAME_KINDS の種類）をすべて枠にする．抽出はしない（D84(4)）．
    """
    rows = []
    for phase in (1, 2):
        ord_ = first_slot if phase == 1 else 1 - first_slot
        slot = conn.execute(
            "SELECT scenario_id FROM product_slot WHERE experiment_id = ? AND ord = ?",
            (experiment_id, ord_),
        ).fetchone()
        needs = load_scenario(conn, slot["scenario_id"])["needs"]
        rows += [
            {
                "id": random_id("afr"),
                "experiment_id": experiment_id,
                "invite_id": invite_id,
                "phase": phase,
                "need_id": n["id"],
                "created_at": db.now(),
            }
            for kind in FRAME_KINDS
            for n in sorted(
                (n for n in needs if n["kind"] == kind), key=lambda n: n["ord"]
            )
        ]
    with db.transaction(conn):
        db.insert_many(conn, "answer_frame", rows)


def create_invite(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    method: str,
    first_slot: int,
    stratum: str = "",
    seq: int = 0,
    label: str = "",
    code: str | None = None,
    reusable: bool = False,
    conditions: list[str] | tuple[str, ...] = (),
) -> str:
    """招待を1件作る．戻り値は招待コード．コードそのものは保存しない.

    `code` と `reusable` はデモ用の決まった入口を作るときだけ使う．
    参加者内比較の計画では前半・後半の `conditions` を指定する．`method` は前半の画面の方式に
    置き換える．回答を求める枠もここで登録する．
    """
    within = plan(conn, experiment_id)["ui"]["design"] == "within"
    require_open(conn, experiment_id, "buyer")
    if within != bool(conditions):
        raise TrialError(
            "参加者内比較の計画では条件の順を指定し，ほかの計画では指定しない"
        )
    pair = _check_order(conditions) if within else []
    if within:
        method = CONDITION_METHOD[pair[0]]
    arm = conn.execute(
        "SELECT * FROM arm WHERE experiment_id = ? AND method = ?",
        (experiment_id, method),
    ).fetchone()
    if arm is None:
        raise TrialError(f"この実験に方式がない: {method}")
    if not arm["enabled"]:
        raise TrialError(f"使わない設定の方式には招待を出さない: {method}")
    if first_slot not in (0, 1):
        raise TrialError("first_slot は 0 か 1")
    code = code or invitation_code(6)
    invite_id = random_id("tiv")
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_invite",
            {
                "id": invite_id,
                "code_hash": _code_hash(code),
                "experiment_id": experiment_id,
                "arm_id": arm["id"],
                "first_slot": first_slot,
                "stratum": stratum,
                "seq": seq,
                "label": label,
                "reusable": int(reusable),
                "created_at": db.now(),
                "grp": WITHIN_GROUP if within else "",
                "conditions": db.jdump(pair) if pair else "",
            },
        )
    if within:
        _add_frames(conn, experiment_id, invite_id, first_slot)
    return code


def create_invites(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    stratum: str = "",
    blocks: int = 1,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """層ごとに，方式と商品の順をそろえた招待のまとまりを作る.

    1まとまりは「使う設定の方式の数 × 商品の順2通り」件であり，まとまりの
    なかの順番は無作為に入れ替える．同じ層の参加者には上から順に渡せば，
    どの時点で打ち切っても，方式と商品の順の偏りが1まとまり分を超えない．

    参加者内比較の計画では，1まとまりを「方式の順2通り × 商品の順2通り」の4件にする．
    """
    methods = enabled_methods(conn, experiment_id)
    require_open(conn, experiment_id, "buyer")
    if blocks < 1:
        raise TrialError("まとまりの数は1以上")
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    within = plan(conn, experiment_id)["ui"]["design"] == "within"
    start = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) AS n FROM trial_invite WHERE experiment_id = ? AND stratum = ?",
        (experiment_id, stratum),
    ).fetchone()["n"]
    out: list[dict[str, Any]] = []
    for _ in range(blocks):
        if within:
            block = [
                (order, f)
                for order in (list(WITHIN_PAIR), list(reversed(WITHIN_PAIR)))
                for f in (0, 1)
            ]
        else:
            block = [([m], f) for m in methods for f in (0, 1)]
        rng.shuffle(block)
        for order, first_slot in block:
            start += 1
            code = create_invite(
                conn,
                experiment_id,
                method=CONDITION_METHOD.get(order[0], order[0]),
                first_slot=first_slot,
                stratum=stratum,
                seq=start,
                label=f"{stratum or '層なし'}-{start:03d}",
                conditions=order if within else (),
            )
            row = {
                "seq": start,
                "stratum": stratum,
                "code": code,
                "method": order[0],
                "first_slot": first_slot,
            }
            if within:
                row["conditions"] = "→".join(order)
            out.append(row)
    return out


def start_session(conn: sqlite3.Connection, code: str) -> sqlite3.Row:
    """招待コードからセッションを始める．同じコードなら同じセッションに戻る."""
    invite = conn.execute(
        "SELECT i.*, a.method AS method FROM trial_invite i JOIN arm a ON a.id = i.arm_id "
        "WHERE i.code_hash = ?",
        (_code_hash(code.strip()),),
    ).fetchone()
    if invite is None:
        raise TrialError("招待コードが見つからない")
    existing = conn.execute(
        "SELECT * FROM trial_session WHERE invite_id = ? ORDER BY rowid DESC LIMIT 1",
        (invite["id"],),
    ).fetchone()
    if existing is not None and not (invite["reusable"] and existing["ended_at"]):
        return existing
    require_open(conn, invite["experiment_id"], "buyer")
    session_id = random_id("tss")
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_session",
            {
                "id": session_id,
                "invite_id": invite["id"],
                "experiment_id": invite["experiment_id"],
                "arm_id": invite["arm_id"],
                "method": invite["method"],
                "first_slot": invite["first_slot"],
                "started_at": db.now(),
                "ended_at": None,
                "grp": invite["grp"],
                "conditions": invite["conditions"],
            },
        )
    return conn.execute(
        "SELECT * FROM trial_session WHERE id = ?", (session_id,)
    ).fetchone()


def get_session(conn: sqlite3.Connection, session_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM trial_session WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        raise TrialError("セッションが見つからない")
    return row


def slot_for_phase(
    conn: sqlite3.Connection, session: sqlite3.Row, phase: int
) -> sqlite3.Row:
    if phase not in (1, 2):
        raise TrialError("phase は 1 か 2")
    ord_ = session["first_slot"] if phase == 1 else 1 - session["first_slot"]
    row = conn.execute(
        "SELECT * FROM product_slot WHERE experiment_id = ? AND ord = ?",
        (session["experiment_id"], ord_),
    ).fetchone()
    if row is None:
        raise TrialError("商品の割り付けがない")
    return row
