"""以前の参加者間実験の解釈・採点・集計．現在の研究2の本分析では使わない．"""

from __future__ import annotations

import random
import sqlite3
import statistics
from typing import Any

from review_study.core import db
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, random_id
from review_study.core.timing import _seconds
from review_study.studies.study2.design import (
    H1_CONTRAST,
    ITEM_METHODS,
    LEVELS,
    METHOD_LABELS_JA,
    OPERATION_CAP_SEC,
    OPERATION_EVENTS,
    POSITIVE_REACTIONS,
    PRIMARY_CONTRAST,
    RATING_QUESTIONS,
)
from review_study.studies.study2.invitations import get_session, slot_for_phase
from review_study.studies.study2.pages import page
from review_study.studies.study2.planning import arms, enabled_methods, plan
from review_study.studies.study2.tasks import (
    _event_time,
    answers,
    confirmed_records,
    counts_for_scoring,
    describe_records,
    recall_items,
    task_end,
)

REQUIRED_CODERS = 2

INTERPRETATION_MAX_CHARS = 300


def _phase1_targets(
    conn: sqlite3.Connection, experiment_id: str, methods: list[str] | None
) -> list[tuple[sqlite3.Row, dict[str, Any], dict[str, Any]]]:
    """（セッション，前半の商品ページ，採点の対象になる記録）の並び."""
    methods = methods or [a["method"] for a in arms(conn, experiment_id)]
    out = []
    for session in conn.execute(
        "SELECT * FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
        (experiment_id,),
    ):
        if session["method"] not in methods:
            continue
        records = confirmed_records(conn, session["id"], 1)
        if not records:
            continue
        view = page(conn, session, 1)
        for r in describe_records(records, view):
            if r["counts"]:
                out.append((session, view, r))
    return out


def _check_person(name: str, role: str) -> str:
    name = name.strip()
    if not name:
        raise TrialError(f"{role}の名前が要る")
    return name


def interpretation_queue(
    conn: sqlite3.Connection,
    experiment_id: str,
    receiver: str,
    *,
    methods: list[str] | None = None,
) -> list[dict[str, Any]]:
    """受け手が解釈する前半の記録．状況の文と指定要求は渡さず，商品名と記録だけを渡す."""
    receiver = _check_person(receiver, "受け手")
    done = {
        r["record_id"]
        for r in conn.execute(
            "SELECT DISTINCT record_id FROM interpretation WHERE receiver = ?",
            (receiver,),
        )
    }
    out = [
        {
            "record_id": r["id"],
            "display": r["display"],
            "product": view["material"]["name"],
        }
        for _, view, r in _phase1_targets(conn, experiment_id, methods)
        if r["id"] not in done
    ]
    seed = int(checksum(f"{experiment_id}:receiver:{receiver}")[:12], 16)
    random.Random(seed).shuffle(out)
    return out


def save_interpretation(
    conn: sqlite3.Connection, receiver: str, record_id: str, text: str
) -> str:
    receiver = _check_person(receiver, "受け手")
    record = conn.execute(
        "SELECT * FROM trial_record WHERE id = ?", (record_id,)
    ).fetchone()
    if record is None or record["phase"] != 1 or record["action"] != "add":
        raise TrialError("解釈の対象ではない記録である")
    body = text.strip()
    if not body:
        raise TrialError("解釈が空である")
    if len(body) > INTERPRETATION_MAX_CHARS:
        raise TrialError(f"解釈は{INTERPRETATION_MAX_CHARS}文字までにする")
    interpretation_id = random_id("itp")
    with db.transaction(conn):
        db.insert(
            conn,
            "interpretation",
            {
                "id": interpretation_id,
                "receiver": receiver,
                "record_id": record_id,
                "text": body,
                "created_at": db.now(),
            },
        )
    return interpretation_id


def _latest_interpretations(
    conn: sqlite3.Connection, record_ids: list[str]
) -> dict[tuple[str, str], sqlite3.Row]:
    """（受け手，記録）ごとの最後の解釈."""
    if not record_ids:
        return {}
    marks = ", ".join("?" for _ in record_ids)
    out: dict[tuple[str, str], sqlite3.Row] = {}
    for r in conn.execute(
        f"SELECT * FROM interpretation WHERE record_id IN ({marks}) ORDER BY rowid",
        tuple(record_ids),
    ):
        out[(r["receiver"], r["record_id"])] = r
    return out


