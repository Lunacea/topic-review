"""購入検討者の課題の進行と記録．

現行の参加者内比較は，別々の商品で提案の方式と自由記述を一つずつ使う．
計画・招待・固定した商品ページは同じ領域のplanning・invitations・snapshots・pagesに置く．
旧設計のセッションの段階は，作成済みの記録を読めるように保持する．
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import random_id
from review_study.studies.study2.design import (
    AGE_RANGE,
    BUYER_REACTIONS,
    FREE_TEXT_MAX_CHARS,
    GENERAL_MAX_CHARS,
    INTRO_CHECKS,
    ITEM_METHODS,
    LACK_TYPES,
    NEED_REACTIONS,
    OTHER_TOPIC,
    PRODUCT_EXPERIENCE,
    PROFILE_QUESTIONS,
    QUESTION_METHODS,
    RATING_QUESTIONS,
    RATING_REASON_MAX_CHARS,
    RATING_SCALE,
    RATING_WORDING,
    REACTIONS,
    RECALL_TEXT_MAX_CHARS,
    RECORDS_MAX,
    REFLECTION_GENERAL,
    REFLECTION_IMPORTANCE_CHOICES,
    REFLECTION_MAX_CHARS,
    REFLECTION_ORIGIN_CHOICES,
    UI_EVENTS,
    quote,
)
from review_study.studies.study2.invitations import (
    condition_of,
    get_session,
    is_within,
    method_of,
)
from review_study.studies.study2.pages import (
    _check_cases,
    _sentence_context,
    _target_column,
    generation_input,
    page,
    passage_spec,
    review_topics,
    topic_names,
)

# --- 模擬課題 ------------------------------------------------------------


# --- 計画 ----------------------------------------------------------------


# --- 招待とセッション --------------------------------------------------------


# --- 受付の締め切り ----------------------------------------------------------


def log(
    conn: sqlite3.Connection,
    session_id: str,
    name: str,
    *,
    phase: int = 0,
    payload: dict[str, Any] | None = None,
    at: str | None = None,
) -> None:
    """出来事を残す．`at` を渡すとその時刻で残す（制限時間で打ち切った相の終わりの時刻）."""
    with db.transaction(conn):
        db.insert(
            conn,
            "trial_event",
            {
                "id": random_id("tev"),
                "session_id": session_id,
                "phase": phase,
                "name": name,
                "payload": db.jdump(payload or {}),
                "created_at": at or db.now(),
            },
        )


def _event_time(
    conn: sqlite3.Connection, session_id: str, name: str, phase: int = 0
) -> str | None:
    row = conn.execute(
        "SELECT created_at FROM trial_event WHERE session_id = ? AND name = ? AND phase = ? "
        "ORDER BY rowid LIMIT 1",
        (session_id, name, phase),
    ).fetchone()
    return row["created_at"] if row else None


def _iso(value: datetime) -> str:
    return (
        value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def task_deadline(conn: sqlite3.Connection, session_id: str, phase: int) -> str | None:
    """その相の制限時間の終わりの時刻．商品ページを表示した時刻（task_shown）から数える.

    商品ページをまだ表示していなければ None（指示を読む時間は制限時間に含めない）.
    """
    shown = _event_time(conn, session_id, "task_shown", phase)
    if not shown:
        return None
    row = conn.execute(
        "SELECT p.time_limit_minutes FROM trial_plan p JOIN trial_session s ON s.experiment_id = p.experiment_id "
        "WHERE s.id = ?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return _iso(
        datetime.fromisoformat(shown)
        + timedelta(minutes=int(row["time_limit_minutes"]))
    )


def remaining_seconds(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> int | None:
    """制限時間までの残りの秒数（0以上）．画面で数えるために渡す."""
    deadline = task_deadline(conn, session_id, phase)
    if deadline is None:
        return None
    left = (
        datetime.fromisoformat(deadline) - datetime.fromisoformat(db.now())
    ).total_seconds()
    return max(0, int(left))


def _expire_task(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """制限時間を過ぎた相を，その時点の記録で終える（未完了，end = time_limit）.

    画面の数え方（JavaScript）に頼らず，次の要求のときにサーバで終える．終わりの時刻は
    気づいた時刻ではなく制限時間の終わりの時刻で残し，作成時間を制限時間で打ち切った値にする．
    制限時間までに確定した質問はそのまま残し，確認していない候補は質問なしのまま残す（D65）.
    """
    deadline = task_deadline(conn, session_id, phase)
    if deadline is None:
        return False
    noticed = db.now()
    if datetime.fromisoformat(noticed) < datetime.fromisoformat(deadline):
        return False
    if _event_time(conn, session_id, "task_confirmed", phase):
        return False
    records = current_records(conn, session_id, phase)
    log(
        conn,
        session_id,
        "task_confirmed",
        phase=phase,
        payload={
            "records": [r["id"] for r in records],
            "end": "time_limit",
            "noticed_at": noticed,
        },
        at=deadline,
    )
    return True


def task_end(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """相の終わり方（TASK_ENDS のキー）．まだ終えていなければ空文字."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND name = 'task_confirmed' AND phase = ? "
        "ORDER BY rowid LIMIT 1",
        (session_id, phase),
    ).fetchone()
    if row is None:
        return ""
    return str(db.jload(row["payload"], {}).get("end") or "finished")


