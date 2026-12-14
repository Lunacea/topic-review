"""研究2の実験計画と方式の設定．"""

from __future__ import annotations

import sqlite3
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import content_id, random_id
from review_study.materials import digest as digest_mod
from review_study.studies.study2.design import (
    DEFAULT_METHODS,
    FRAME_KINDS,
    LEGACY_UI,
    METHODS,
    PRIMARY_CONTRAST,
    RETIRED_UI,
    normalize_ui,
)
from review_study.studies.study2.scenarios import SlotSpec, load_scenario
from review_study.studies.study2.snapshots import freeze_page


def create_plan(
    conn: sqlite3.Connection,
    *,
    name: str,
    slots: list[SlotSpec],
    methods: tuple[str, ...] | list[str] = DEFAULT_METHODS,
    disabled: tuple[str, ...] | list[str] = (),
    time_limit_minutes: int = 8,
    recall_max: int = 20,
    note: str = "",
    ui: dict[str, Any] | None = None,
) -> str:
    """実験を作る．商品は2件，方式は主比較の二つを必ず含める."""
    retired = [key for key in (ui or {}) if key in RETIRED_UI]
    if retired:
        raise TrialError(
            f"使わなくなった設定は指定しない: {', '.join(retired)}（回答枠は全件とし，抽出しない．D84）"
        )
    ui = normalize_ui(ui)
    if not ui["confirm"]:
        raise TrialError("候補の確認は省けない．送る質問は本人が確認して決める（D65）")
    if len(slots) != 2:
        raise TrialError("商品は2件を指定する（前半と後半で入れ替えるため）")
    if slots[0].material_id == slots[1].material_id:
        raise TrialError("前半と後半で同じ商品を使わない")
    methods = list(dict.fromkeys(methods))
    unknown = [m for m in methods if m not in METHODS]
    if unknown:
        raise TrialError(f"方式が不正: {unknown}")
    if not all(m in methods for m in PRIMARY_CONTRAST):
        raise TrialError("立場別の反応と自由記述は必ず含める（主比較）")
    if ui["design"] == "within":
        if set(methods) != set(PRIMARY_CONTRAST) or disabled:
            raise TrialError(
                "参加者内比較（within）では，方式は立場別の反応と自由記述だけにする"
            )
        if ui["target_unit"] != "mention":
            raise TrialError(
                "参加者内比較では，言及を反応の対象にする（指定情報は言及IDと原文の範囲）"
            )
        if ui["frame_link"] != "attribute":
            raise TrialError(
                "新しい計画では，質問を商品属性で知りたい情報に対応づける（frame_link = score は以前の計画を読むためだけに残す）"
            )
    for ord_, slot in enumerate(slots):
        scenario = load_scenario(conn, slot.scenario_id)
        if scenario["material_id"] != slot.material_id:
            raise TrialError("模擬課題が，その商品のものではない")
        if ui["design"] == "within":
            _check_frame_topics(scenario, ord_)
    if not 1 <= time_limit_minutes <= 60:
        raise TrialError("時間の目安は1〜60分にする")

    experiment_id = content_id("exp", name)
    if conn.execute(
        "SELECT 1 FROM trial_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone():
        raise TrialError(f"同じ名前の実験がすでにある: {name}")
    with db.transaction(conn):
        if not conn.execute(
            "SELECT 1 FROM experiment WHERE id = ?", (experiment_id,)
        ).fetchone():
            db.insert(
                conn,
                "experiment",
                {
                    "id": experiment_id,
                    "name": name,
                    "note": note,
                    "created_at": db.now(),
                },
            )
        db.insert(
            conn,
            "trial_plan",
            {
                "experiment_id": experiment_id,
                "time_limit_minutes": int(time_limit_minutes),
                "recall_max": int(recall_max),
                "ui": db.jdump(ui),
                "created_at": db.now(),
            },
        )
        for method in methods:
            db.insert(
                conn,
                "arm",
                {
                    "id": content_id("arm", experiment_id, method),
                    "experiment_id": experiment_id,
                    "method": method,
                    "enabled": 0 if method in disabled else 1,
                    "created_at": db.now(),
                },
            )
    for ord_, slot in enumerate(slots):
        digest_id = slot.digest_id or digest_mod.latest(conn, slot.material_id)
        if ui["show_digest"] and digest_id is None:
            raise TrialError(
                "要約を出す設定だが，商品に要約がない（study digest generate で作るか，"
                "計画の設定で show_digest を外す）"
            )
        snapshot_id = freeze_page(
            conn,
            experiment_id=experiment_id,
            material_id=slot.material_id,
            item_set_id=slot.item_set_id,
            label=f"{name}：商品{ord_ + 1}",
            digest_id=digest_id,
            ui=ui,
        )
        with db.transaction(conn):
            db.insert(
                conn,
                "product_slot",
                {
                    "id": content_id("slt", experiment_id, ord_),
                    "experiment_id": experiment_id,
                    "ord": ord_,
                    "material_id": slot.material_id,
                    "item_set_id": slot.item_set_id,
                    "scenario_id": slot.scenario_id,
                    "snapshot_id": snapshot_id,
                    "digest_id": digest_id if ui["show_digest"] else None,
                    "created_at": db.now(),
                },
            )
    return experiment_id


def _check_frame_topics(scenario: dict[str, Any], ord_: int) -> None:
    """回答枠にする知りたい情報が商品属性を持ち，一つの商品の中で商品属性が重ならないことを確かめる（D92(1)）.

    質問は尋ねている商品属性で知りたい情報に対応づけるので，同じ商品属性の知りたい情報が二つあると，
    どちらに対応するかを決められない．
    """
    frames = [n for n in scenario["needs"] if n["kind"] in FRAME_KINDS]
    missing = [n["key"] for n in frames if not str(n.get("topic") or "").strip()]
    if missing:
        raise TrialError(
            f"商品{ord_ + 1}の知りたい情報（{'，'.join(missing)}）に商品属性（topic）がない．"
            "質問は商品属性で知りたい情報に対応づけるので，課題の取り込みで topic を指定する"
        )
    seen: dict[str, str] = {}
    for n in frames:
        topic = str(n["topic"]).strip()
        if topic in seen:
            raise TrialError(
                f"商品{ord_ + 1}の知りたい情報 {seen[topic]} と {n['key']} が同じ商品属性（{topic}）である．"
                "一つの商品の知りたい情報は異なる商品属性にする（D92(1)）"
            )
        seen[topic] = n["key"]


def arms(conn: sqlite3.Connection, experiment_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM arm WHERE experiment_id = ? ORDER BY "
            "CASE method WHEN 'role' THEN 0 WHEN 'free_text' THEN 1 WHEN 'reactions' THEN 2 ELSE 3 END",
            (experiment_id,),
        )
    )