def coding_queue(
    conn: sqlite3.Connection,
    experiment_id: str,
    coder: str,
    *,
    include_done: bool = False,
    methods: list[str] | None = None,
) -> list[dict[str, Any]]:
    """採点する解釈．元の記録と方式は伏せ，採点者ごとに決まった順に並べる.

    採点者は自分の書いた解釈を採点しない．
    """
    coder = _check_person(coder, "採点者")
    done = {
        r["interpretation_id"]
        for r in conn.execute(
            "SELECT DISTINCT interpretation_id FROM coding_extra WHERE coder = ?",
            (coder,),
        )
    }
    targets = _phase1_targets(conn, experiment_id, methods)
    latest = _latest_interpretations(conn, [r["id"] for _, _, r in targets])
    scenario_of = {r["id"]: view["slot"]["scenario_id"] for _, view, r in targets}
    out = []
    for (receiver, record_id), itp in latest.items():
        if receiver == coder or (itp["id"] in done and not include_done):
            continue
        out.append(
            {
                "interpretation_id": itp["id"],
                "text": itp["text"],
                "scenario_id": scenario_of[record_id],
            }
        )
    seed = int(checksum(f"{experiment_id}:{coder}")[:12], 16)
    out.sort(key=lambda x: x["interpretation_id"])
    random.Random(seed).shuffle(out)
    return out


def save_coding(
    conn: sqlite3.Connection,
    coder: str,
    interpretation_id: str,
    levels: dict[str, str],
    extra: int,
    conditions: dict[str, bool] | None = None,
) -> None:
    """1件の解釈について，指定要求ごとの判断と，指定要求に当たらない要求の数を保存する.

    `levels` は種類の水準（一致，一部一致，当たらない）．`conditions` は条件の値を持つ
    指定要求について，条件の値まで一致したか．条件の値まで一致したものは，種類の水準でも
    一致としなければならない（採点の規則）．
    """
    coder = _check_person(coder, "採点者")
    itp = conn.execute(
        "SELECT * FROM interpretation WHERE id = ?", (interpretation_id,)
    ).fetchone()
    if itp is None:
        raise TrialError("採点の対象ではない解釈である")
    if itp["receiver"] == coder:
        raise TrialError("自分の書いた解釈は採点しない")
    record = conn.execute(
        "SELECT * FROM trial_record WHERE id = ?", (itp["record_id"],)
    ).fetchone()
    session = get_session(conn, record["session_id"])
    slot = slot_for_phase(conn, session, 1)
    with_condition = {
        n["id"]: bool(n["condition_value"])
        for n in conn.execute(
            "SELECT id, condition_value FROM scenario_need WHERE scenario_id = ?",
            (slot["scenario_id"],),
        )
    }
    needs = set(with_condition)
    if set(levels) != needs:
        raise TrialError("課題に含めたすべての知りたいことについて判断する")
    if any(v not in LEVELS for v in levels.values()):
        raise TrialError("判断は「一致」「一部一致」「当たらない」から選ぶ")
    conditions = conditions or {}
    if any(not with_condition.get(k, False) for k in conditions):
        raise TrialError("条件の値を持たない指定要求に，条件の水準の判断はない")
    if any(on and levels[k] != "match" for k, on in conditions.items()):
        raise TrialError("条件の値まで一致した解釈は，種類の水準でも「一致」にする")
    if int(extra) < 0:
        raise TrialError("指定要求に当たらない要求の数は0以上")
    with db.transaction(conn):
        for need_id, level in levels.items():
            db.insert(
                conn,
                "coding",
                {
                    "id": random_id("cod"),
                    "coder": coder,
                    "interpretation_id": interpretation_id,
                    "record_id": itp["record_id"],
                    "need_id": need_id,
                    "level": level,
                    "condition": (
                        ("match" if conditions.get(need_id) else "none")
                        if with_condition[need_id]
                        else "na"
                    ),
                    "created_at": db.now(),
                },
            )
        db.insert(
            conn,
            "coding_extra",
            {
                "id": random_id("cex"),
                "coder": coder,
                "interpretation_id": interpretation_id,
                "extra": int(extra),
                "created_at": db.now(),
            },
        )


def _latest_codes(
    conn: sqlite3.Connection, interpretation_ids: list[str]
) -> tuple[
    dict[tuple[str, str, str], str],
    dict[tuple[str, str], int],
    dict[tuple[str, str, str], str],
]:
    """（採点者，解釈，知りたいこと）ごとの最後の判断，（採点者，解釈）ごとの最後の要求数，
    （採点者，解釈，知りたいこと）ごとの最後の条件の水準の判断."""
    if not interpretation_ids:
        return {}, {}, {}
    marks = ", ".join("?" for _ in interpretation_ids)
    levels: dict[tuple[str, str, str], str] = {}
    conditions: dict[tuple[str, str, str], str] = {}
    for r in conn.execute(
        f"SELECT * FROM coding WHERE interpretation_id IN ({marks}) ORDER BY rowid",
        tuple(interpretation_ids),
    ):
        levels[(r["coder"], r["interpretation_id"], r["need_id"])] = r["level"]
        conditions[(r["coder"], r["interpretation_id"], r["need_id"])] = r["condition"]
    extras: dict[tuple[str, str], int] = {}
    for r in conn.execute(
        f"SELECT * FROM coding_extra WHERE interpretation_id IN ({marks}) ORDER BY rowid",
        tuple(interpretation_ids),
    ):
        extras[(r["coder"], r["interpretation_id"])] = r["extra"]
    return levels, extras, conditions