def deadline_passed(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """商品ページを表示した相で，制限時間の終わりの時刻を過ぎたか（記録は書かない）."""
    deadline = task_deadline(conn, session_id, phase)
    return bool(deadline) and datetime.fromisoformat(
        db.now()
    ) >= datetime.fromisoformat(deadline)


def effective_end(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """分析で使う相の終わり方（TASK_ENDS のキーか空）.

    終わり方を記録した相はその値．記録がなくても，商品ページを表示した後に制限時間を過ぎた相は，参加者が
    画面を閉じるなどしてサーバで打ち切る機会がなかった相であり，制限時間で終えた相（time_limit，未完了）と読む．
    制限時間までに確定した質問を使う（制限時間を過ぎた後の要求はまず相を終えるので，それより後の記録はない）．
    どちらでもなければ空（未開始か実施中）．記録は書かない.
    """
    end = task_end(conn, session_id, phase)
    if end:
        return end
    return "time_limit" if deadline_passed(conn, session_id, phase) else ""


def effective_end_time(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> str | None:
    """分析で使う相の終わりの時刻．記録した終わりの時刻か，記録のない time_limit の相では制限時間の終わり."""
    at = _event_time(conn, session_id, "task_confirmed", phase)
    if at:
        return at
    return (
        task_deadline(conn, session_id, phase)
        if deadline_passed(conn, session_id, phase)
        else None
    )


def current_step(conn: sqlite3.Connection, session_id: str) -> str:
    """いまどの画面にいるべきか．記録から導く．制限時間を過ぎた相は，ここで終える."""
    from review_study.privacy.withdrawal import buyer_withdrawn

    if buyer_withdrawn(conn, session_id):
        return "done"
    step = _derive_step(conn, session_id)
    if step in ("task1", "task2") and _expire_task(conn, session_id, int(step[-1])):
        step = _derive_step(conn, session_id)
    return step


def _derive_step(conn: sqlite3.Connection, session_id: str) -> str:
    session = get_session(conn, session_id)
    if session["ended_at"]:
        return "done"
    if not _event_time(conn, session_id, "intro_done"):
        return "intro"
    if not _event_time(conn, session_id, "task_confirmed", 1):
        return "task1"
    if not _rated(conn, session_id, 1):
        return "rating"
    if not _event_time(conn, session_id, "task_confirmed", 2):
        return "task2"
    if is_within(session):
        # 参加者内比較：後半も指定した課題であり，同じ負担の評価を尋ねて属性へ進む．
        return "rating2" if not _rated(conn, session_id, 2) else "profile"
    if not _event_time(conn, session_id, "recall_done"):
        return "recall"
    if not _event_time(conn, session_id, "reflection_done"):
        return "reflection"
    return "profile"


def _rated(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """負担の評価を答えたか．後半の評価は質問のキーに「@2」を付けて保存する."""
    rows = [
        r["question"]
        for r in conn.execute(
            "SELECT question FROM trial_rating WHERE session_id = ?", (session_id,)
        )
    ]
    return (
        any(q.endswith("@2") for q in rows)
        if phase == 2
        else any(not q.endswith("@2") for q in rows)
    )


def rating_values(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> dict[str, int]:
    """相ごとの負担の評価（質問のキーから「@2」を除く）."""
    out = {}
    for r in conn.execute(
        "SELECT question, value FROM trial_rating WHERE session_id = ?", (session_id,)
    ):
        if r["question"].endswith("@2") == (phase == 2):
            out[r["question"].removesuffix("@2")] = r["value"]
    return out


def rating_wording(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """その相の質問紙をどの文言で尋ねたか．rating_saved のない以前の回答は legacy."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'rating_saved' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return (
        str(db.jload(row["payload"], {}).get("wording") or "legacy")
        if row
        else "legacy"
    )


def require_step(conn: sqlite3.Connection, session_id: str, *expected: str) -> None:
    step = current_step(conn, session_id)
    if step not in expected:
        raise TrialError(f"いまはこの操作はできない（現在：{step}）")


def check_intro(
    conn: sqlite3.Connection, session_id: str, answers: dict[str, str]
) -> list[dict[str, Any]]:
    """確認の設問の回答を記録し，誤っている設問を返す（空なら全問正解）."""
    require_step(conn, session_id, "intro")
    wrong = [c for c in INTRO_CHECKS if answers.get(c["key"], "") != c["answer"]]
    log(
        conn,
        session_id,
        "intro_check",
        payload={
            "answers": {c["key"]: answers.get(c["key"], "") for c in INTRO_CHECKS},
            "wrong": [c["key"] for c in wrong],
        },
    )
    return wrong


def complete_intro(conn: sqlite3.Connection, session_id: str) -> None:
    require_step(conn, session_id, "intro")
    log(conn, session_id, "intro_done")


def active_feature(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """いま押されている特徴のボタン．最後の操作から導く．空なら絞り込まない."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'feature_filter' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("feature", "")) if row else ""


def set_feature(
    conn: sqlite3.Connection, session_id: str, phase: int, feature_key: str
) -> None:
    """特徴のボタンを押した（空文字なら絞り込みを解いた）ことを残す."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    keys = {f["key"] for f in (view["digest"] or {}).get("features", [])}
    if feature_key and feature_key not in keys:
        raise TrialError("この商品ページにないトピックである")
    if feature_key and active_unwritten_topic(conn, session_id, phase):
        log(conn, session_id, "unwritten_topic", phase=phase, payload={"topic": ""})
    log(
        conn,
        session_id,
        "feature_filter",
        phase=phase,
        payload={"feature": feature_key},
    )


def active_unwritten_topic(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> str:
    """立場別の反応で選んだ，レビューに記述のないトピック（または「ほかのトピック」）."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'unwritten_topic' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_unwritten_topic(
    conn: sqlite3.Connection, session_id: str, phase: int, topic: str
) -> None:
    """レビューに記述のないトピックを選ぶ（空文字なら閉じる）．特徴の絞り込みは解く."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if topic and topic not in (*view["unwritten_topics"], OTHER_TOPIC):
        raise TrialError("この商品ページにないトピックである")
    if topic and active_feature(conn, session_id, phase):
        log(conn, session_id, "feature_filter", phase=phase, payload={"feature": ""})
    log(conn, session_id, "unwritten_topic", phase=phase, payload={"topic": topic})


NOTE_MAX_CHARS = 200
"""「もっと詳しく知りたい」やトピックに書き添える内容（どのような場合について何を知りたいか）の上限."""


def _check_note(note: str | None) -> str:
    """書き添えた内容の前後の空白を除き，長さを確かめる．空なら書き添えていない."""
    text = " ".join(str(note or "").split())
    if len(text) > NOTE_MAX_CHARS:
        raise TrialError(f"書き添える内容は{NOTE_MAX_CHARS}文字までにしてください")
    return text


def set_topic_want(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    topic: str,
    on: bool,
    *,
    cases: dict[str, str] | None = None,
    forms: list[str] | None = None,
    note: str = "",
    caller: Any = None,
) -> str | None:
    """立場別の反応：トピック（商品属性）について「レビューにないことを知りたい」を付ける（on が偽なら外す）.

    知りたい情報に対応する記述がないときの起点（修士論文5.5）．付けると，選んだトピックを起点として
    記述を起点にした場合と同じ生成の道具で依頼の候補を作る（起点 attribute．指定した記述は空）．
    どのような場合について何を知りたいか（note）は任意で書き添えられ（cases_forms の計画だけ．修士論文の表4），
    内容を変えると新しい記録として付け直し，候補を作り直す．候補は本人が確認して決める（D65）.
    cases と forms（選択式の「どの場合について」「どんな情報を」）は以前の画面の入力で，いまの画面からは送らない.
    """
    session = _writable(conn, session_id, phase, "role")
    view = page(conn, session, phase)
    if topic not in topic_names(view):
        raise TrialError("この商品ページにないトピックである")
    detail: dict[str, Any] = {"topic": topic}
    note = _check_note(note)
    if on and (cases or forms or note):
        if view["ui"]["detail_fields"] != "cases_forms":
            raise TrialError("この計画では，知りたいことを書き添える欄を使わない")
        case_values, form_values = _check_cases(view, cases, forms)
        if case_values or form_values:
            detail |= {"cases": case_values, "forms": form_values}
        if note:
            detail["note"] = note
    current = next(
        (
            r
            for r in current_records(conn, session_id, phase)
            if r["kind"] == "topic" and r["detail"].get("topic") == topic
        ),
        None,
    )
    if not on and current is None:
        return None
    if on and current is not None and current["detail"] == detail:
        return None
    if on and current is None and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "topic",
            "action": "add" if on else "remove",
            "detail": db.jdump(detail),
            "target": current["id"] if current is not None and not on else "",
        },
    )
    if not on:
        return None
    spec = {
        "kind": "detail",
        "start": "attribute",
        "product": view["material"]["name"],
        "target_id": "",
        "target_text": "",
        "context_text": "",
        "topic": topic,
        "cases": detail.get("cases", {}),
        "forms": detail.get("forms", []),
        "note": detail.get("note", ""),
        "lack_types": [],
    }
    _make_request(
        conn,
        session,
        view,
        phase,
        record_id,
        spec,
        caller=caller,
        confirm=view["ui"]["confirm"],
    )
    return record_id


def active_mention_topic(conn: sqlite3.Connection, session_id: str, phase: int) -> str:
    """反応する言及を探すために選んだトピック．最後の操作から導く."""
    row = conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'mention_topic' "
        "ORDER BY rowid DESC LIMIT 1",
        (session_id, phase),
    ).fetchone()
    return str(db.jload(row["payload"], {}).get("topic", "")) if row else ""


def set_mention_topic(
    conn: sqlite3.Connection, session_id: str, phase: int, topic: str
) -> None:
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if topic and topic not in view["mention_topics"]:
        raise TrialError("この商品ページにないトピックである")
    log(conn, session_id, "mention_topic", phase=phase, payload={"topic": topic})


def active_review_topics(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> dict[str, str]:
    """レビューごとに選んだトピック．空文字は，そのレビューで強調を外したことを表す.

    特徴のボタン（またはトピックのボタン）を押すと，レビューごとの選択はすべて解除し，
    選んだ特徴のトピックをどのレビューにも強調する．
    """
    reset = (
        conn.execute(
            "SELECT MAX(rowid) FROM trial_event WHERE session_id = ? AND phase = ? "
            "AND name IN ('feature_filter', 'mention_topic')",
            (session_id, phase),
        ).fetchone()[0]
        or 0
    )
    out: dict[str, str] = {}
    for row in conn.execute(
        "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'review_topic' "
        "AND rowid > ? ORDER BY rowid",
        (session_id, phase, reset),
    ):
        payload = db.jload(row["payload"], {})
        out[str(payload.get("review", ""))] = str(payload.get("topic", ""))
    return out


def set_review_topic(
    conn: sqlite3.Connection, session_id: str, phase: int, review_id: str, topic: str
) -> None:
    """一つのレビューで，強調するトピックを選ぶ（空文字なら，そのレビューの強調を外す）."""
    require_step(conn, session_id, f"task{phase}")
    view = page(conn, get_session(conn, session_id), phase)
    if review_id not in {r["id"] for r in view["reviews"]}:
        raise TrialError("この商品ページのレビューではない")
    if topic and topic not in review_topics(view).get(review_id, []):
        raise TrialError("このレビューに言及のないトピックである")
    log(
        conn,
        session_id,
        "review_topic",
        phase=phase,
        payload={"review": review_id, "topic": topic},
    )


def log_ui_event(
    conn: sqlite3.Connection, session_id: str, phase: int, name: str, target: str
) -> None:
    """トピックを開いた・閉じた，既存の記述を開いた，を残す．記録には数えない."""
    if name not in UI_EVENTS:
        raise TrialError(f"残せない操作: {name}")
    require_step(conn, session_id, f"task{phase}")
    log(conn, session_id, name, phase=phase, payload={"target": target[:80]})


def mark_shown(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """課題の画面を最初に出した時刻を残す．読み込み直しでは上書きしない."""
    if not _event_time(conn, session_id, "task_shown", phase):
        log(conn, session_id, "task_shown", phase=phase)


def mark_brief_shown(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """課題の指示（この画面ですること）を最初に出した時刻を残す."""
    if not _event_time(conn, session_id, "brief_shown", phase):
        log(conn, session_id, "brief_shown", phase=phase)


def brief_done(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """指示を読んだ操作をしたか．するまで商品ページを表示しない."""
    return _event_time(conn, session_id, "brief_done", phase) is not None


def complete_brief(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """指示を読んだ操作．この時点で商品ページを表示するので，課題の開始時刻（task_shown）もここで残す.

    課題時間は「商品ページを表示した時刻から確定した時刻まで」なので，指示を読む時間は
    含めない．指示を読む時間は brief_shown から brief_done までで別に求められる．
    """
    require_step(conn, session_id, f"task{phase}")
    if not brief_done(conn, session_id, phase):
        log(conn, session_id, "brief_done", phase=phase)
    mark_shown(conn, session_id, phase)


# --- 記録 ----------------------------------------------------------------


def _insert_record(conn: sqlite3.Connection, row: dict[str, Any]) -> str:
    record_id = random_id("trc")
    with db.transaction(conn):
        db.insert(
            conn, "trial_record", {"id": record_id, "created_at": db.now(), **row}
        )
    return record_id


def _writable(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    methods: str | tuple[str, ...],
) -> sqlite3.Row:
    require_step(conn, session_id, f"task{phase}")
    session = get_session(conn, session_id)
    allowed = (methods,) if isinstance(methods, str) else methods
    if method_of(session, phase) not in allowed:
        raise TrialError("この方式では使えない操作である")
    return session


def _count(conn: sqlite3.Connection, session_id: str, phase: int) -> int:
    return len(current_records(conn, session_id, phase))


def set_item(
    conn: sqlite3.Connection, session_id: str, phase: int, item_id: str, selected: bool
) -> None:
    session = _writable(conn, session_id, phase, ITEM_METHODS)
    view = page(conn, session, phase)
    if item_id not in view["item_text"]:
        raise TrialError("この商品ページに出していない質問項目である")
    now_selected = any(
        r["kind"] == "item" and r["item_id"] == item_id
        for r in current_records(conn, session_id, phase)
    )
    if now_selected == selected:
        return
    if selected and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "item",
            "action": "add" if selected else "remove",
            "item_id": item_id,
        },
    )
    if selected:
        _fixed_request(
            conn, session_id, phase, record_id, view["item_text"][item_id], "confirmed"
        )


def set_no_match(
    conn: sqlite3.Connection, session_id: str, phase: int, on: bool
) -> None:
    _writable(conn, session_id, phase, ITEM_METHODS)
    now_on = any(
        r["kind"] == "no_match" for r in current_records(conn, session_id, phase)
    )
    if now_on == on:
        return
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "no_match",
            "action": "add" if on else "remove",
        },
    )


def add_free_text(
    conn: sqlite3.Connection, session_id: str, phase: int, text: str, *, topic: str = ""
) -> str:
    """書かれていない事柄を文で書く．自由記述の方式では質問，立場別の反応では属性を添えた短い記述."""
    session = _writable(conn, session_id, phase, ("role", *QUESTION_METHODS))
    body = text.strip()
    if not body:
        raise TrialError("書き込みが空である")
    if len(body) > FREE_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{FREE_TEXT_MAX_CHARS}文字までにする")
    if _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    topic = topic.strip()
    method = method_of(session, phase)
    if topic and method != "role":
        raise TrialError("属性を添えるのは立場別の反応だけである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "free_text",
            "action": "add",
            "text": body,
            "detail": db.jdump({"topic": topic}) if topic else "",
        },
    )
    if method == "role":
        from review_study.llm.requests import unwritten_candidates

        _fixed_request(
            conn,
            session_id,
            phase,
            record_id,
            unwritten_candidates(body, topic)[0]["text"],
            "confirmed",
        )
    else:
        _fixed_request(conn, session_id, phase, record_id, body, "written")
    return record_id


def remove_free_text(
    conn: sqlite3.Connection, session_id: str, phase: int, record_id: str
) -> None:
    _writable(conn, session_id, phase, ("role", *QUESTION_METHODS))
    current = {r["id"] for r in current_records(conn, session_id, phase)}
    if record_id not in current:
        raise TrialError("取り消す書き込みが見つからない")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "free_text",
            "action": "remove",
            "target": record_id,
        },
    )


def set_reaction(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    span_id: str,
    reaction: str,
    *,
    on: bool = True,
    caller: Any = None,
) -> None:
    """文に反応を付ける（on が偽なら外す）．一つの文に複数の反応を付けられる.

    reaction を空文字にすると，その文の反応をすべて外す．要求を表しうる反応
    （詳細希望，難解／不自然）を付けたときは，立場別の反応と同じ推定で依頼を一つ作る．
    汎用の反応には確認の操作がないので，先頭の候補を使う．
    """
    session = _writable(conn, session_id, phase, "reactions")
    view = page(conn, session, phase)
    if span_id not in view["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")
    if reaction and reaction not in REACTIONS:
        raise TrialError(f"反応の種類が不正: {reaction}")
    current = {
        r["reaction"]
        for r in current_records(conn, session_id, phase)
        if r["kind"] == "reaction" and r["span_id"] == span_id
    }
    targets = sorted(current) if not reaction else [reaction]
    for key in targets:
        add = bool(reaction) and on
        if (key in current) == add:
            continue
        if add and _count(conn, session_id, phase) >= RECORDS_MAX:
            raise TrialError(f"記録は{RECORDS_MAX}件までである")
        record_id = _insert_record(
            conn,
            {
                "session_id": session_id,
                "phase": phase,
                "kind": "reaction",
                "action": "add" if add else "remove",
                "span_id": span_id,
                "reaction": key,
            },
        )
        if add and key in NEED_REACTIONS:
            topic, context = _sentence_context(view, span_id)
            spec = {
                "kind": key,
                "product": view["material"]["name"],
                "target_text": view["sentence_text"][span_id],
                "context_text": context,
                "topic": topic,
            }
            _make_request(
                conn,
                session,
                view,
                phase,
                record_id,
                spec,
                caller=caller,
                confirm=False,
            )


def _sentence(
    conn: sqlite3.Connection, session: sqlite3.Row, phase: int, span_id: str
) -> None:
    if span_id not in page(conn, session, phase)["sentence_text"]:
        raise TrialError("この商品ページのレビューの文ではない")


def _buyer_state(
    conn: sqlite3.Connection, session_id: str, phase: int, target: str
) -> dict[str, dict[str, Any]]:
    return {
        r["reaction"]: r
        for r in current_records(conn, session_id, phase)
        if r["kind"] == "buyer" and target in (r["span_id"], r["mention_id"])
    }


def set_buyer_used(
    conn: sqlite3.Connection, session_id: str, phase: int, target: str, on: bool
) -> None:
    """立場別の反応：文か言及に「判断材料になった」を付ける（on が偽なら外す）."""
    session = _writable(conn, session_id, phase, "role")
    column = _target_column(page(conn, session, phase), target)
    state = _buyer_state(conn, session_id, phase, target)
    if ("used" in state) == on:
        return
    if on and _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "buyer",
            "action": "add" if on else "remove",
            column: target,
            "reaction": "used",
        },
    )


def set_buyer_detail(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    target: str,
    types: list[str],
    *,
    cases: dict[str, str] | None = None,
    forms: list[str] | None = None,
    note: str = "",
    remove: bool = False,
    caller: Any = None,
) -> str | None:
    """立場別の反応：文か言及に「もっと詳しく知りたい」を付ける.

    計画の設定が lack_types なら欠けている情報の種類を一つ以上選ぶ．cases_forms なら，
    どのような場合について何を知りたいか（note）を任意で書き添える（何も添えなくてよい．修士論文の表4）．
    cases と forms は以前の画面の選択式の入力で，いまの画面からは送らない．
    `remove` を真にすると外す．内容を変えると，新しい記録として付け直す．付けたときは
    依頼の候補を作り，記録の識別子を返す．
    """
    session = _writable(conn, session_id, phase, "role")
    view = page(conn, session, phase)
    column = _target_column(view, target)
    mode = view["ui"]["detail_fields"]
    chosen: list[str] = []
    detail: dict[str, Any] = {}
    if not remove:
        if mode == "lack_types":
            chosen = [t for t in LACK_TYPES if t in set(types)]
            if len(chosen) != len(set(types)):
                raise TrialError("欠けている情報の種類が不正である")
            if not chosen:
                raise TrialError("足りない情報の種類を1つ以上選んでください")
            if _check_note(note):
                raise TrialError("この計画では，知りたいことを書き添える欄を使わない")
        else:
            if types:
                raise TrialError("この計画では欠けている情報の種類を使わない")
            case_values, form_values = _check_cases(view, cases, forms)
            detail = {"cases": case_values, "forms": form_values}
            if _check_note(note):
                detail["note"] = _check_note(note)
    state = _buyer_state(conn, session_id, phase, target)
    current = state.get("detail")
    text = ",".join(chosen)
    body = db.jdump(detail) if detail else ""
    if remove:
        if current is None:
            return None
    elif (
        current is not None
        and current["text"] == text
        and current["detail_raw"] == body
    ):
        return None
    if (
        not remove
        and current is None
        and _count(conn, session_id, phase) >= RECORDS_MAX
    ):
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "buyer",
            "action": "remove" if remove else "add",
            column: target,
            "reaction": "detail",
            "text": text,
            "detail": body,
        },
    )
    if remove:
        return None
    spec = passage_spec(view, column, target, chosen, detail)
    _make_request(
        conn,
        session,
        view,
        phase,
        record_id,
        spec,
        caller=caller,
        confirm=view["ui"]["confirm"],
    )
    return record_id


# --- 依頼 ----------------------------------------------------------------


REQUEST_OWN_TEXT_MAX = 200


def _insert_request(conn: sqlite3.Connection, row: dict[str, Any]) -> str:
    request_id = random_id("req")
    with db.transaction(conn):
        db.insert(
            conn,
            "request",
            {"id": request_id, "created_at": db.now(), "run_id": None, **row},
        )
    return request_id


def _make_request(
    conn: sqlite3.Connection,
    session: sqlite3.Row,
    view: dict[str, Any],
    phase: int,
    record_id: str,
    spec: dict[str, Any],
    *,
    caller: Any = None,
    confirm: bool,
) -> str:
    """反応から依頼の候補を作る．確認する設定なら確認待ち，しなければ先頭の候補を使う.

    生成できなかった場合（on_failure = fail）は候補なしの依頼として残す．本人は「どれでもない」で
    書ける．生成にかかった時間と起点（passage＝記述，attribute＝トピック）は generation の出来事に残し，
    課題時間の内訳と起点ごとの件数に使う．
    """
    import time

    from review_study.llm.requests import candidates_for

    ui = view["ui"]
    condition = condition_of(session, phase)
    started = time.monotonic()
    candidates, method, run_id = candidates_for(
        generation_input(view, spec, condition),
        ui["inference"],
        caller=caller,
        vocab=view["vocab"],
        n=ui["candidates"],
        attempts=ui["attempts"],
        on_failure=ui["on_failure"],
    )
    wait_ms = int((time.monotonic() - started) * 1000)
    top = candidates[0] if candidates else {"text": "", "options": []}
    if not candidates:
        confirm = True  # 候補がないので確認待ちにし，確定時に質問なしとして残す
    request_id = _insert_request(
        conn,
        {
            "session_id": session["id"],
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump(candidates),
            "chosen": None if confirm else 0,
            "text": "" if confirm else top["text"],
            "options": db.jdump([] if confirm else top["options"]),
            "origin": "pending" if confirm else "inferred",
            "inference": method,
            "run_id": run_id,
        },
    )
    log(
        conn,
        session["id"],
        "generation",
        phase=phase,
        payload={
            "record_id": record_id,
            "condition": condition,
            "inference": method,
            "wait_ms": wait_ms,
            "candidates": len(candidates),
            "start": spec.get("start", "passage"),
        },
    )
    return request_id


def _fixed_request(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    record_id: str,
    text: str,
    origin: str,
) -> str:
    """購入検討者が選んだ質問項目や，書いた文をそのまま使う依頼."""
    return _insert_request(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump([{"text": text, "options": []}]),
            "chosen": 0,
            "text": text,
            "options": "[]",
            "origin": origin,
            "inference": "",
        },
    )


def requests_of(
    conn: sqlite3.Connection, session_id: str, phase: int, *, as_of: str | None = None
) -> dict[str, dict[str, Any]]:
    """いま有効な記録ごとの，最後の依頼．as_of を渡すと，その時刻までの記録と依頼の行だけを使う."""
    current = {r["id"] for r in current_records(conn, session_id, phase, as_of=as_of)}
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(
        "SELECT * FROM request WHERE session_id = ? AND phase = ? ORDER BY rowid",
        (session_id, phase),
    ):
        if r["record_id"] in current and at_or_before(r["created_at"], as_of):
            out[r["record_id"]] = {
                **dict(r),
                "candidates": db.jload(r["candidates"], []),
                "options": db.jload(r["options"], []),
            }
    return out


def confirm_request(
    conn: sqlite3.Connection,
    session_id: str,
    phase: int,
    record_id: str,
    choice: int,
    text: str = "",
) -> None:
    """購入検討者が依頼の候補を選ぶ．choice が -1 なら「どれでもない」として自分で書く."""
    require_step(conn, session_id, f"task{phase}")
    request = requests_of(conn, session_id, phase).get(record_id)
    if request is None:
        raise TrialError("確かめる依頼が見つからない")
    if choice == -1:
        body = text.strip()
        if not body:
            raise TrialError("「どれでもない」ときは，知りたいことを短く書いてください")
        if len(body) > REQUEST_OWN_TEXT_MAX:
            raise TrialError(f"{REQUEST_OWN_TEXT_MAX}文字までにしてください")
        row = {"chosen": -1, "text": body, "options": "[]", "origin": "own_text"}
    else:
        if not 0 <= choice < len(request["candidates"]):
            raise TrialError("候補から選んでください")
        c = request["candidates"][choice]
        row = {
            "chosen": choice,
            "text": c["text"],
            "options": db.jdump(c["options"]),
            "origin": "confirmed",
        }
    _insert_request(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "record_id": record_id,
            "candidates": db.jdump(request["candidates"]),
            "inference": request["inference"],
            **row,
        },
    )


def add_comment(
    conn: sqlite3.Connection, session_id: str, phase: int, span_id: str, text: str
) -> str:
    """文へのコメント（予備調査だけの方式）：レビューの文にコメントを書く."""
    session = _writable(conn, session_id, phase, "comments")
    _sentence(conn, session, phase, span_id)
    body = text.strip()
    if not body:
        raise TrialError("コメントが空である")
    if len(body) > FREE_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{FREE_TEXT_MAX_CHARS}文字までにする")
    if _count(conn, session_id, phase) >= RECORDS_MAX:
        raise TrialError(f"記録は{RECORDS_MAX}件までである")
    record_id = _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "comment",
            "action": "add",
            "span_id": span_id,
            "text": body,
        },
    )
    _fixed_request(conn, session_id, phase, record_id, body, "written")
    return record_id


def remove_comment(
    conn: sqlite3.Connection, session_id: str, phase: int, record_id: str
) -> None:
    _writable(conn, session_id, phase, "comments")
    current = {
        r["id"]
        for r in current_records(conn, session_id, phase)
        if r["kind"] == "comment"
    }
    if record_id not in current:
        raise TrialError("取り消すコメントが見つからない")
    _insert_record(
        conn,
        {
            "session_id": session_id,
            "phase": phase,
            "kind": "comment",
            "action": "remove",
            "target": record_id,
        },
    )


def at_or_before(created_at: str, cutoff: str | None) -> bool:
    """記録の時刻が cutoff 以前か（cutoff が None なら常に真）."""
    return cutoff is None or datetime.fromisoformat(
        created_at
    ) <= datetime.fromisoformat(cutoff)


def current_records(
    conn: sqlite3.Connection, session_id: str, phase: int, *, as_of: str | None = None
) -> list[dict[str, Any]]:
    """いま有効な記録．取り消されたものは除く．識別子は有効な追加の行の id.

    as_of を渡すと，その時刻までに書いた行だけで組み立てる（相の終わりの時刻までの記録．confirmed_records）．
    """
    rows = [
        r
        for r in conn.execute(
            "SELECT * FROM trial_record WHERE session_id = ? AND phase = ? ORDER BY rowid",
            (session_id, phase),
        )
        if at_or_before(r["created_at"], as_of)
    ]
    items: dict[str, sqlite3.Row | None] = {}
    reactions: dict[tuple[str, str], sqlite3.Row | None] = {}
    no_match: sqlite3.Row | None = None
    free: dict[str, sqlite3.Row] = {}
    buyer: dict[tuple[str, str], sqlite3.Row | None] = {}
    topic_wants: dict[str, sqlite3.Row | None] = {}
    for r in rows:
        if r["kind"] == "item":
            items[r["item_id"]] = r if r["action"] == "add" else None
        elif r["kind"] == "reaction":
            reactions[(r["span_id"], r["reaction"])] = (
                r if r["action"] == "add" else None
            )
        elif r["kind"] == "buyer":
            buyer[(r["span_id"] or r["mention_id"], r["reaction"])] = (
                r if r["action"] == "add" else None
            )
        elif r["kind"] == "topic":
            topic_wants[db.jload(r["detail"], {}).get("topic", "")] = (
                r if r["action"] == "add" else None
            )
        elif r["kind"] == "no_match":
            no_match = r if r["action"] == "add" else None
        elif r["kind"] in ("free_text", "comment"):
            if r["action"] == "add":
                free[r["id"]] = r
            else:
                free.pop(r["target"], None)
    chosen = [r for r in items.values() if r is not None]
    chosen += [r for r in reactions.values() if r is not None]
    chosen += [r for r in buyer.values() if r is not None]
    chosen += [r for r in topic_wants.values() if r is not None]
    chosen += list(free.values())
    if no_match is not None:
        chosen.append(no_match)
    chosen.sort(key=lambda r: r["created_at"])
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "item_id": r["item_id"],
            "span_id": r["span_id"],
            "reaction": r["reaction"],
            "text": r["text"],
            "mention_id": r["mention_id"],
            "detail_raw": r["detail"],
            "detail": db.jload(r["detail"], {}),
        }
        for r in chosen
    ]


def describe_records(
    records: list[dict[str, Any]], view: dict[str, Any]
) -> list[dict[str, Any]]:
    """記録を人が読める文にする．採点と聞き取りで使う."""
    out = []
    for r in records:
        if r["kind"] == "item":
            text = view["item_text"].get(r["item_id"], "（質問項目）")
        elif r["kind"] == "free_text":
            topic = (r.get("detail") or {}).get("topic", "")
            text = f"{topic}について：{r['text']}" if topic else r["text"]
        elif r["kind"] == "reaction":
            sentence = view["sentence_text"].get(r["span_id"], "")
            text = (
                f"{quote(sentence)}に「{REACTIONS.get(r['reaction'], r['reaction'])}」"
            )
        elif r["kind"] == "buyer":
            if r["mention_id"]:
                sentence = (
                    view["mentions"].get(r["mention_id"], {}).get("target_text", "")
                )
            else:
                sentence = view["sentence_text"].get(r["span_id"], "")
            text = f"{quote(sentence)}に「{buyer_label(r)}」"
        elif r["kind"] == "comment":
            sentence = view["sentence_text"].get(r["span_id"], "")
            text = f"{quote(sentence)}へのコメント{quote(r['text'])}"
        elif r["kind"] == "topic":
            text = f"「{r['detail'].get('topic', '')}」について，レビューにないことを知りたい"
        else:
            text = "当てはまるものがない"
        out.append({**r, "display": text, "counts": counts_for_scoring(r)})
    return out


def record_groups(
    records: list[dict[str, Any]],
    view: dict[str, Any],
    requests: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """参加者の記録の欄に出す行．同じ記述への反応は一行にまとめ，反応と状態を印で示す.

    excerpt は対象の原文（括弧を付けない），tags は付けた反応，pending は候補を確かめていない
    （確定すると先頭の候補を使う）こと，failed は候補を作れなかったこと，question は使用経験者に
    伝わる質問の文である．
    """
    rows: dict[str, dict[str, Any]] = {}
    for r in records:
        if r["kind"] == "no_match":
            continue
        if r["kind"] in ("buyer", "reaction", "comment"):
            target = r["mention_id"] or r["span_id"]
            excerpt = (
                view["mentions"].get(r["mention_id"], {}).get("target_text", "")
                if r["mention_id"]
                else view["sentence_text"].get(r["span_id"], "")
            )
            key = f"t:{target}"
        elif r["kind"] == "topic":
            excerpt, key = r["detail"].get("topic", ""), f"r:{r['id']}"
        elif r["kind"] == "item":
            excerpt, key = view["item_text"].get(r["item_id"], ""), f"r:{r['id']}"
        else:
            excerpt, key = r["text"], f"r:{r['id']}"
        row = rows.setdefault(
            key,
            {
                "key": key,
                "kind": r["kind"],
                "excerpt": excerpt,
                "tags": [],
                "pending": False,
                "failed": False,
                "question": "",
            },
        )
        if r["kind"] == "buyer":
            row["tags"].append(
                {
                    "label": buyer_label(r),
                    "tone": "ok" if r["reaction"] == "used" else "detail",
                }
            )
        elif r["kind"] == "reaction":
            row["tags"].append(
                {"label": REACTIONS.get(r["reaction"], r["reaction"]), "tone": ""}
            )
        elif r["kind"] == "comment":
            row["tags"].append({"label": "コメント", "tone": ""})
        elif r["kind"] == "topic":
            row["tags"].append(
                {"label": "レビューにないことを知りたい", "tone": "detail"}
            )
        elif r["kind"] == "free_text" and (r.get("detail") or {}).get("topic"):
            row["tags"].append({"label": r["detail"]["topic"], "tone": ""})
        request = requests.get(r["id"])
        if request is not None and r["kind"] in ("buyer", "topic"):
            row["pending"] = row["pending"] or request["origin"] == "pending"
            row["failed"] = row["failed"] or request["inference"].startswith("failed")
            row["question"] = (
                request["text"] or row["question"]
            )  # 確認していない候補は質問として示さない
    return list(rows.values())


def buyer_label(record: dict[str, Any]) -> str:
    """立場別の反応の文への反応を，画面と受け手に示す言い方にする."""
    if record["reaction"] == "used":
        return BUYER_REACTIONS["used"]
    types = [LACK_TYPES[t] for t in record["text"].split(",") if t in LACK_TYPES]
    detail = record.get("detail") or {}
    if detail:
        from review_study.llm.requests import FORMS, case_phrase

        parts = []
        if detail.get("cases"):
            parts.append(case_phrase(detail["cases"]))
        parts += [FORMS[f] for f in detail.get("forms", []) if f in FORMS]
        if detail.get("note"):
            parts.append(quote(detail["note"]))
        types = types + parts
    return (
        f"{BUYER_REACTIONS['detail']}：{'，'.join(types)}"
        if types
        else BUYER_REACTIONS["detail"]
    )


def counts_for_scoring(record: dict[str, Any]) -> bool:
    """採点と適合率の分母に入る記録か.

    「判断材料になった」は要求を表すものではないので，受け手に解釈させない．
    対照（答えが書かれている要求）への肯定の反応として別に数える．
    """
    if record["kind"] in ("item", "free_text", "comment", "topic"):
        return True
    if record["kind"] == "reaction":
        return record["reaction"] in NEED_REACTIONS
    if record["kind"] == "buyer":
        return record["reaction"] == "detail"
    return False


def confirm_task(conn: sqlite3.Connection, session_id: str, phase: int) -> None:
    """「終了」のボタンで相を終える（end = finished）．本人が確認していない依頼は確認待ち（pending）のまま残し，質問なしとして扱う.

    確認なしに先頭の候補を送らない（D65）．以前の試作が残した unconfirmed の行は読めるようにしておく.
    """
    require_step(conn, session_id, f"task{phase}")
    records = current_records(conn, session_id, phase)
    log(
        conn,
        session_id,
        "task_confirmed",
        phase=phase,
        payload={"records": [r["id"] for r in records], "end": "finished"},
    )


def save_ratings(
    conn: sqlite3.Connection,
    session_id: str,
    values: dict[str, int],
    reasons: dict[str, str] | None = None,
    *,
    phase: int = 1,
) -> None:
    """5段階の評価と，そう答えた理由（任意）を保存する.

    理由は，選んだ段階が何を指しているか（例えば「負担だった」の中身が時間か，
    言葉にすることか）を知るために尋ねる．答える負担を増やしすぎないよう任意にする．
    参加者内比較では後半のあとにも尋ね（phase = 2），質問のキーに「@2」を付ける．
    """
    require_step(conn, session_id, "rating" if phase == 1 else "rating2")
    suffix = "@2" if phase == 2 else ""
    reasons = {k: str(v).strip() for k, v in (reasons or {}).items()}
    if set(values) != set(RATING_QUESTIONS):
        raise TrialError("すべての質問に答える")
    if any(int(v) not in RATING_SCALE for v in values.values()):
        raise TrialError("回答は1〜5で選ぶ")
    if set(reasons) - set(RATING_QUESTIONS):
        raise TrialError("質問にない理由がある")
    if any(len(v) > RATING_REASON_MAX_CHARS for v in reasons.values()):
        raise TrialError(f"理由は{RATING_REASON_MAX_CHARS}文字までにする")
    with db.transaction(conn):
        for key, value in values.items():
            db.insert(
                conn,
                "trial_rating",
                {
                    "id": random_id("trt"),
                    "session_id": session_id,
                    "question": key + suffix,
                    "value": int(value),
                    "reason": reasons.get(key, ""),
                    "created_at": db.now(),
                },
            )
    log(
        conn,
        session_id,
        "rating_saved",
        phase=phase,
        payload={"wording": RATING_WORDING},
    )


def recall_items(conn: sqlite3.Connection, session_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM recall_item WHERE session_id = ? ORDER BY ord", (session_id,)
        )
    )


def add_recall(conn: sqlite3.Connection, session_id: str, text: str) -> str:
    """後半のあとに，思い出して書き出したことを1件保存する."""
    require_step(conn, session_id, "recall")
    session = get_session(conn, session_id)
    limit = conn.execute(
        "SELECT recall_max FROM trial_plan WHERE experiment_id = ?",
        (session["experiment_id"],),
    ).fetchone()["recall_max"]
    body = text.strip()
    if not body:
        raise TrialError("書き出しが空である")
    if len(body) > RECALL_TEXT_MAX_CHARS:
        raise TrialError(f"1件は{RECALL_TEXT_MAX_CHARS}文字までにする")
    rows = recall_items(conn, session_id)
    if len(rows) >= limit:
        raise TrialError(f"書き出せるのは{limit}件までである")
    recall_id = random_id("rcl")
    with db.transaction(conn):
        db.insert(
            conn,
            "recall_item",
            {
                "id": recall_id,
                "session_id": session_id,
                "ord": len(rows) + 1,
                "text": body,
                "created_at": db.now(),
            },
        )
    return recall_id


def finish_recall(conn: sqlite3.Connection, session_id: str) -> None:
    require_step(conn, session_id, "recall")
    log(conn, session_id, "recall_done")


def reflection_targets(
    conn: sqlite3.Connection, session_id: str
) -> list[dict[str, Any]]:
    """理由を尋ねる記録．前半と後半の確定した記録から「当てはまるものがない」を除いたもの."""
    session = get_session(conn, session_id)
    out = []
    for phase in (1, 2):
        view = page(conn, session, phase)
        records = [
            r
            for r in confirmed_records(conn, session_id, phase)
            if r["kind"] != "no_match"
        ]
        for r in describe_records(records, view):
            out.append({**r, "phase": phase, "ask_use": phase == 2})
    return out


def reflection_questions(conn: sqlite3.Connection, session_id: str) -> dict[str, str]:
    """全体についての問い．要約を出していない計画では，要約についての問いを出さない."""
    session = get_session(conn, session_id)
    questions = {
        "hard": REFLECTION_GENERAL["hard"],
        "missing": REFLECTION_GENERAL["missing"][session["method"]],
    }
    if any(page(conn, session, phase)["digest"] for phase in (1, 2)):
        questions["digest"] = REFLECTION_GENERAL["digest"]
    return questions


def save_reflection(
    conn: sqlite3.Connection,
    session_id: str,
    per_record: dict[str, dict[str, str]],
    general: dict[str, str],
) -> None:
    """記録ごとの理由（必須）と使い道（後半だけ，任意），全体の感想（任意）を保存する."""
    require_step(conn, session_id, "reflection")
    targets = reflection_targets(conn, session_id)
    method = get_session(conn, session_id)["method"]
    rows = []
    for t in targets:
        answer = per_record.get(t["id"], {})
        reason = str(answer.get("reason", "")).strip()
        if not reason:
            raise TrialError("記録ごとに理由を書いてください")
        use = str(answer.get("use", "")).strip() if t["ask_use"] else ""
        if len(reason) > REFLECTION_MAX_CHARS or len(use) > REFLECTION_MAX_CHARS:
            raise TrialError(f"1つの欄は{REFLECTION_MAX_CHARS}文字までにする")
        rows.append(("reason", t["id"], reason))
        if use:
            rows.append(("use", t["id"], use))
        if t["ask_use"]:
            origin = str(answer.get("origin", ""))
            importance = str(answer.get("importance", ""))
            if origin not in REFLECTION_ORIGIN_CHOICES[method]:
                raise TrialError("後半の記録ごとに，気になった時点を選んでください")
            if importance not in REFLECTION_IMPORTANCE_CHOICES:
                raise TrialError("後半の記録ごとに，大事さを選んでください")
            rows.append(("origin", t["id"], origin))
            rows.append(("importance", t["id"], importance))
    allowed = reflection_questions(conn, session_id)
    for key, value in general.items():
        if key not in allowed:
            raise TrialError(f"質問にない項目: {key}")
        value = str(value).strip()
        if len(value) > GENERAL_MAX_CHARS:
            raise TrialError(f"1つの欄は{GENERAL_MAX_CHARS}文字までにする")
        if value:
            rows.append((key, None, value))
    with db.transaction(conn):
        for question, record_id, value in rows:
            db.insert(
                conn,
                "trial_answer",
                {
                    "id": random_id("tan"),
                    "session_id": session_id,
                    "stage": "reflection",
                    "question": question,
                    "record_id": record_id,
                    "value": value,
                    "created_at": db.now(),
                },
            )
    log(conn, session_id, "reflection_done")


def profile_questions(
    conn: sqlite3.Connection, session_id: str
) -> dict[str, tuple[str, tuple[str, ...]]]:
    """属性の質問．商品ごとの使用経験の質問を加える."""
    session = get_session(conn, session_id)
    questions = dict(PROFILE_QUESTIONS)
    for phase in (1, 2):
        name = page(conn, session, phase)["material"]["name"]
        questions[f"own_{phase}"] = (
            f"「{name}」を使ったことがありますか",
            PRODUCT_EXPERIENCE,
        )
    return questions


def save_profile(
    conn: sqlite3.Connection, session_id: str, values: dict[str, str]
) -> None:
    """属性を保存し，セッションを終える."""
    require_step(conn, session_id, "profile")
    questions = profile_questions(conn, session_id)
    if set(values) != set(questions):
        raise TrialError("すべての質問に答える（答えたくない場合は「答えない」を選ぶ）")
    for key, value in values.items():
        options = questions[key][1]
        if not options:
            low, high = AGE_RANGE
            if not value.strip().isdigit() or not low <= int(value) <= high:
                raise TrialError(f"年齢は{low}〜{high}の数字で入力する")
        elif value not in options:
            raise TrialError(f"選択肢にない回答: {key}")
    with db.transaction(conn):
        for key, value in values.items():
            db.insert(
                conn,
                "trial_answer",
                {
                    "id": random_id("tan"),
                    "session_id": session_id,
                    "stage": "profile",
                    "question": key,
                    "record_id": None,
                    "value": value,
                    "created_at": db.now(),
                },
            )
    log(conn, session_id, "profile_done")
    conn.execute(
        "UPDATE trial_session SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (db.now(), session_id),
    )


def answers(conn: sqlite3.Connection, session_id: str, stage: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM trial_answer WHERE session_id = ? AND stage = ? ORDER BY rowid",
            (session_id, stage),
        )
    )


def add_interview_note(
    conn: sqlite3.Connection, session_id: str, text: str, author: str = ""
) -> None:
    get_session(conn, session_id)
    body = text.strip()
    if not body:
        raise TrialError("メモが空である")
    with db.transaction(conn):
        db.insert(
            conn,
            "interview_note",
            {
                "id": random_id("int"),
                "session_id": session_id,
                "author": author.strip(),
                "text": body,
                "created_at": db.now(),
            },
        )


# --- 採点 ----------------------------------------------------------------


def confirmed_records(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> list[dict[str, Any]]:
    """相を終えた時点の記録．終えていない相は空.

    終えた時刻（終了のボタンか制限時間．終わり方の記録がなくても制限時間を過ぎた相は制限時間の終わり．
    effective_end_time）より後に書いた行は使わない．通常の操作は制限時間を過ぎるとまず相を終えるので
    後の行はできないが，その手順を通らない経路で書いた行があっても分析・対応づけ・割り当てに入れない．
    """
    if not effective_end(conn, session_id, phase):
        return []
    return current_records(
        conn, session_id, phase, as_of=effective_end_time(conn, session_id, phase)
    )


def confirmed_requests(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> dict[str, dict[str, Any]]:
    """相を終えた時点の記録ごとの最後の依頼（終えた時刻より後に確定した依頼は使わない）．終えていない相は空."""
    if not effective_end(conn, session_id, phase):
        return {}
    return requests_of(
        conn, session_id, phase, as_of=effective_end_time(conn, session_id, phase)
    )


# --- 集計 ----------------------------------------------------------------