def enabled_methods(conn: sqlite3.Connection, experiment_id: str) -> list[str]:
    return [a["method"] for a in arms(conn, experiment_id) if a["enabled"]]


def set_arm_enabled(
    conn: sqlite3.Connection, experiment_id: str, method: str, enabled: bool
) -> None:
    """方式を使う・使わないを切り替える．主比較の二つは外せない.

    すでに発行した招待と，始まったセッションには影響しない．切り替えの
    記録は event に残す．
    """
    if method in PRIMARY_CONTRAST and not enabled:
        raise TrialError("主比較の方式（立場別の反応，自由記述）は外せない")
    arm = conn.execute(
        "SELECT * FROM arm WHERE experiment_id = ? AND method = ?",
        (experiment_id, method),
    ).fetchone()
    if arm is None:
        raise TrialError(f"この実験に方式がない: {method}")
    with db.transaction(conn):
        conn.execute(
            "UPDATE arm SET enabled = ? WHERE id = ?", (int(enabled), arm["id"])
        )
        db.insert(
            conn,
            "event",
            {
                "id": random_id("evt"),
                "session_id": None,
                "name": "arm_enabled" if enabled else "arm_disabled",
                "target": arm["id"],
                "payload": db.jdump({"experiment_id": experiment_id, "method": method}),
                "client_ms": None,
                "created_at": db.now(),
            },
        )


def plan(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    experiment = conn.execute(
        "SELECT * FROM experiment WHERE id = ?", (experiment_id,)
    ).fetchone()
    settings = conn.execute(
        "SELECT * FROM trial_plan WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()
    if experiment is None or settings is None:
        raise TrialError(f"実験2の計画がない: {experiment_id}")
    slots = []
    for s in conn.execute(
        "SELECT ps.*, m.name AS material_name, i.label AS item_set_label FROM product_slot ps "
        "JOIN material m ON m.id = ps.material_id JOIN item_set i ON i.id = ps.item_set_id "
        "WHERE ps.experiment_id = ? ORDER BY ps.ord",
        (experiment_id,),
    ):
        slots.append({**dict(s), "scenario": load_scenario(conn, s["scenario_id"])})
    return {
        "experiment": dict(experiment),
        "settings": dict(settings),
        "ui": normalize_ui({**LEGACY_UI, **db.jload(settings["ui"], {})}),
        "slots": slots,
        "arms": [dict(a) for a in arms(conn, experiment_id)],
    }


def trial_experiments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT e.*, p.time_limit_minutes, "
            "(SELECT COUNT(*) FROM trial_session s WHERE s.experiment_id = e.id) AS sessions "
            "FROM experiment e JOIN trial_plan p ON p.experiment_id = e.id ORDER BY e.created_at"
        )
    )