LOSS_KINDS = (
    "vague",
    "not_in_candidates",
    "not_selected",
    "not_written",
    "not_expressible",
)

LOSS_LABELS_JA = {
    "vague": "あいまいで伝わらなかった（一部一致だけ）",
    "not_in_candidates": "質問項目の一覧になかった",
    "not_selected": "一覧にあったが選ばれなかった",
    "not_written": "書かれなかった（反応が付かなかった）",
    "not_expressible": "方式の操作では表せない",
}


def _losses(
    method: str, main: list[dict[str, Any]], matched: set[str], partial: set[str]
) -> dict[str, int]:
    out = dict.fromkeys(LOSS_KINDS, 0)
    for n in main:
        if n["id"] in matched:
            continue
        if n["id"] in partial:
            out["vague"] += 1
        elif n["kind"] == "unwritten" and method in ITEM_METHODS:
            out["not_selected" if n["in_items"] else "not_in_candidates"] += 1
        elif (n["kind"] == "unwritten" and method == "reactions") or (
            n["kind"] == "insufficient" and method == "items"
        ):
            # 汎用の反応には書かれていない事柄を記録する操作がなく，質問項目だけの方式には
            # 文に記録する操作がない．
            out["not_expressible"] += 1
        else:
            out["not_written"] += 1
    return out


def _scores(
    method: str,
    records: list[dict[str, Any]],
    needs: list[dict[str, Any]],
    itp_of: dict[str, str],
    coder: str,
    levels: dict[tuple[str, str, str], str],
    extras: dict[tuple[str, str], int],
    conditions: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    """受け手1人と採点者1人の組での値."""
    main = [n for n in needs if not n["answered"]]
    answered = [n for n in needs if n["answered"]]

    def level(record_id: str, need_id: str) -> str:
        return levels[(coder, itp_of[record_id], need_id)]

    units = 0
    hits = 0
    partial_records = 0
    for r in records:
        matched = [n for n in needs if level(r["id"], n["id"]) == "match"]
        # 要求の単位で数える．どれにも当たらず，数も0とされた記録も1単位とする．
        units += max(1, len(matched) + extras[(coder, itp_of[r["id"]])])
        hits += sum(1 for n in matched if not n["answered"])
        if not matched and any(level(r["id"], n["id"]) == "partial" for n in needs):
            partial_records += 1

    def recall(group: list[dict[str, Any]]) -> float | None:
        if not group:
            return None
        got = [
            n for n in group if any(level(r["id"], n["id"]) == "match" for r in records)
        ]
        return len(got) / len(group)

    def condition_met(need_id: str) -> bool:
        return any(
            conditions.get((coder, itp_of[r["id"]], need_id)) == "match"
            for r in records
        )

    with_condition = [
        n for n in needs if n["kind"] == "insufficient" and n["condition_value"]
    ]
    matched_ids = {
        n["id"]
        for n in main
        if any(level(r["id"], n["id"]) == "match" for r in records)
    }
    partial_ids = {
        n["id"]
        for n in main
        if any(level(r["id"], n["id"]) == "partial" for r in records)
    }
    per_need = {}
    for n in needs:
        levels_n = {level(r["id"], n["id"]) for r in records}
        per_need[n["id"]] = (
            "match"
            if "match" in levels_n
            else ("partial" if "partial" in levels_n else "none")
        )
    unwritten = [n for n in main if n["kind"] == "unwritten"]
    insufficient = [n for n in main if n["kind"] == "insufficient"]
    return {
        "per_need": per_need,
        "per_need_condition": {n["id"]: condition_met(n["id"]) for n in with_condition},
        "conveyed": len(matched_ids),
        "losses": _losses(method, main, matched_ids, partial_ids),
        "precision": hits / units if units else None,
        "recall": recall(main),
        "recall_insufficient": recall(insufficient),
        "recall_insufficient_condition": (
            sum(1 for n in with_condition if condition_met(n["id"]))
            / len(with_condition)
            if with_condition
            else None
        ),
        "recall_unwritten": recall(unwritten),
        "recall_in_items": recall([n for n in unwritten if n["in_items"]]),
        "recall_not_in_items": recall([n for n in unwritten if not n["in_items"]]),
        "answered_recorded": recall(answered),
        "partial_records": partial_records,
    }


def _hidden_seconds(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> float | None:
    """課題の画面を出してから確定するまでに，画面を離れていた時間（秒）."""
    shown = _event_time(conn, session_id, "task_shown", phase)
    confirmed = _event_time(conn, session_id, "task_confirmed", phase)
    if not shown or not confirmed:
        return None
    total = 0.0
    hidden_at: str | None = None
    for r in conn.execute(
        "SELECT name, created_at FROM trial_event WHERE session_id = ? AND phase = ? "
        "AND name IN ('page_hidden', 'page_visible') AND created_at >= ? AND created_at <= ? "
        "ORDER BY rowid",
        (session_id, phase, shown, confirmed),
    ):
        if r["name"] == "page_hidden" and hidden_at is None:
            hidden_at = r["created_at"]
        elif r["name"] == "page_visible" and hidden_at is not None:
            total += _seconds(hidden_at, r["created_at"]) or 0.0
            hidden_at = None
    if hidden_at is not None:
        total += _seconds(hidden_at, confirmed) or 0.0
    return round(total, 1)


SENTENCE_KINDS = ("buyer", "reaction", "comment")

UNWRITTEN_KINDS = ("item", "no_match", "free_text", "topic")


def _operation_seconds(
    conn: sqlite3.Connection, session_id: str, phase: int
) -> dict[str, float]:
    """記録の操作時間（秒）．文への記録，書かれていない事柄の記録，依頼の確認に分けて合計する.

    操作の終わりは，記録の追加と，依頼の候補の確認（候補を選んだ，自分で書いた）である．
    1件の操作時間は，直前の「操作の始まり」（文のメニューを開いた，書き始めた，
    トピックを開いた）か直前の操作の終わりのうち遅いほうから，その操作の終わりまでの
    時間とする．1件あたり OPERATION_CAP_SEC を上限とする概算であり，離席を正確に除く量
    ではない．開始イベントがなければ直前の操作の終わり（最初はページ表示）を使うため，
    読解時間も含みうる．主要な時間の指標は課題時間であり，この値は内訳の参考に使う．
    """
    shown = _event_time(conn, session_id, "task_shown", phase)
    out = {"sentence": 0.0, "unwritten": 0.0, "confirm": 0.0}
    if not shown:
        return out
    marks = ", ".join("?" for _ in OPERATION_EVENTS)
    starts = [
        r["created_at"]
        for r in conn.execute(
            f"SELECT created_at FROM trial_event WHERE session_id = ? AND phase = ? "
            f"AND name IN ({marks}) ORDER BY created_at",
            (session_id, phase, *OPERATION_EVENTS),
        )
    ]
    ends = [
        (r["created_at"], "sentence" if r["kind"] in SENTENCE_KINDS else "unwritten")
        for r in conn.execute(
            "SELECT kind, created_at FROM trial_record WHERE session_id = ? AND phase = ? AND action = 'add'",
            (session_id, phase),
        )
    ] + [
        (r["created_at"], "confirm")
        for r in conn.execute(
            "SELECT created_at FROM request WHERE session_id = ? AND phase = ? AND origin IN ('confirmed','own_text')",
            (session_id, phase),
        )
    ]
    last_end = shown
    for at, bucket in sorted(ends):
        opened = [t for t in starts if t <= at]
        begin = max([last_end, *opened[-1:]])
        out[bucket] += min(_seconds(begin, at) or 0.0, OPERATION_CAP_SEC)
        last_end = at
    return {k: round(v, 1) for k, v in out.items()}


def _norm(text: str) -> str:
    return "".join(text.split())


def _control_affirmed(
    method: str,
    needs: list[dict[str, Any]],
    records: list[dict[str, Any]],
    view: dict[str, Any],
) -> float | None:
    """対照（答えが書かれている要求）のうち，関連する記述に肯定の反応が付いた割合.

    反応の対象が文でも言及でも，反応した対象の本文に関連する記述が含まれていれば数える．
    肯定の反応の操作がない方式と，関連する記述を指定していない課題では求めない．
    """
    positive = POSITIVE_REACTIONS.get(method)
    targets = [n for n in needs if n["kind"] == "answered" and n["related_text"]]
    if not positive or not targets:
        return None
    marked = []
    for r in records:
        if r["kind"] not in ("buyer", "reaction") or r["reaction"] not in positive:
            continue
        if r.get("mention_id"):
            marked.append(
                view["mentions"].get(r["mention_id"], {}).get("target_text", "")
            )
        else:
            marked.append(view["sentence_text"].get(r["span_id"], ""))
    hit = sum(
        1 for n in targets if any(_norm(n["related_text"]) in _norm(t) for t in marked)
    )
    return round(hit / len(targets), 4)


def session_metrics(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    """参加者1人分の値.

    受け手と採点者の組ごとに求め，すべての記録について解釈と採点がそろった組の
    平均をとる．前半を記録0件で確定した参加者は，採点を待たずに再現率0とする．
    """
    session = get_session(conn, session_id)
    slot1 = slot_for_phase(conn, session, 1)
    needs = [
        dict(n)
        for n in conn.execute(
            "SELECT * FROM scenario_need WHERE scenario_id = ? ORDER BY ord",
            (slot1["scenario_id"],),
        )
    ]
    main = [n for n in needs if not n["answered"]]
    confirmed = bool(_event_time(conn, session_id, "task_confirmed", 1))
    all_records = confirmed_records(conn, session_id, 1)
    records = [r for r in all_records if counts_for_scoring(r)]
    latest = _latest_interpretations(conn, [r["id"] for r in records])
    receivers = sorted({k[0] for k in latest})
    levels, extras, conditions = _latest_codes(conn, [i["id"] for i in latest.values()])
    coders = sorted({k[0] for k in extras})

    def zero_recall(group: list[dict[str, Any]]) -> float | None:
        return 0.0 if group else None

    pairs: dict[str, dict[str, Any]] = {}
    if confirmed and not records:
        unwritten = [n for n in main if n["kind"] == "unwritten"]
        insufficient = [n for n in main if n["kind"] == "insufficient"]
        with_condition = [n for n in insufficient if n["condition_value"]]
        pairs["（記録なし）"] = {
            "precision": None,
            "recall": zero_recall(main),
            "recall_insufficient": zero_recall(insufficient),
            "recall_insufficient_condition": zero_recall(with_condition),
            "recall_unwritten": zero_recall(unwritten),
            "recall_in_items": zero_recall([n for n in unwritten if n["in_items"]]),
            "recall_not_in_items": zero_recall(
                [n for n in unwritten if not n["in_items"]]
            ),
            "answered_recorded": zero_recall([n for n in needs if n["answered"]]),
            "partial_records": 0,
            "conveyed": 0,
            "losses": _losses(session["method"], main, set(), set()),
            "per_need": {n["id"]: "none" for n in needs},
            "per_need_condition": {n["id"]: False for n in with_condition},
        }
    for receiver in receivers:
        if not all((receiver, r["id"]) in latest for r in records):
            continue
        itp_of = {r["id"]: latest[(receiver, r["id"])]["id"] for r in records}
        for coder in coders:
            if coder == receiver:
                continue
            complete = all(
                (coder, itp_of[r["id"]], n["id"]) in levels
                and (coder, itp_of[r["id"]]) in extras
                for r in records
                for n in needs
            )
            if complete:
                pairs[f"{receiver}|{coder}"] = _scores(
                    session["method"],
                    records,
                    needs,
                    itp_of,
                    coder,
                    levels,
                    extras,
                    conditions,
                )
    complete_receivers = sorted({k.split("|")[0] for k in pairs if "|" in k})
    complete_coders = sorted({k.split("|")[1] for k in pairs if "|" in k})

    def avg(key: str) -> float | None:
        values = [v[key] for v in pairs.values() if v.get(key) is not None]
        return round(statistics.mean(values), 4) if values else None

    time_1 = _seconds(
        _event_time(conn, session_id, "task_shown", 1),
        _event_time(conn, session_id, "task_confirmed", 1),
    )
    hidden_1 = _hidden_seconds(conn, session_id, 1)
    operation_1 = _operation_seconds(conn, session_id, 1)
    conveyed = avg("conveyed")

    rating_rows = list(
        conn.execute("SELECT * FROM trial_rating WHERE session_id = ?", (session_id,))
    )
    ratings = {r["question"]: r["value"] for r in rating_rows}
    rating_reasons = {r["question"]: r["reason"] for r in rating_rows if r["reason"]}
    profile = {r["question"]: r["value"] for r in answers(conn, session_id, "profile")}
    feature_clicks = {
        phase: conn.execute(
            "SELECT COUNT(*) AS n FROM trial_event WHERE session_id = ? AND phase = ? "
            "AND name = 'feature_filter' AND payload != '{\"feature\":\"\"}'",
            (session_id, phase),
        ).fetchone()["n"]
        for phase in (1, 2)
    }
    view1 = page(conn, session, 1)
    return {
        "session_id": session_id,
        "method": session["method"],
        "first_slot": session["first_slot"],
        "stratum": conn.execute(
            "SELECT stratum FROM trial_invite WHERE id = ?", (session["invite_id"],)
        ).fetchone()["stratum"],
        "finished": bool(session["ended_at"]),
        "confirmed_1": confirmed,
        "end_1": task_end(conn, session_id, 1),
        "end_2": task_end(conn, session_id, 2),
        "records_1": len(records),
        "no_match_1": sum(1 for r in all_records if r["kind"] == "no_match"),
        "used_1": sum(
            1 for r in all_records if r["kind"] == "buyer" and r["reaction"] == "used"
        ),
        "records_2": len(confirmed_records(conn, session_id, 2)),
        "recall_items": len(recall_items(conn, session_id)),
        "time_1_sec": time_1,
        "hidden_1_sec": hidden_1,
        "time_1_active_sec": (
            round(time_1 - hidden_1, 1)
            if time_1 is not None and hidden_1 is not None
            else None
        ),
        "op_sentence_1_sec": operation_1["sentence"] if confirmed else None,
        "op_unwritten_1_sec": operation_1["unwritten"] if confirmed else None,
        "op_confirm_1_sec": operation_1["confirm"] if confirmed else None,
        "time_2_sec": _seconds(
            _event_time(conn, session_id, "task_shown", 2),
            _event_time(conn, session_id, "task_confirmed", 2),
        ),
        "rating": ratings,
        "rating_reasons": rating_reasons,
        "profile": profile,
        "feature_clicks_1": feature_clicks[1],
        "feature_clicks_2": feature_clicks[2],
        "receivers": complete_receivers,
        "coders": complete_coders,
        "meets_required": bool(pairs)
        and (not records or len(complete_coders) >= REQUIRED_CODERS),
        "precision": avg("precision"),
        "recall": avg("recall"),
        "recall_insufficient": avg("recall_insufficient"),
        "recall_insufficient_condition": avg("recall_insufficient_condition"),
        "recall_unwritten": avg("recall_unwritten"),
        "recall_in_items": avg("recall_in_items"),
        "recall_not_in_items": avg("recall_not_in_items"),
        "answered_recorded": avg("answered_recorded"),
        "control_affirmed": (
            _control_affirmed(session["method"], needs, all_records, view1)
            if confirmed
            else None
        ),
        "partial_records": avg("partial_records"),
        "conveyed": conveyed,
        "sec_per_conveyed": (
            round(time_1 / conveyed, 1) if time_1 is not None and conveyed else None
        ),
        "losses": {
            k: round(statistics.mean(v["losses"][k] for v in pairs.values()), 4)
            if pairs
            else None
            for k in LOSS_KINDS
        },
        "pairs": pairs,
        "needs": needs,
        "product": slot1["material_id"],
    }


def need_rows(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> list[dict[str, Any]]:
    """指定要求1件ごとの行．要求の単位のモデル（方法と一覧にあるかの交互作用，参加者の
    ランダム切片）で分析するために書き出す．値は受け手と採点者の組の平均である.
    """
    methods = methods or enabled_methods(conn, experiment_id)
    out = []
    for s in conn.execute(
        "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
        (experiment_id,),
    ):
        m = session_metrics(conn, s["id"])
        if m["method"] not in methods or not m["confirmed_1"] or not m["pairs"]:
            continue
        for n in m["needs"]:
            levels_n = [pair["per_need"][n["id"]] for pair in m["pairs"].values()]
            has_condition = n["kind"] == "insufficient" and bool(n["condition_value"])
            cond_n = (
                [pair["per_need_condition"][n["id"]] for pair in m["pairs"].values()]
                if has_condition
                else []
            )
            out.append(
                {
                    "session_id": m["session_id"],
                    "method": m["method"],
                    "product": m["product"],
                    "first_slot": m["first_slot"],
                    "stratum": m["stratum"],
                    "need_key": n["key"],
                    "kind": n["kind"],
                    "lack_type": n["lack_type"],
                    "answered": n["answered"],
                    "in_items": n["in_items"],
                    "conveyed": round(
                        sum(v == "match" for v in levels_n) / len(levels_n), 4
                    ),
                    "partial": round(
                        sum(v == "partial" for v in levels_n) / len(levels_n), 4
                    ),
                    "conveyed_condition": (
                        round(sum(cond_n) / len(cond_n), 4) if has_condition else None
                    ),
                    "pairs": len(levels_n),
                    "meets_required": m["meets_required"],
                }
            )
    return out


def need_pair_rows(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> list[dict[str, Any]]:
    """指定要求1件 × 受け手と採点者の組1つごとの行.

    受け手ごとの解釈を別の観測として残す分析（受け手を固定効果とするモデル）に使う．
    need_rows は組の平均であり，こちらは平均する前の値である．
    """
    methods = methods or enabled_methods(conn, experiment_id)
    out = []
    for s in conn.execute(
        "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
        (experiment_id,),
    ):
        m = session_metrics(conn, s["id"])
        if m["method"] not in methods or not m["confirmed_1"] or not m["pairs"]:
            continue
        for pair_key, pair in m["pairs"].items():
            receiver, _, coder = pair_key.partition("|")
            for n in m["needs"]:
                out.append(
                    {
                        "session_id": m["session_id"],
                        "method": m["method"],
                        "product": m["product"],
                        "stratum": m["stratum"],
                        "receiver": receiver if coder else "",
                        "coder": coder,
                        "need_key": n["key"],
                        "kind": n["kind"],
                        "in_items": n["in_items"],
                        "level": pair["per_need"][n["id"]],
                        "condition": (
                            int(pair["per_need_condition"][n["id"]])
                            if n["id"] in pair["per_need_condition"]
                            else None
                        ),
                        "meets_required": m["meets_required"],
                    }
                )
    return out


def coder_agreement(
    conn: sqlite3.Connection, experiment_id: str, coder_a: str, coder_b: str
) -> dict[str, Any]:
    """二人の採点者の一致度（Cohen の κ）．両者が判断した（解釈，知りたいこと）の組で求める."""
    from review_study.analysis.stats import cohen_kappa

    rows = list(
        conn.execute(
            "SELECT c.* FROM coding c JOIN trial_record r ON r.id = c.record_id "
            "JOIN trial_session s ON s.id = r.session_id WHERE s.experiment_id = ? ORDER BY c.rowid",
            (experiment_id,),
        )
    )
    latest: dict[tuple[str, str, str], str] = {}
    latest_condition: dict[tuple[str, str, str], str] = {}
    for r in rows:
        latest[(r["coder"], r["interpretation_id"], r["need_id"])] = r["level"]
        latest_condition[(r["coder"], r["interpretation_id"], r["need_id"])] = r[
            "condition"
        ]
    pairs = sorted(
        {(k[1], k[2]) for k in latest if k[0] == coder_a}
        & {(k[1], k[2]) for k in latest if k[0] == coder_b}
    )
    a = [latest[(coder_a, *p)] for p in pairs]
    b = [latest[(coder_b, *p)] for p in pairs]
    kappa = cohen_kappa(a, b, labels=LEVELS)
    cond_pairs = [p for p in pairs if latest_condition[(coder_a, *p)] != "na"]
    ca = [latest_condition[(coder_a, *p)] for p in cond_pairs]
    cb = [latest_condition[(coder_b, *p)] for p in cond_pairs]
    kappa_condition = (
        cohen_kappa(ca, cb, labels=("match", "none")) if cond_pairs else None
    )
    extra: dict[tuple[str, str], int] = {}
    for r in conn.execute(
        "SELECT x.* FROM coding_extra x JOIN interpretation i ON i.id = x.interpretation_id "
        "JOIN trial_record r ON r.id = i.record_id JOIN trial_session s ON s.id = r.session_id "
        "WHERE s.experiment_id = ? ORDER BY x.rowid",
        (experiment_id,),
    ):
        extra[(r["coder"], r["interpretation_id"])] = r["extra"]
    shared = sorted(
        {k[1] for k in extra if k[0] == coder_a}
        & {k[1] for k in extra if k[0] == coder_b}
    )
    return {
        "extra_items": len(shared),
        "extra_agreement": (
            round(
                sum(1 for i in shared if extra[(coder_a, i)] == extra[(coder_b, i)])
                / len(shared),
                4,
            )
            if shared
            else None
        ),
        "coders": [coder_a, coder_b],
        "pairs": len(pairs),
        "observed_agreement": (
            round(sum(1 for x, y in zip(a, b, strict=True) if x == y) / len(pairs), 4)
            if pairs
            else None
        ),
        "kappa": round(kappa, 4) if kappa is not None else None,
        "condition_pairs": len(cond_pairs),
        "condition_agreement": (
            round(
                sum(1 for x, y in zip(ca, cb, strict=True) if x == y) / len(cond_pairs),
                4,
            )
            if cond_pairs
            else None
        ),
        "kappa_condition": round(kappa_condition, 4)
        if kappa_condition is not None
        else None,
    }


def _describe(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0, "mean": None, "sd": None}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 4),
        "sd": round(statistics.stdev(values), 4) if len(values) > 1 else None,
    }


METRICS = (
    "time_1_sec",
    "time_1_active_sec",
    "op_sentence_1_sec",
    "op_unwritten_1_sec",
    "op_confirm_1_sec",
    "time_2_sec",
    "precision",
    "recall",
    "recall_insufficient",
    "recall_insufficient_condition",
    "recall_unwritten",
    "recall_in_items",
    "recall_not_in_items",
    "answered_recorded",
    "control_affirmed",
    "records_1",
    "sec_per_conveyed",
)

UNSCORED_METRICS = (
    "time_1_sec",
    "time_1_active_sec",
    "op_sentence_1_sec",
    "op_unwritten_1_sec",
    "op_confirm_1_sec",
    "time_2_sec",
    "records_1",
    "control_affirmed",
)


def comparison_summary(
    conn: sqlite3.Connection, experiment_id: str, *, methods: list[str] | None = None
) -> dict[str, Any]:
    """方式ごとの記述統計．既定では，使う設定の方式だけを対象にする.

    時間と件数は前半を確定した全員で，適合率・再現率などの採点による値は，
    要る数の採点者がそろった参加者（meets_required）だけで求める．
    検定はここでは行わない．参加者ごとの値（participants）を書き出して行う．
    """
    plan(conn, experiment_id)
    methods = methods or enabled_methods(conn, experiment_id)
    participants = [
        session_metrics(conn, s["id"])
        for s in conn.execute(
            "SELECT id FROM trial_session WHERE experiment_id = ? ORDER BY started_at",
            (experiment_id,),
        )
    ]
    # 前半を確定していない参加者には，比べる値がない．
    participants = [
        p for p in participants if p["method"] in methods and p["confirmed_1"]
    ]
    by_method: dict[str, dict[str, Any]] = {}
    for method in methods:
        rows = [p for p in participants if p["method"] == method]
        by_method[method] = {
            "label": METHOD_LABELS_JA[method],
            "sessions": len(rows),
            "finished": sum(1 for p in rows if p["finished"]),
            "scored": sum(1 for p in rows if p["meets_required"]),
            **{
                m: _describe(
                    [
                        p[m]
                        for p in rows
                        if p[m] is not None
                        and (m in UNSCORED_METRICS or p["meets_required"])
                    ]
                )
                for m in METRICS
            },
            "rating": {
                q: _describe([p["rating"][q] for p in rows if q in p["rating"]])
                for q in RATING_QUESTIONS
            },
        }
    for method in methods:
        rows = [
            p for p in participants if p["method"] == method and p["meets_required"]
        ]
        by_method[method]["losses"] = {
            k: _describe([p["losses"][k] for p in rows if p["losses"][k] is not None])
            for k in LOSS_KINDS
        }

    def contrast_of(a: str, b: str) -> dict[str, float | None]:
        out = {}
        for m in METRICS:
            ma = by_method.get(a, {}).get(m, {}).get("mean")
            mb = by_method.get(b, {}).get(m, {}).get("mean")
            out[m] = round(ma - mb, 4) if ma is not None and mb is not None else None
        return out

    a, b = PRIMARY_CONTRAST
    contrast = contrast_of(a, b)
    h1a, h1b = H1_CONTRAST
    coders = sorted(
        {
            r["coder"]
            for r in conn.execute(
                "SELECT DISTINCT c.coder AS coder FROM coding c JOIN trial_record r ON r.id = c.record_id "
                "JOIN trial_session s ON s.id = r.session_id WHERE s.experiment_id = ?",
                (experiment_id,),
            )
        }
    )
    agreement = (
        coder_agreement(conn, experiment_id, coders[0], coders[1])
        if len(coders) >= 2
        else None
    )
    r_in = by_method.get(a, {}).get("recall_in_items", {}).get("mean")
    r_free = by_method.get("free_text", {}).get("recall", {}).get("mean")
    return {
        "experiment_id": experiment_id,
        "methods": methods,
        # 一覧にない要求は必ず失うと仮定すると，選択式の全体の再現率は c × r_in になる．
        # これが自由記述の再現率に並ぶ網羅率が c* = r_free / r_in である．
        "required_coverage": (
            round(min(r_free / r_in, 1.0), 4) if r_in and r_free is not None else None
        ),
        "excluded_methods": [
            a["method"] for a in arms(conn, experiment_id) if a["method"] not in methods
        ],
        "by_method": by_method,
        "primary_contrast": {
            "minuend": a,
            "subtrahend": b,
            "difference_of_means": contrast,
        },
        "h1_contrast": (
            {
                "minuend": h1a,
                "subtrahend": h1b,
                "difference_of_means": contrast_of(h1a, h1b),
            }
            if h1b in by_method
            else None
        ),
        "coders": coders,
        "agreement": agreement,
        "participants": participants,
        "note": (
            "適合率と再現率は，受け手の解釈を採点した値で，「一致」だけを数える．"
            "受け手と採点者の組のうち，すべてそろった組の平均をとる．"
            "適合率は要求の単位，再現率は商品ページで答えの出ない指定要求が分母．"
            "recall_insufficient は書かれているが足りない要求の種類の水準，"
            "recall_insufficient_condition は条件の値まで一致した割合（条件の水準）．"
            "recall_in_items は書かれていない要求のうち質問項目にあるもの（仮説2）．"
            "記録0件で確定した参加者の再現率は0．meets_required が偽の参加者は本分析に使わない．"
            "汎用の反応では詳細希望と難解／不自然，立場別の反応では「もっと詳しく知りたい」だけを"
            "記録として数える．「判断材料になった」は対照への肯定の反応（control_affirmed）として数える．"
            "time_1_active_sec は画面を離れた時間を除いた課題時間（感度分析用）．"
            "検定は participants と need_pairs を書き出して行う．"
        ),
    }
