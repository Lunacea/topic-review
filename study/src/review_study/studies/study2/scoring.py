"""研究2（提案の方式と自由記述の参加者内比較，design = within）の採点と主要な集計.

採点は書き出した表で行い，取り込んで保存する（score）．採点者には方式・条件・候補の履歴・
確認の有無を見せない．質問は，同じセッション・相の同じ文を一つの採点対象（question_id）にし，
最初の候補と最終質問が同じ文なら一度だけ採点する．

- 質問の採点：質問文が事前の質問内容（scenario_need）に一致するか（match，partial，none）
- 回答の採点：回答が質問内容の必須情報を含むか（match＝すべて含む，partial＝一部，none）

以前の計画（frame_link を持たない計画）では，採点者2名の判定がそろえばその値を，食い違えば協議後の
判定（coder = consensus）を使う．どちらもなければ未確定とし，成功にも失敗にも数えない（件数を示す）．

新しい計画（frame_link = attribute）の回答の採点は，筆者1人が行う（D90，D92(2)）．先に知りたい情報ごとの
必須情報と採点の例を登録して固定し（import_rubric，freeze_rubric．固定した日時とハッシュ値を記録する），
固定する前は採点表を出さず，採点を取り込まない．採点表は方式名と履歴を伏せて両方式の回答を無作為に並べ，
1回目を伏せて順序を改めた2回目の採点表で採点し直し，一致率とκ係数を求め，食い違いを決め直す（passes）．
補助指標として，対応づけた質問が必要な情報と条件を表しているかを，対応づけとは別の判定表で1回判定する
（adequacy_sheet，adequacy_rows）．

質問を回答枠に結びつける方法は計画の設定（frame_link）で決まる．新しい計画（attribute）では，
筆者1人が，確定した質問が尋ねている商品属性によって，その相のどの知りたい情報に対応するか
（どれにも対応しないか）を判定する（D84(4)，D90，D92(1)(2)）．必要な情報や条件を十分に表していない
質問も対象にする．判定表は両方式の質問を無作為な順に並べ，方式名と作成の履歴を伏せる
（mapping_sheet）．1回目を伏せ，順序を改めた2回目の判定表で判定し直し，一致率と Cohen のκ係数を
求め（mapping_agreement），2回の判定が異なった質問を決め直す（pass = final）．使用経験者への割り当ては，
これを終えてから行う（require_mapping）．一つの知りたい情報には，対応づけた質問のうち最初に確定した
質問を一つだけ回し，残りは記録に残して回さない．どれにも対応しない質問は回さない．以前の計画
（score）は，採点で一致とされた最初の最終質問を結びつける．

集計は二つである．

- H3：招待を作る時点で登録した枠（answer_frame．各相の知りたい情報のすべて）ごとに，一致する
  最終質問が作られ，回答が必須情報をすべて含んだか．質問なし・生成失敗・回答不能・一部だけの
  回答は不成功，割り付け漏れ・回収漏れは欠測として分ける
- H4：相ごとの課題時間（商品ページの表示から確定まで．生成待ちを含む）と内訳

以前の第二の群（g2）の記録は読み込めるが，採点表にも集計にも含めない（D76）．指定情報の寄与
（以前のH2）は，参加者なしに生成し直す補助分析で扱う．

ここでは分母と分類を固定する．検定と区間，三つの条件による判断は study2（S10.8）で行い，表（analysis-*）に書き出す．
制限時間で終えた課題は未完了であり，作成時間の集計（summary，paired）に含めない．
"""

from __future__ import annotations

import math
import random
import sqlite3
import statistics
from collections import Counter
from typing import Any

from review_study.analysis import passes
from review_study.core import db
from review_study.core import timing as core_timing
from review_study.core.errors import TrialError
from review_study.core.ids import checksum, content_id, random_id
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.privacy import presentation, withdrawal
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial

UNITS = ("question", "answer")
LEVELS = ("match", "partial", "none")
LEVEL_LABELS_JA = {
    "match": "一致（必須情報をすべて含む）",
    "partial": "一部",
    "none": "当たらない",
}
CONSENSUS = "consensus"
REQUIRED_CODERS = 2


MAPPING_PASSES = passes.PASSES
"""対応づけの判定の回．1 と 2 は同じ判定表の1回目と2回目（2回目は1回目を伏せ，順序を改める），final は決め直し."""
NO_NEED = "none"
"""判定表で，どの知りたい情報にも対応しないことを表す値．保存するときは need_id を空にする."""


class MappingNotReady(TrialError):
    """対応づけの判定（2回）と決め直しが終わっていないので，使用経験者に質問を割り当てられない."""


UNCONFIRMED = ("pending", "unconfirmed")
"""本人が確認しないまま相を確定した依頼．pending は質問なし（D65），unconfirmed は以前の試作で先頭の候補を使った行."""


def question_id(session_id: str, phase: int, text: str) -> str:
    """採点する質問文の識別子．方式や記録の種類を含めない."""
    return content_id("q", session_id, phase, text.strip())


def within_sessions(conn: sqlite3.Connection, experiment_id: str) -> list[sqlite3.Row]:
    """参加者内比較のセッション．以前の第二の群（g2）のセッションと，撤回した購入検討者のセッションは含めない."""
    return list(
        conn.execute(
            "SELECT s.*, i.seq AS seq, i.stratum AS stratum FROM trial_session s "
            "JOIN trial_invite i ON i.id = s.invite_id "
            f"WHERE s.experiment_id = ? AND s.grp = ? AND {withdrawal.buyer_clause('s.id')} ORDER BY s.started_at",
            (experiment_id, study2_design.WITHIN_GROUP),
        )
    )


def _confirmed(conn: sqlite3.Connection, session_id: str, phase: int) -> bool:
    """相を終えたか（終了のボタン，制限時間，記録がなくても制限時間を過ぎた相．trial.effective_end）."""
    return bool(trial.effective_end(conn, session_id, phase))


def _phase_base(
    conn: sqlite3.Connection, session: sqlite3.Row, phase: int
) -> dict[str, Any]:
    slot = study2_invitations.slot_for_phase(conn, session, phase)
    product = conn.execute(
        "SELECT name FROM material WHERE id = ?", (slot["material_id"],)
    ).fetchone()
    return {
        "session_id": session["id"],
        "seq": session["seq"],
        "group": session["grp"],
        "order": "→".join(study2_invitations.session_conditions(session)),
        "first_slot": session["first_slot"],
        "condition": study2_invitations.condition_of(session, phase),
        "phase": phase,
        "slot_ord": slot["ord"],
        "product": product["name"] if product else "",
        "scenario_id": slot["scenario_id"],
    }


def question_units(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """確定した相の記録ごとの，最初の候補と最終質問.

    最初の候補は，その記録で最初に作った依頼の先頭の候補である（生成失敗なら空）．最終質問は
    確定時の依頼の文である（確認しなければ先頭の候補，空なら質問なし）．
    """
    out = []
    for s in within_sessions(conn, experiment_id):
        for phase in (1, 2):
            if not _confirmed(conn, s["id"], phase):
                continue
            base = _phase_base(conn, s, phase)
            # 相を終えた時刻より後の記録と依頼は使わない（trial.confirmed_records，confirmed_requests）
            records = {
                r["id"]: r for r in trial.confirmed_records(conn, s["id"], phase)
            }
            first_rows: dict[str, sqlite3.Row] = {}
            for r in conn.execute(
                "SELECT * FROM request WHERE session_id = ? AND phase = ? ORDER BY rowid",
                (s["id"], phase),
            ):
                first_rows.setdefault(r["record_id"], r)
            for record_id, req in trial.confirmed_requests(
                conn, s["id"], phase
            ).items():
                if record_id not in records:
                    continue
                candidates = db.jload(first_rows[record_id]["candidates"], [])
                first_text = (candidates[0]["text"] if candidates else "").strip()
                final_text = (req["text"] or "").strip()
                out.append(
                    {
                        **base,
                        "record_id": record_id,
                        "record_kind": records[record_id]["kind"],
                        "origin": req["origin"],
                        "inference": req["inference"],
                        "failed": req["inference"].startswith("failed"),
                        "created_at": first_rows[record_id]["created_at"],
                        # 最終質問を確定した時刻（確認した依頼，または書いた文の行の時刻）
                        "confirmed_at": req["created_at"],
                        "first_text": first_text,
                        "final_text": final_text,
                        "first_qid": question_id(s["id"], phase, first_text)
                        if first_text
                        else "",
                        "final_qid": question_id(s["id"], phase, final_text)
                        if final_text
                        else "",
                        "final_request_id": req["id"],
                    }
                )
    return out


def _needs(
    conn: sqlite3.Connection,
    scenario_id: str,
    kinds: tuple[str, ...] = study2_design.FRAME_KINDS,
) -> list[dict[str, Any]]:
    return [
        n
        for n in study2_scenarios.load_scenario(conn, scenario_id)["needs"]
        if n["kind"] in kinds
    ]


# --- 採点表 ----------------------------------------------------------------


def question_sheet(
    conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None
) -> list[dict[str, Any]]:
    """質問の採点表．質問文ごとに，その商品の質問内容（不足・記述なし）を並べる.

    方式・条件・候補の履歴・確認の有無は出さない．質問の順は無作為にする．
    """
    texts: dict[str, dict[str, Any]] = {}
    for u in question_units(conn, experiment_id):
        for qid, text in (
            (u["first_qid"], u["first_text"]),
            (u["final_qid"], u["final_text"]),
        ):
            if qid and qid not in texts:
                texts[qid] = {
                    "text": text,
                    "product": u["product"],
                    "scenario_id": u["scenario_id"],
                }
    order = sorted(texts)
    (random.Random(seed) if seed is not None else random.SystemRandom()).shuffle(order)
    rows = []
    for qid in order:
        q = texts[qid]
        for n in _needs(conn, q["scenario_id"]):
            rows.append(
                {
                    "question_id": qid,
                    "product": q["product"],
                    "question": q["text"],
                    "need_id": n["id"],
                    "need": n["text"],
                    "key_points": n["key_points"],
                    "condition_value": n["condition_value"],
                    "level": "",
                }
            )
    return rows


def answer_sheet(
    conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None
) -> list[dict[str, Any]]:
    """回答の採点表．枠に結びついた回答ごとに，対象の質問内容を並べる．方式は出さない."""
    rows = []
    for f in frame_rows(conn, experiment_id):
        if not f["answer_id"] or f["gate"] != "can":
            continue
        rows.append(
            {
                "answer_id": f["answer_id"],
                "product": f["product"],
                "question": f["question"],
                "answer_choice": f["answer_choice"],
                "answer_number": f["answer_number"],
                "answer_text": f["answer_text"],
                "need_id": f["need_id"],
                "need": f["need"],
                "key_points": f["key_points"],
                "condition_value": f["condition_value"],
                "level": "",
            }
        )
    unique = list({(r["answer_id"], r["need_id"]): r for r in rows}.values())
    (random.Random(seed) if seed is not None else random.SystemRandom()).shuffle(unique)
    return unique


def import_scores(
    conn: sqlite3.Connection,
    experiment_id: str,
    *,
    coder: str,
    unit: str,
    rows: list[dict[str, Any]],
) -> int:
    """採点表を取り込む．level が空の行は飛ばす．戻り値は保存した行数."""
    coder = coder.strip()
    if not coder:
        raise TrialError("採点者の名前を指定する")
    if unit not in UNITS:
        raise TrialError(f"採点の対象は {', '.join(UNITS)} のいずれか")
    if unit == "answer" and uses_mapping(conn, experiment_id):
        raise TrialError(
            "この計画の回答は筆者1人が2回採点する（study score answers --pass 1／2／final で取り込む）．"
            "2名の採点（--coder）は以前の計画だけで使う"
        )
    if unit == "question":
        valid = {
            u[k]
            for u in question_units(conn, experiment_id)
            for k in ("first_qid", "final_qid")
            if u[k]
        }
        key = "question_id"
    else:
        valid = {
            r["id"]
            for r in conn.execute(
                "SELECT a.id FROM answer a JOIN answer_session s ON s.id = a.session_id WHERE s.experiment_id = ?",
                (experiment_id,),
            )
        }
        key = "answer_id"
    needs = {
        r["id"]
        for r in conn.execute(
            "SELECT n.id FROM scenario_need n JOIN product_slot p ON p.scenario_id = n.scenario_id "
            "WHERE p.experiment_id = ?",
            (experiment_id,),
        )
    }
    out = []
    for i, row in enumerate(rows, start=2):
        level = str(row.get("level", "")).strip()
        if not level:
            continue
        if level not in LEVELS:
            raise TrialError(
                f"{i}行目：level は {', '.join(LEVELS)} のいずれか（{level}）"
            )
        unit_id, need_id = (
            str(row.get(key, "")).strip(),
            str(row.get("need_id", "")).strip(),
        )
        if unit_id not in valid:
            raise TrialError(f"{i}行目：この実験の採点対象ではない（{unit_id}）")
        if need_id not in needs:
            raise TrialError(f"{i}行目：この実験の質問内容ではない（{need_id}）")
        out.append(
            {
                "id": random_id("scr"),
                "experiment_id": experiment_id,
                "coder": coder,
                "unit": unit,
                "unit_id": unit_id,
                "need_id": need_id,
                "level": level,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "score", out)
    return len(out)


def consolidated(
    conn: sqlite3.Connection, experiment_id: str, unit: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """採点対象と質問内容の組ごとの判定.

    status は consensus（協議後），agreed（2名以上が一致），disagree（食い違い．協議待ち），
    single（1名だけ）のいずれか．level は consensus と agreed のときだけ値を持つ．
    """
    latest: dict[tuple[str, str], dict[str, str]] = {}
    for r in conn.execute(
        "SELECT * FROM score WHERE experiment_id = ? AND unit = ? ORDER BY rowid",
        (experiment_id, unit),
    ):
        latest.setdefault((r["unit_id"], r["need_id"]), {})[r["coder"]] = r["level"]
    out = {}
    for pair, coders in latest.items():
        independent = {c: v for c, v in coders.items() if c != CONSENSUS}
        if CONSENSUS in coders:
            status, level = "consensus", coders[CONSENSUS]
        elif (
            len(independent) >= REQUIRED_CODERS and len(set(independent.values())) == 1
        ):
            status, level = "agreed", next(iter(independent.values()))
        elif len(independent) >= REQUIRED_CODERS:
            status, level = "disagree", None
        else:
            status, level = "single", None
        out[pair] = {"status": status, "level": level, "coders": independent}
    return out


def agreement(
    conn: sqlite3.Connection, experiment_id: str, unit: str
) -> dict[str, Any]:
    """協議前の一致．2名以上が採点した組で，判定が完全に一致した割合と，一致かどうかの二値の一致率."""
    pairs = [
        c
        for c in consolidated(conn, experiment_id, unit).values()
        if len(c["coders"]) >= REQUIRED_CODERS
    ]
    if not pairs:
        return {"pairs": 0, "exact": None, "binary": None, "pending": 0}
    exact = sum(len(set(c["coders"].values())) == 1 for c in pairs)
    binary = sum(len({v == "match" for v in c["coders"].values()}) == 1 for c in pairs)
    pending = sum(c["status"] == "disagree" for c in pairs)
    return {
        "pairs": len(pairs),
        "exact": exact / len(pairs),
        "binary": binary / len(pairs),
        "pending": pending,
    }


# --- 質問と知りたい情報の対応づけ（新しい計画） ----------------------------------------


def uses_mapping(conn: sqlite3.Connection, experiment_id: str) -> bool:
    """質問を商品属性で知りたい情報に対応づける計画か（参加者内比較で frame_link = attribute）."""
    ui = study2_planning.plan(conn, experiment_id)["ui"]
    return ui["design"] == "within" and ui["frame_link"] == "attribute"


def mapping_units(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """対応づけの対象の質問．終えた相（終了のボタンでも制限時間でも）で本人が確定した最終質問である.

    同じ相の同じ文は一つの質問（question_id）にまとめ，最初に確定した依頼（request_id）と時刻を使う．
    確認しなかった候補（質問なし）は含めない．
    """
    by_id: dict[str, dict[str, Any]] = {}
    for u in question_units(conn, experiment_id):
        if not u["final_qid"] or u["origin"] in UNCONFIRMED:
            continue
        unit = {
            **{k: u[k] for k in (*_BASE, "scenario_id")},
            "end": trial.effective_end(conn, u["session_id"], u["phase"]),
            "question_id": u["final_qid"],
            "question": u["final_text"],
            "request_id": u["final_request_id"],
            "confirmed_at": u["confirmed_at"],
        }
        current = by_id.get(u["final_qid"])
        if current is None or (unit["confirmed_at"], unit["request_id"]) < (
            current["confirmed_at"],
            current["request_id"],
        ):
            by_id[u["final_qid"]] = unit
    return sorted(by_id.values(), key=lambda x: (x["confirmed_at"], x["request_id"]))


def _frame_needs(conn: sqlite3.Connection, scenario_id: str) -> list[dict[str, Any]]:
    return sorted(_needs(conn, scenario_id), key=lambda n: n["ord"])


def _choices_text(needs: list[dict[str, Any]]) -> str:
    parts = [
        f"{n['key']}：［{n['topic'] or '商品属性なし'}］{n['text']}" for n in needs
    ]
    return "／".join([*parts, f"{NO_NEED}：どの知りたい情報にも対応しない"])


def _mapping_rng(experiment_id: str, pass_: str) -> random.Random:
    """判定表の並びの乱数．回ごとに種を変え，同じ回は何度書き出しても同じ並びにする."""
    return passes.rng("frame-mapping", experiment_id, pass_)


def mapping_sheet(
    conn: sqlite3.Connection, experiment_id: str, pass_: str = "1"
) -> list[dict[str, Any]]:
    """対応づけの判定表（1回目か2回目）．質問ごとに，商品と，その相の知りたい情報（商品属性つき）を選択肢として並べる.

    方式名，購入検討者，相，作成の履歴（候補，起点，確定の時刻），ほかの回の判定は出さない．両方式の質問を
    回ごとに異なる種で無作為に並べる．判定者は need_key に知りたい情報の鍵か none を書く．

    使用経験者に示す前の個人の情報の確認（presentation）は，personal_info と presentation_text で行う．
    記録済みの値を書き出す（確認は判定の回と関係なく，質問ごとに最後の記録を使う）．
    """
    if pass_ not in ("1", "2"):
        raise TrialError("判定表の回は 1 か 2")
    if not uses_mapping(conn, experiment_id):
        raise TrialError(
            "この計画は，質問を商品属性で知りたい情報に対応づける計画ではない（以前の計画は採点表を使う）"
        )
    units = sorted(mapping_units(conn, experiment_id), key=lambda u: u["question_id"])
    _mapping_rng(experiment_id, pass_).shuffle(units)
    shown = presentation.latest(conn, experiment_id)
    return [
        {
            "pass": pass_,
            "question_id": u["question_id"],
            "product": u["product"],
            "question": u["question"],
            "choices": _choices_text(_frame_needs(conn, u["scenario_id"])),
            "need_key": "",
            **presentation.sheet_values(shown.get(u["question_id"])),
        }
        for u in units
    ]


def _latest_mapping(conn: sqlite3.Connection, experiment_id: str) -> passes.Latest:
    """回ごとの，質問 → 判定（need_id．空はどれにも対応しない）．同じ回・質問の最後の行を使う."""
    out = passes.empty()
    for r in conn.execute(
        "SELECT * FROM frame_mapping WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        out[r["pass"]][r["question_id"]] = r["need_id"]
    return out


def _mapping_status(latest: passes.Latest, qid: str) -> tuple[str, str | None]:
    """質問の判定の状態と確定した判定（未確定なら None）."""
    return passes.status(latest, qid)


def mapping_decisions(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[str, str | None]:
    """質問ごとの確定した対応づけ（need_id，空はどれにも対応しない，None は未確定）."""
    latest = _latest_mapping(conn, experiment_id)
    return {
        u["question_id"]: _mapping_status(latest, u["question_id"])[1]
        for u in mapping_units(conn, experiment_id)
    }


def mapping_disagreements(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """1回目と2回目の判定が異なった質問の決め直しの表．両方の判定を示し，need_key に決め直した値を書く."""
    if not uses_mapping(conn, experiment_id):
        raise TrialError(
            "この計画は，質問を商品属性で知りたい情報に対応づける計画ではない"
        )
    latest = _latest_mapping(conn, experiment_id)
    shown = presentation.latest(conn, experiment_id)
    rows = []
    for u in sorted(mapping_units(conn, experiment_id), key=lambda x: x["question_id"]):
        status, _ = _mapping_status(latest, u["question_id"])
        if status not in ("disagree", "resolved"):
            continue
        keys = {n["id"]: n["key"] for n in _frame_needs(conn, u["scenario_id"])}
        rows.append(
            {
                "pass": "final",
                "question_id": u["question_id"],
                "product": u["product"],
                "question": u["question"],
                "choices": _choices_text(_frame_needs(conn, u["scenario_id"])),
                "pass1": keys.get(latest["1"][u["question_id"]], NO_NEED),
                "pass2": keys.get(latest["2"][u["question_id"]], NO_NEED),
                "need_key": keys.get(latest["final"].get(u["question_id"], ""), NO_NEED)
                if status == "resolved"
                else "",
                **presentation.sheet_values(shown.get(u["question_id"])),
            }
        )
    _mapping_rng(experiment_id, "final").shuffle(rows)
    return rows


def import_mapping(
    conn: sqlite3.Connection, experiment_id: str, pass_: str, rows: list[dict[str, Any]]
) -> int:
    """記入した対応づけの判定表を取り込む．need_key が空の行は飛ばす．戻り値は保存した行数.

    need_key は，その質問の商品の知りたい情報の鍵（need_id も可）か none．2回目は1回目を判定した質問だけ，
    決め直し（final）は2回の判定が異なった質問だけを受け付ける．

    任意の欄 personal_info と presentation_text があれば，使用経験者に示す前の個人の情報の確認として
    question_presentation に追記する（presentation.parse．need_key が空の行でも取り込む）．
    """
    if pass_ not in MAPPING_PASSES:
        raise TrialError(f"判定の回は {', '.join(MAPPING_PASSES)} のいずれか")
    if not uses_mapping(conn, experiment_id):
        raise TrialError(
            "この計画は，質問を商品属性で知りたい情報に対応づける計画ではない"
        )
    units = {u["question_id"]: u for u in mapping_units(conn, experiment_id)}
    latest = _latest_mapping(conn, experiment_id)
    shown = presentation.latest(conn, experiment_id)
    out = []
    checked = []
    for i, row in enumerate(rows, start=2):
        value = str(row.get("need_key", "")).strip()
        privacy = str(row.get("personal_info", "") or "").strip()
        if not value and not privacy:
            continue
        marked = str(row.get("pass", "")).strip()
        if marked and marked != pass_:
            raise TrialError(
                f"{i}行目：{marked}回目の判定表の行を {pass_} として取り込もうとしている"
            )
        qid = str(row.get("question_id", "")).strip()
        unit = units.get(qid)
        if unit is None:
            raise TrialError(f"{i}行目：この実験の対応づけの対象ではない（{qid}）")
        record = presentation.parse(
            row,
            experiment_id=experiment_id,
            question_id=qid,
            original=unit["question"],
            current=shown.get(qid),
            line=i,
        )
        if record is not None:
            checked.append(record)
        if not value:
            continue
        needs = _frame_needs(conn, unit["scenario_id"])
        if value == NO_NEED:
            need_id = ""
        else:
            need_id = next(
                (n["id"] for n in needs if value in (n["key"], n["id"])), None
            )
            if need_id is None:
                keys = "，".join(n["key"] for n in needs)
                raise TrialError(f"{i}行目：need_key は {keys} か {NO_NEED}（{value}）")
        problem = passes.check(latest, qid, pass_)
        if problem:
            raise TrialError(f"{i}行目：{problem.replace('対象', '質問')}（{qid}）")
        out.append(
            {
                "id": random_id("fmp"),
                "experiment_id": experiment_id,
                "pass": pass_,
                "question_id": qid,
                "need_id": need_id,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "frame_mapping", out)
        db.insert_many(conn, "question_presentation", checked)
    return len(out)


def presentation_counts(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[str, dict[str, int]]:
    """方式ごとの，個人の情報の確認の件数（as_is，redact，withhold，unchecked＝記録なし）．置き換えた件数の報告に使う."""
    shown = presentation.latest(conn, experiment_id)
    out: dict[str, dict[str, int]] = {}
    for u in mapping_units(conn, experiment_id):
        counts = out.setdefault(
            u["condition"], {k: 0 for k in (*presentation.DECISIONS, "unchecked")}
        )
        current = shown.get(u["question_id"])
        counts[current["decision"] if current else "unchecked"] += 1
    return out


def mapping_agreement(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """対応づけの1回目と2回目の一致（評定者内の一致）と，決め直しの進み具合.

    一致率とκ係数は，両方の回で判定した質問で求める．カテゴリは知りたい情報ごととどれにも対応しない．
    ready は，すべての質問の対応づけが確定し，使用経験者に割り当てられる状態か.
    """
    units = mapping_units(conn, experiment_id)
    result = passes.agreement(
        _latest_mapping(conn, experiment_id),
        [u["question_id"] for u in units],
        label=lambda v: v or NO_NEED,
    )
    return {"questions": result["units"], **result}


def require_mapping(conn: sqlite3.Connection, experiment_id: str) -> None:
    """使用経験者に割り当てる前に，対応づけの2回の判定と決め直しを終えたかを確かめる（D92(2)）.

    以前の計画と参加者間の計画では何もしない．対象の質問がなければ割り当てるものもないので止めない．
    """
    if not uses_mapping(conn, experiment_id):
        return
    m = mapping_agreement(conn, experiment_id)
    if m["ready"]:
        checked = presentation.latest(conn, experiment_id)
        unchecked = [
            link
            for link in frame_links(conn, experiment_id)
            if link["status"] == "linked" and link["question_id"] not in checked
        ]
        if unchecked:
            raise MappingNotReady(
                f"提示前の個人の情報の確認が終わっていない質問が{len(unchecked)}件ある．"
                "判定表の personal_info に no／redact／withhold を記入して取り込む"
            )
        return
    raise MappingNotReady(
        "質問と知りたい情報の対応づけが終わっていないので，使用経験者に質問を割り当てられない"
        f"（質問 {m['questions']}件のうち，1回目の判定なし {m['pass1_missing']}件，2回目の判定なし "
        f"{m['pass2_missing']}件，決め直していない食い違い {m['unresolved']}件）．"
        "1回目と2回目の判定表を取り込み，食い違いを決め直してから割り当てる"
    )


def mapping_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """質問ごとの対応づけの記録（分析用．方式と履歴を含む）.

    status は MAPPING_STATUS_JA のキー．sent は，使用経験者に回す質問（知りたい情報ごとに最初に確定した
    質問）なら1，対応づけたが回さない質問とどれにも対応しない質問は0，未確定は空.
    """
    if not uses_mapping(conn, experiment_id):
        raise TrialError(
            "この計画は，質問を商品属性で知りたい情報に対応づける計画ではない"
        )
    latest = _latest_mapping(conn, experiment_id)
    sent = {
        link["question_id"]
        for link in frame_links(conn, experiment_id)
        if link["status"] == "linked"
    }
    shown = presentation.latest(conn, experiment_id)
    out = []
    for u in mapping_units(conn, experiment_id):
        qid = u["question_id"]
        needs = {n["id"]: n for n in _frame_needs(conn, u["scenario_id"])}
        status, decided = _mapping_status(latest, qid)

        def key(value: str | None) -> str:
            return (
                ""
                if value is None
                else (needs[value]["key"] if value in needs else NO_NEED)
            )

        out.append(
            {
                **{k: v for k, v in u.items() if k != "scenario_id"},
                "pass1": key(latest["1"].get(qid)),
                "pass2": key(latest["2"].get(qid)),
                "final": key(latest["final"].get(qid)),
                "need_id": decided or "",
                "need_key": key(decided),
                "need_topic": needs[decided]["topic"] if decided else "",
                "status": status,
                "sent": "" if decided is None else int(qid in sent),
                # 使用経験者に示す前の個人の情報の確認（記録がなければ空．そのまま示す）
                "presentation": shown[qid]["decision"] if qid in shown else "",
                "presentation_text": shown[qid]["presentation_text"]
                if qid in shown
                else "",
            }
        )
    return out


MAPPING_STATUS_JA = passes.STATUS_JA


# --- 必須情報と採点の例の固定（新しい計画） ------------------------------------------


class RubricNotFrozen(TrialError):
    """必須情報と採点の例を固定する前なので，回答の採点表を出さず，採点を取り込まない（D92(2)）."""


def _require_mapping_plan(
    conn: sqlite3.Connection, experiment_id: str, what: str
) -> None:
    if not uses_mapping(conn, experiment_id):
        raise TrialError(
            f"この計画は，筆者1人が{what}計画ではない（以前の計画は2名の採点表を使う）"
        )


def experiment_needs(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """計画の両商品の，回答枠になる知りたい情報（不足・記述なし）．商品の順と知りたい情報の順に並べる."""
    out = []
    for slot in conn.execute(
        "SELECT p.ord, p.scenario_id, m.name FROM product_slot p JOIN material m ON m.id = p.material_id "
        "WHERE p.experiment_id = ? ORDER BY p.ord",
        (experiment_id,),
    ):
        for n in _frame_needs(conn, slot["scenario_id"]):
            out.append({**n, "slot_ord": slot["ord"], "product": slot["name"]})
    return out


def rubric(conn: sqlite3.Connection, experiment_id: str) -> dict[str, dict[str, str]]:
    """知りたい情報ごとの最後に登録した必須情報（required）と採点の例（examples）."""
    out: dict[str, dict[str, str]] = {}
    for r in conn.execute(
        "SELECT * FROM need_rubric WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        out[r["need_id"]] = {
            "required": r["required"],
            "examples": r["examples"],
            "created_at": r["created_at"],
        }
    return out


def rubric_frozen(conn: sqlite3.Connection, experiment_id: str) -> sqlite3.Row | None:
    """必須情報と採点の例を固定した記録（固定していなければ None）."""
    return conn.execute(
        "SELECT * FROM rubric_freeze WHERE experiment_id = ?", (experiment_id,)
    ).fetchone()


def rubric_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """必須情報と採点の例の登録表．登録済みの値と固定した日時を示す．required と examples を書いて取り込む."""
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    current = rubric(conn, experiment_id)
    frozen = rubric_frozen(conn, experiment_id)
    return [
        {
            "slot_ord": n["slot_ord"],
            "product": n["product"],
            "need_id": n["id"],
            "need_key": n["key"],
            "need_kind": n["kind"],
            "need": n["text"],
            "key_points": n["key_points"],
            "condition_value": n["condition_value"],
            "required": current.get(n["id"], {}).get("required", ""),
            "examples": current.get(n["id"], {}).get("examples", ""),
            "frozen_at": frozen["frozen_at"] if frozen else "",
        }
        for n in experiment_needs(conn, experiment_id)
    ]


def import_rubric(
    conn: sqlite3.Connection, experiment_id: str, rows: list[dict[str, Any]]
) -> int:
    """必須情報と採点の例を登録する．戻り値は保存した行数.

    各行は need_id，required（回答に含まれるべき情報），examples（採点の例．一致・一部・含まないの例など）を持つ．
    両方が空の行は飛ばす．最後の登録と同じ内容の行は保存しない．固定した後は登録しない．
    """
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    frozen = rubric_frozen(conn, experiment_id)
    if frozen:
        raise TrialError(
            f"必須情報と採点の例は {frozen['frozen_at']} に固定した．固定した後は登録し直さない"
        )
    needs = {n["id"]: n for n in experiment_needs(conn, experiment_id)}
    current = rubric(conn, experiment_id)
    out = []
    for i, row in enumerate(rows, start=2):
        required = str(row.get("required", "") or "").strip()
        examples = str(row.get("examples", "") or "").strip()
        if not required and not examples:
            continue
        need_id = str(row.get("need_id", "")).strip()
        if need_id not in needs:
            raise TrialError(
                f"{i}行目：この計画の回答枠の知りたい情報ではない（{need_id}）"
            )
        if not required or not examples:
            raise TrialError(
                f"{i}行目：必須情報（required）と採点の例（examples）の両方を書く（{needs[need_id]['key']}）"
            )
        last = current.get(need_id)
        if last and (last["required"], last["examples"]) == (required, examples):
            continue
        out.append(
            {
                "id": random_id("rbr"),
                "experiment_id": experiment_id,
                "need_id": need_id,
                "required": required,
                "examples": examples,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "need_rubric", out)
    return len(out)


def freeze_rubric(
    conn: sqlite3.Connection, experiment_id: str, note: str = ""
) -> dict[str, Any]:
    """必須情報と採点の例を固定し，固定した日時と内容のハッシュ値を記録する．一度だけ行い，取り消さない.

    回答枠になるすべての知りたい情報に必須情報と採点の例が登録されていなければ固定しない．
    """
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    if rubric_frozen(conn, experiment_id):
        raise TrialError("必須情報と採点の例はすでに固定した")
    needs = experiment_needs(conn, experiment_id)
    current = rubric(conn, experiment_id)
    missing = [
        f"商品{n['slot_ord'] + 1}の{n['key']}" for n in needs if n["id"] not in current
    ]
    if missing or not needs:
        raise TrialError(
            f"必須情報と採点の例が登録されていない知りたい情報がある：{'，'.join(missing) or 'なし'}"
        )
    content = [
        {
            "need_id": n["id"],
            "required": current[n["id"]]["required"],
            "examples": current[n["id"]]["examples"],
        }
        for n in needs
    ]
    record = {
        "experiment_id": experiment_id,
        "frozen_at": db.now(),
        "digest": checksum(db.jdump(content)),
        "needs": len(needs),
        "note": note.strip(),
    }
    with db.transaction(conn):
        db.insert(conn, "rubric_freeze", record)
    return record


def require_frozen(conn: sqlite3.Connection, experiment_id: str) -> sqlite3.Row:
    frozen = rubric_frozen(conn, experiment_id)
    if frozen is None:
        raise RubricNotFrozen(
            "必須情報と採点の例をまだ固定していない．回答を採点する前に登録して固定する"
            "（study score rubric で登録し，study score freeze で固定する）"
        )
    return frozen


# --- 回答の採点（新しい計画．筆者1人の2回の採点） --------------------------------------

ANSWER_PASSES = passes.PASSES


def answer_units(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """採点の対象．回答枠に結びついた回答のうち，回答した（回答できないでない）ものと，その知りたい情報."""
    units: dict[tuple[str, str], dict[str, Any]] = {}
    for f in frame_rows(conn, experiment_id):
        if f["answer_id"] and f["gate"] == "can":
            units.setdefault((f["answer_id"], f["need_id"]), f)
    return list(units.values())


def _latest_answer(conn: sqlite3.Connection, experiment_id: str) -> passes.Latest:
    latest = passes.empty()
    for r in conn.execute(
        "SELECT * FROM answer_judgment WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        latest[r["pass"]][(r["answer_id"], r["need_id"])] = r["level"]
    return latest


def _answer_sheet_row(
    f: dict[str, Any], pass_: str, criteria: dict[str, dict[str, str]]
) -> dict[str, Any]:
    c = criteria.get(f["need_id"], {})
    return {
        "pass": pass_,
        "answer_id": f["answer_id"],
        "product": f["product"],
        "question": f["question"],
        "answer_choice": f["answer_choice"],
        "answer_number": f["answer_number"],
        "answer_text": f["answer_text"],
        "need_id": f["need_id"],
        "need": f["need"],
        "condition_value": f["condition_value"],
        "required": c.get("required", ""),
        "examples": c.get("examples", ""),
        "level": "",
    }


def answer_score_sheet(
    conn: sqlite3.Connection, experiment_id: str, pass_: str = "1"
) -> list[dict[str, Any]]:
    """回答の採点表（1回目か2回目）．固定した必須情報と採点の例を並べ，方式名と作成の履歴は出さない.

    両方式の回答を回ごとに異なる種で無作為に並べ，ほかの回の採点は出さない．level に match（必須情報を
    すべて含む），partial（一部），none（含まない）を書く．必須情報と採点の例を固定する前は出さない．
    """
    if pass_ not in ("1", "2"):
        raise TrialError("採点表の回は 1 か 2")
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    require_frozen(conn, experiment_id)
    criteria = rubric(conn, experiment_id)
    units = sorted(
        answer_units(conn, experiment_id), key=lambda f: (f["answer_id"], f["need_id"])
    )
    passes.rng("answer-score", experiment_id, pass_).shuffle(units)
    return [_answer_sheet_row(f, pass_, criteria) for f in units]


def answer_score_disagreements(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """1回目と2回目の採点が異なった回答の決め直しの表．両方の採点を示し，必須情報の定義と照らして level を書く."""
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    require_frozen(conn, experiment_id)
    criteria = rubric(conn, experiment_id)
    latest = _latest_answer(conn, experiment_id)
    rows = []
    for f in sorted(
        answer_units(conn, experiment_id), key=lambda f: (f["answer_id"], f["need_id"])
    ):
        key = (f["answer_id"], f["need_id"])
        state, _ = passes.status(latest, key)
        if state not in ("disagree", "resolved"):
            continue
        rows.append(
            {
                **_answer_sheet_row(f, "final", criteria),
                "pass1": latest["1"][key],
                "pass2": latest["2"][key],
                "level": latest["final"].get(key, "") if state == "resolved" else "",
            }
        )
    passes.rng("answer-score", experiment_id, "final").shuffle(rows)
    return rows


def import_answer_scores(
    conn: sqlite3.Connection, experiment_id: str, pass_: str, rows: list[dict[str, Any]]
) -> int:
    """記入した回答の採点表（1回目・2回目・決め直し）を取り込む．level が空の行は飛ばす．戻り値は保存した行数.

    必須情報と採点の例を固定する前は取り込まない．2回目は1回目を採点した回答だけ，決め直しは2回の採点が
    異なった回答だけを受け付ける．
    """
    if pass_ not in ANSWER_PASSES:
        raise TrialError(f"採点の回は {', '.join(ANSWER_PASSES)} のいずれか")
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    require_frozen(conn, experiment_id)
    units = {(f["answer_id"], f["need_id"]) for f in answer_units(conn, experiment_id)}
    latest = _latest_answer(conn, experiment_id)
    out = []
    for i, row in enumerate(rows, start=2):
        level = str(row.get("level", "")).strip()
        if not level:
            continue
        if level not in LEVELS:
            raise TrialError(
                f"{i}行目：level は {', '.join(LEVELS)} のいずれか（{level}）"
            )
        marked = str(row.get("pass", "")).strip()
        if marked and marked != pass_:
            raise TrialError(
                f"{i}行目：{marked}回目の採点表の行を {pass_} として取り込もうとしている"
            )
        key = (
            str(row.get("answer_id", "")).strip(),
            str(row.get("need_id", "")).strip(),
        )
        if key not in units:
            raise TrialError(
                f"{i}行目：この実験の採点の対象ではない（{key[0]}，{key[1]}）"
            )
        problem = passes.check(latest, key, pass_)
        if problem:
            raise TrialError(f"{i}行目：{problem.replace('対象', '回答')}（{key[0]}）")
        out.append(
            {
                "id": random_id("ajd"),
                "experiment_id": experiment_id,
                "pass": pass_,
                "answer_id": key[0],
                "need_id": key[1],
                "level": level,
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "answer_judgment", out)
    return len(out)


def answer_agreement(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """回答の採点の1回目と2回目の一致（3段階と，必須情報をすべて含むかの二値）と決め直しの進み具合，固定の日時."""
    latest = _latest_answer(conn, experiment_id)
    keys = [(f["answer_id"], f["need_id"]) for f in answer_units(conn, experiment_id)]
    result = passes.agreement(latest, keys)
    binary = passes.agreement(
        latest, keys, label=lambda v: "match" if v == "match" else "other"
    )
    frozen = rubric_frozen(conn, experiment_id)
    return {
        **result,
        "binary_percent": binary["percent"],
        "binary_kappa": binary["kappa"],
        "frozen_at": frozen["frozen_at"] if frozen else None,
    }


def answer_score_rows(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """回答ごとの採点の記録（分析用．方式つき）．level は2回が一致した値か決め直した値."""
    _require_mapping_plan(conn, experiment_id, "回答を採点する")
    latest = _latest_answer(conn, experiment_id)
    out = []
    for f in answer_units(conn, experiment_id):
        key = (f["answer_id"], f["need_id"])
        state, level = passes.status(latest, key)
        out.append(
            {
                **{
                    k: f[k]
                    for k in (*_BASE, "frame_id", "answer_id", "need_id", "need_key")
                },
                "pass1": latest["1"].get(key, ""),
                "pass2": latest["2"].get(key, ""),
                "final": latest["final"].get(key, ""),
                "level": level or "",
                "status": state,
            }
        )
    return out


def _answer_levels(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[tuple[str, str], str | None]:
    """回答と知りたい情報の組ごとの確定した採点（未確定は None）.

    新しい計画は筆者1人の2回の採点（一致した値か決め直した値），以前の計画は2名の採点（一致か協議）を使う．
    """
    if uses_mapping(conn, experiment_id):
        latest = _latest_answer(conn, experiment_id)
        keys = set().union(*(latest[p].keys() for p in ANSWER_PASSES))
        return {k: passes.status(latest, k)[1] for k in keys}
    return {
        k: v["level"] for k, v in consolidated(conn, experiment_id, "answer").items()
    }


# --- 質問の適切さ（補助指標．新しい計画） ---------------------------------------------

ADEQUACY = {"yes": 1, "no": 0}
ADEQUACY_INPUT = {"yes": 1, "no": 0, "1": 1, "0": 0, "はい": 1, "いいえ": 0}
ADEQUACY_CLASS_JA = {
    "first": "回答してもらった最初の質問が必要な情報と条件を表していた",
    "later_only": "後から確定した質問だけが必要な情報と条件を表していた",
    "none": "対応づけた質問のどれも必要な情報と条件を表していなかった",
    "no_question": "対応づけた質問がない",
    "pending": "未確定：適切さの判定待ち",
}
"""回答枠ごとの質問の適切さの分類（修士論文8.5の補助指標の一つ目）．空は分母に入れない枠（未使用・未確定）."""


def adequacy_units(
    conn: sqlite3.Connection, experiment_id: str
) -> list[dict[str, Any]]:
    """適切さの判定の対象．知りたい情報に対応づけが確定した質問（回したかどうかによらない）と，その知りたい情報."""
    decisions = mapping_decisions(conn, experiment_id)
    return [
        {**u, "need_id": decisions[u["question_id"]]}
        for u in mapping_units(conn, experiment_id)
        if decisions.get(u["question_id"])
    ]


def adequacy_sheet(
    conn: sqlite3.Connection, experiment_id: str, *, seed: int | None = None
) -> list[dict[str, Any]]:
    """質問の適切さの判定表（対応づけとは別の表．1回だけ判定する）.

    対応づけた知りたい情報について，質問が必要な情報と条件を表しているかを adequate に yes か no で書く．
    方式名，購入検討者，相，作成の履歴，回したかどうか（最初の質問か）は出さず，無作為に並べる．
    必須情報は登録済みならその値，なければ知りたい情報の要点を示す．
    """
    _require_mapping_plan(conn, experiment_id, "質問を対応づける")
    criteria = rubric(conn, experiment_id)
    needs = {n["id"]: n for n in experiment_needs(conn, experiment_id)}
    units = sorted(
        adequacy_units(conn, experiment_id),
        key=lambda u: (u["question_id"], u["need_id"]),
    )
    (
        random.Random(seed)
        if seed is not None
        else passes.rng("adequacy", experiment_id, "1")
    ).shuffle(units)
    rows = []
    for u in units:
        n = needs[u["need_id"]]
        rows.append(
            {
                "question_id": u["question_id"],
                "product": u["product"],
                "question": u["question"],
                "need_id": n["id"],
                "need": n["text"],
                "condition_value": n["condition_value"],
                "required": criteria.get(n["id"], {}).get("required")
                or n["key_points"],
                "adequate": "",
            }
        )
    return rows


def import_adequacy(
    conn: sqlite3.Connection, experiment_id: str, rows: list[dict[str, Any]]
) -> int:
    """記入した適切さの判定表を取り込む．adequate が空の行は飛ばす．戻り値は保存した行数."""
    _require_mapping_plan(conn, experiment_id, "質問を対応づける")
    units = {
        (u["question_id"], u["need_id"]) for u in adequacy_units(conn, experiment_id)
    }
    out = []
    for i, row in enumerate(rows, start=2):
        raw = str(row.get("adequate", "")).strip()
        if not raw:
            continue
        if raw not in ADEQUACY_INPUT:
            raise TrialError(f"{i}行目：adequate は yes か no（{raw}）")
        key = (
            str(row.get("question_id", "")).strip(),
            str(row.get("need_id", "")).strip(),
        )
        if key not in units:
            raise TrialError(
                f"{i}行目：対応づけが確定した質問と知りたい情報の組ではない（{key[0]}，{key[1]}）"
            )
        out.append(
            {
                "id": random_id("qad"),
                "experiment_id": experiment_id,
                "question_id": key[0],
                "need_id": key[1],
                "adequate": ADEQUACY_INPUT[raw],
                "created_at": db.now(),
            }
        )
    with db.transaction(conn):
        db.insert_many(conn, "question_adequacy", out)
    return len(out)


def _latest_adequacy(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for r in conn.execute(
        "SELECT * FROM question_adequacy WHERE experiment_id = ? ORDER BY rowid",
        (experiment_id,),
    ):
        out[(r["question_id"], r["need_id"])] = r["adequate"]
    return out


def adequacy_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答枠ごとの質問の適切さ（方式つき）.

    対応づけた質問を確定の順に並べ，最初の質問（使用経験者に回した質問）と，後から確定した質問の判定を示す．
    adequacy_class は ADEQUACY_CLASS_JA のキー．招待が未使用・相が未確定・対応づけが未確定の枠は空にする．
    """
    _require_mapping_plan(conn, experiment_id, "質問を対応づける")
    judged = _latest_adequacy(conn, experiment_id)
    mapped: dict[tuple[str, int, str], list[dict[str, Any]]] = {}
    for u in adequacy_units(conn, experiment_id):  # 確定の順
        mapped.setdefault((u["session_id"], u["phase"], u["need_id"]), []).append(u)
    out = []
    for f in frame_rows(conn, experiment_id):
        questions = (
            mapped.get((f["session_id"], f["phase"], f["need_id"]), [])
            if f["session_id"]
            else []
        )
        values = [judged.get((u["question_id"], f["need_id"])) for u in questions]
        first, later = (values[0] if values else None), values[1:]
        if f["status"] in ("not_started", "incomplete", "unmapped"):
            cls = ""
        elif not questions:
            cls = "no_question"
        elif first == 1:
            cls = "first"
        elif first is None:
            cls = "pending"
        elif 1 in later:
            cls = "later_only"
        elif None in later:
            cls = "pending"
        else:
            cls = "none"
        out.append(
            {
                **{
                    k: f[k]
                    for k in (
                        *_BASE,
                        "frame_id",
                        "need_id",
                        "need_key",
                        "need_kind",
                        "status",
                    )
                },
                "mapped_questions": len(questions),
                "first_question_id": questions[0]["question_id"] if questions else "",
                "first_adequate": "" if first is None else first,
                "later_questions": len(later),
                "later_adequate": sum(v == 1 for v in later),
                "unjudged": sum(v is None for v in values),
                "adequacy_class": cls,
            }
        )
    return out


# --- H3：回答枠と回答 ---------------------------------------------------------


FRAME_STATUS_JA = {
    "success": "成功（必須情報をすべて含む回答）",
    "partial": "不成功：一部だけの回答",
    "answer_none": "不成功：必須情報を含まない回答",
    "unable": "不成功：回答不能（経験していない・使い方が違う）",
    "declined": "不成功：回答の辞退（「回答しない」を選んだ）",
    "no_question": "不成功：一致する質問なし（生成失敗・無関係の質問を含む）",
    "not_assigned": "欠測：回答者への割り付け漏れ",
    "withheld": "欠測：個人の情報を含むため使用経験者に示さなかった",
    "not_collected": "欠測：回収漏れ（割り付け後に未回答で終了）",
    "pending": "未確定：回答待ち",
    "question_unscored": "未確定：質問の採点待ち（以前の計画）",
    "unmapped": "未確定：質問と知りたい情報の対応づけ待ち",
    "answer_unscored": "未確定：回答の採点待ち",
    "incomplete": "対象外：課題が未開始か実施中（制限時間に達していない）",
    "not_started": "対象外：招待が使われていない",
}
FRAME_SUCCESS = {
    "success": 1,
    "partial": 0,
    "answer_none": 0,
    "unable": 0,
    "declined": 0,
    "no_question": 0,
}
FRAME_MISSING = ("not_assigned", "not_collected", "withheld")


def frame_links(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答枠ごとの，回答を求める質問（依頼）.

    新しい計画（frame_link = attribute）では，その知りたい情報に対応づけた質問のうち最初に確定した
    質問である．その相に対応づけの決まっていない質問があれば unmapped（未確定）にする．その質問を個人の情報の
    確認で「示さない」とした場合は withheld（欠測）にし，割り当てない（次の質問で代えない）．以前の計画では，
    一致と採点された最終質問のうち最も早く作った記録を使う．撤回した購入検討者の枠は含めない.
    """
    mapped = uses_mapping(conn, experiment_id)
    scores = {} if mapped else consolidated(conn, experiment_id, "question")
    decisions = mapping_decisions(conn, experiment_id) if mapped else {}
    shown = presentation.latest(conn, experiment_id) if mapped else {}
    units: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for u in (mapping_units if mapped else question_units)(conn, experiment_id):
        units.setdefault((u["session_id"], u["phase"]), []).append(u)
    out = []
    for f in conn.execute(
        "SELECT f.*, i.seq AS seq FROM answer_frame f JOIN trial_invite i ON i.id = f.invite_id "
        "WHERE f.experiment_id = ? ORDER BY i.seq, f.phase, f.rowid",
        (experiment_id,),
    ):
        # 実験の招待は1コード1セッションである．使い回せるデモの招待では最後のセッションを使う．
        session = conn.execute(
            "SELECT s.*, i.seq AS seq, i.stratum AS stratum FROM trial_session s "
            "JOIN trial_invite i ON i.id = s.invite_id WHERE s.invite_id = ? ORDER BY s.rowid DESC LIMIT 1",
            (f["invite_id"],),
        ).fetchone()
        row: dict[str, Any] = {
            "frame_id": f["id"],
            "need_id": f["need_id"],
            "phase": f["phase"],
            "seq": f["seq"],
            "question_id": "",
            "mapped_questions": "",
        }
        if session is not None and withdrawal.buyer_withdrawn(conn, session["id"]):
            continue
        if session is None:
            out.append(
                {
                    **row,
                    "status": "not_started",
                    "session": None,
                    "request_id": "",
                    "question": "",
                }
            )
            continue
        if not _confirmed(conn, session["id"], f["phase"]):
            out.append(
                {
                    **row,
                    "status": "incomplete",
                    "session": session,
                    "request_id": "",
                    "question": "",
                }
            )
            continue
        if mapped:
            mine = units.get((session["id"], f["phase"]), [])
            hits = [u for u in mine if decisions.get(u["question_id"]) == f["need_id"]]
            if any(decisions.get(u["question_id"]) is None for u in mine):
                hit, status = None, "unmapped"
            else:
                # 一つの知りたい情報には，最初に確定した質問を一つだけ回す．質問の内容の良さでは選ばない．
                hit = hits[0] if hits else None
                status = "linked" if hit else "no_question"
                if (
                    hit
                    and hit["question_id"] in shown
                    and shown[hit["question_id"]]["decision"] == "withhold"
                ):
                    status = "withheld"
            out.append(
                {
                    **row,
                    "status": status,
                    "session": session,
                    "request_id": hit["request_id"] if hit else "",
                    "question": hit["question"] if hit else "",
                    "question_id": hit["question_id"] if hit else "",
                    "mapped_questions": len(hits),
                }
            )
            continue
        mine = sorted(
            units.get((session["id"], f["phase"]), []), key=lambda u: u["created_at"]
        )
        levels = [
            (u, (scores.get((u["final_qid"], f["need_id"])) or {}).get("level"))
            for u in mine
            if u["final_qid"]
        ]
        hit = next((u for u, level in levels if level == "match"), None)
        if hit is not None:
            status = "linked"
        elif any(level is None for _, level in levels):
            status = "question_unscored"
        else:
            status = "no_question"
        out.append(
            {
                **row,
                "status": status,
                "session": session,
                "request_id": hit["final_request_id"] if hit else "",
                "question": hit["final_text"] if hit else "",
                "question_id": hit["final_qid"] if hit else "",
                "mapped_questions": "",
            }
        )
    return out


def linked_requests(
    conn: sqlite3.Connection, experiment_id: str
) -> dict[str, dict[str, Any]]:
    """回答を求める依頼と，その依頼に結びついた枠の質問内容・商品・条件．使用経験者への割り付けに使う."""
    out: dict[str, dict[str, Any]] = {}
    for link in frame_links(conn, experiment_id):
        if link["status"] != "linked":
            continue
        session = link["session"]
        entry = out.setdefault(
            link["request_id"],
            {
                "request_id": link["request_id"],
                "session_id": session["id"],
                "phase": link["phase"],
                "condition": study2_invitations.condition_of(session, link["phase"]),
                "slot_ord": study2_invitations.slot_for_phase(
                    conn, session, link["phase"]
                )["ord"],
                "need_ids": set(),
                "frame_ids": [],
            },
        )
        entry["need_ids"].add(link["need_id"])
        entry["frame_ids"].append(link["frame_id"])
    return out


def frame_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """回答枠ごとの行．分母は登録した枠のすべてであり，作られた質問から選び直さない.

    撤回した購入検討者の枠は含めず，撤回した使用経験者の割り当て・回答・辞退は使わない（ほかの使用経験者に割り当て
    直すまで not_assigned）．presentation は，使用経験者に質問を初めて示した時点で有効だった示し方（as_is，redact．
    示していなければ空）であり，採点には元の文（question）を使う．
    """
    answers = _answer_levels(conn, experiment_id)
    mapped = uses_mapping(conn, experiment_id)
    live = withdrawal.answer_clause("s")
    need_info = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT n.* FROM scenario_need n JOIN product_slot p ON p.scenario_id = n.scenario_id WHERE p.experiment_id = ?",
            (experiment_id,),
        )
    }
    out = []
    for link in frame_links(conn, experiment_id):
        need = need_info[link["need_id"]]
        session = link["session"]
        base = (
            _phase_base(conn, session, link["phase"])
            if session is not None
            else {
                "session_id": "",
                "seq": link["seq"],
                "group": study2_design.WITHIN_GROUP,
                "condition": "",
                "phase": link["phase"],
                "slot_ord": "",
                "product": "",
                "order": "",
                "first_slot": "",
            }
        )
        row = {
            **{k: v for k, v in base.items() if k != "scenario_id"},
            "frame_id": link["frame_id"],
            "need_id": need["id"],
            "need_key": need["key"],
            "need_kind": need["kind"],
            "need": need["text"],
            "key_points": need["key_points"],
            "condition_value": need["condition_value"],
            "need_topic": need["topic"],
            "request_id": link["request_id"],
            "question_id": link["question_id"],
            "question": link["question"],
            "mapped_questions": link["mapped_questions"],
            "owner_session_id": "",
            "answer_id": "",
            "gate": "",
            "answer_choice": "",
            "answer_number": "",
            "answer_text": "",
            "answer_level": "",
            "presentation": "",
        }
        status = link["status"]
        if status == "linked":
            assigned = conn.execute(
                "SELECT g.session_id, s.ended_at FROM answer_assignment g JOIN answer_session s ON s.id = g.session_id "
                f"WHERE g.request_id = ? AND {live} ORDER BY g.rowid",
                (link["request_id"],),
            ).fetchall()
            answered = conn.execute(
                f"SELECT a.* FROM answer a JOIN answer_session s ON s.id = a.session_id WHERE a.request_id = ? AND {live} "
                "ORDER BY a.rowid LIMIT 1",
                (link["request_id"],),
            ).fetchone()
            declined = conn.execute(
                f"SELECT d.* FROM answer_decline d JOIN answer_session s ON s.id = d.session_id WHERE d.request_id = ? "
                f"AND {live} ORDER BY d.rowid LIMIT 1",
                (link["request_id"],),
            ).fetchone()
            shown_at = conn.execute(
                f"SELECT e.created_at FROM answer_event e JOIN answer_session s ON s.id = e.session_id "
                f"WHERE e.name = 'request_shown' AND e.payload = ? AND {live} ORDER BY e.rowid LIMIT 1",
                (db.jdump({"request_id": link["request_id"]}),),
            ).fetchone()
            if shown_at is not None and mapped:
                pres = presentation.at(
                    conn, experiment_id, link["question_id"], shown_at["created_at"]
                )
                row["presentation"] = pres["decision"] if pres else "as_is"
            elif shown_at is not None:
                row["presentation"] = "as_is"
            if answered is not None:
                row |= {
                    "owner_session_id": answered["session_id"],
                    "answer_id": answered["id"],
                    "gate": answered["gate"],
                    "answer_choice": answered["choice"],
                    "answer_number": answered["number"],
                    "answer_text": answered["text"],
                }
                if answered["gate"] != "can":
                    status = "unable"
                else:
                    level = answers.get((answered["id"], need["id"]))
                    row["answer_level"] = level or ""
                    status = {
                        "match": "success",
                        "partial": "partial",
                        "none": "answer_none",
                    }.get(level or "", "answer_unscored")
            elif declined is not None:
                status = "declined"
                row["owner_session_id"] = declined["session_id"]
            elif not assigned:
                status = "not_assigned"
            elif all(a["ended_at"] for a in assigned):
                status = "not_collected"
                row["owner_session_id"] = assigned[-1]["session_id"]
            else:
                status = "pending"
                row["owner_session_id"] = assigned[-1]["session_id"]
        row["status"] = status
        row["success"] = FRAME_SUCCESS.get(status, "")
        # 感度分析：一部を含む回答を成功とする，欠測を不成功とする．
        row["success_partial_ok"] = (
            1 if status in ("success", "partial") else FRAME_SUCCESS.get(status, "")
        )
        row["success_missing_as_fail"] = (
            0 if status in FRAME_MISSING else FRAME_SUCCESS.get(status, "")
        )
        out.append(row)
    return out


# --- H4：相ごとの時間と内訳 ---------------------------------------------------


TASK_STATUS_JA = {
    "completed": "完了（終了のボタン）",
    "time_limit": "未完了：制限時間に達した",
    "in_progress": "実施中：商品ページを表示し，制限時間に達していない（分析から除き，件数を示す）",
    "not_started": "未開始：商品ページを表示していない",
}
"""課題（相）の状態（修士論文8.4．S10.8）．制限時間で終えた課題は未完了であり，作成時間の主な分析に含めない．
終わり方の記録がなくても制限時間を過ぎた課題（参加者が画面を閉じた場合など）は time_limit とする（trial.effective_end）."""


def task_status(end: str, shown: bool) -> str:
    """課題の状態（TASK_STATUS_JA のキー）．end は trial.effective_end の値."""
    if end == "finished":
        return "completed"
    if end == "time_limit":
        return "time_limit"
    return "in_progress" if shown else "not_started"


def phase_rows(conn: sqlite3.Connection, experiment_id: str) -> list[dict[str, Any]]:
    """購入検討者・相ごとの課題時間と内訳．未確定の相も行に残し，task_sec を空にする.

    completed は終了のボタンで終えた課題だけを1にする．制限時間で終えた課題（end = time_limit）は未完了であり，
    task_sec は制限時間になる（作成時間の主な分析には含めず，打ち切りの感度分析で使う）.
    """
    units: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for u in question_units(conn, experiment_id):
        units.setdefault((u["session_id"], u["phase"]), []).append(u)
    out = []
    for s in within_sessions(conn, experiment_id):
        for phase in (1, 2):
            base = _phase_base(conn, s, phase)
            shown = trial._event_time(conn, s["id"], "task_shown", phase)
            # 終わりの時刻．記録がなくても制限時間を過ぎた相は制限時間の終わり（trial.effective_end_time）
            confirmed = trial.effective_end_time(conn, s["id"], phase)
            brief = trial._event_time(conn, s["id"], "brief_shown", phase)
            task_sec = core_timing._seconds(shown, confirmed)
            hidden = legacy_trial_analysis._hidden_seconds(conn, s["id"], phase)
            waits = [
                db.jload(r["payload"], {}).get("wait_ms", 0)
                for r in conn.execute(
                    "SELECT payload FROM trial_event WHERE session_id = ? AND phase = ? AND name = 'generation'",
                    (s["id"], phase),
                )
            ]
            mine = units.get((s["id"], phase), [])
            ratings = trial.rating_values(conn, s["id"], phase)
            end = trial.effective_end(conn, s["id"], phase)
            out.append(
                {
                    **{k: v for k, v in base.items() if k != "scenario_id"},
                    # confirmed は課題を終えたか（終了のボタンでも制限時間でも．記録がなくても制限時間を過ぎた相を含む）．
                    # 完了は completed（終了のボタン）だけ
                    "confirmed": int(bool(confirmed)),
                    # finished＝終了のボタン，time_limit＝制限時間で打ち切った（未完了．task_sec は制限時間）
                    "end": end,
                    "started": int(bool(shown or confirmed)),
                    "completed": int(end == "finished"),
                    "task_status": task_status(end, bool(shown)),
                    "task_sec": task_sec,
                    "hidden_sec": hidden,
                    "active_sec": round(task_sec - (hidden or 0.0), 1)
                    if task_sec is not None
                    else None,
                    "brief_sec": core_timing._seconds(
                        brief, trial._event_time(conn, s["id"], "brief_done", phase)
                    ),
                    "wait_sec": round(sum(waits) / 1000, 1),
                    "generations": len(waits),
                    "records": len(mine),
                    "questions": sum(bool(u["final_text"]) for u in mine),
                    "failed": sum(u["failed"] for u in mine),
                    "unconfirmed": sum(u["origin"] in UNCONFIRMED for u in mine),
                    "confirmed_choice": sum(u["origin"] == "confirmed" for u in mine),
                    "own_text": sum(u["origin"] == "own_text" for u in mine),
                    **{
                        f"rating_{k}": ratings.get(k, "")
                        for k in study2_design.RATING_QUESTIONS
                    },
                    "rating_wording": trial.rating_wording(conn, s["id"], phase)
                    if ratings
                    else "",
                }
            )
    return out


# --- 要約 ------------------------------------------------------------------


def _share(values: list[Any]) -> dict[str, Any]:
    known = [v for v in values if v in (0, 1)]
    return {
        "n": len(values),
        "known": len(known),
        "share": (sum(known) / len(known)) if known else None,
    }


def summary(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """方式ごとの記述統計．検定は書き出した表で行う."""
    frames = frame_rows(conn, experiment_id)
    phases = phase_rows(conn, experiment_id)
    out: dict[str, Any] = {"h3": {}, "h4": {}}
    for condition in study2_design.WITHIN_PAIR:
        rows = [r for r in frames if r["condition"] == condition]
        counted = [r for r in rows if r["status"] not in ("incomplete", "not_started")]
        out["h3"][condition] = {
            "frames": len(counted),
            "status": dict(Counter(r["status"] for r in rows)),
            "success": _share([r["success"] for r in counted]),
            "missing_as_fail": _share([r["success_missing_as_fail"] for r in counted]),
            "partial_ok": _share([r["success_partial_ok"] for r in counted]),
        }
        # 作成時間は完了した課題（終了のボタン）だけ．制限時間で終えた課題は未完了として数える
        times = [
            r["task_sec"]
            for r in phases
            if r["condition"] == condition
            and r["completed"]
            and r["task_sec"] is not None
        ]
        out["h4"][condition] = {
            "n": len(times),
            "median_sec": statistics.median(times) if times else None,
            "unconfirmed_phases": sum(
                1 for r in phases if r["condition"] == condition and not r["completed"]
            ),
            "time_limit_phases": sum(
                1
                for r in phases
                if r["condition"] == condition and r["end"] == "time_limit"
            ),
        }
    out["agreement"] = {unit: agreement(conn, experiment_id, unit) for unit in UNITS}
    if uses_mapping(conn, experiment_id):
        out["mapping"] = mapping_agreement(conn, experiment_id)
        out["answer_scores"] = answer_agreement(conn, experiment_id)
    return out


def progress(conn: sqlite3.Connection, experiment_id: str, unit: str) -> dict[str, Any]:
    """採点の進み具合．採点表の組（採点対象と質問内容）ごとに，確定・協議待ち・1名だけ・未採点を数える."""
    if unit not in UNITS:
        raise TrialError(f"採点の対象は {', '.join(UNITS)} のいずれか")
    sheet = (question_sheet if unit == "question" else answer_sheet)(
        conn, experiment_id, seed=0
    )
    key = "question_id" if unit == "question" else "answer_id"
    targets = {(r[key], r["need_id"]) for r in sheet}
    pairs = consolidated(conn, experiment_id, unit)
    status = Counter(pairs[t]["status"] for t in targets if t in pairs)
    coders = Counter(c for t in targets if t in pairs for c in pairs[t]["coders"])
    return {
        "targets": len(targets),
        "done": status["consensus"] + status["agreed"],
        "consensus": status["consensus"],
        "agreed": status["agreed"],
        "disagree": status["disagree"],
        "single": status["single"],
        "unscored": len(targets) - sum(status.values()),
        "coders": dict(sorted(coders.items())),
    }


def _t_crit(df: int, level: float = 0.975) -> float:
    """t 分布の分位点（二分法）."""
    from review_study.studies.study2.power import t_upper

    lo, hi = 0.0, 100.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if float(t_upper(mid, df)) > 1 - level:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _mean_ci(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "low": None, "high": None}
    mean = statistics.mean(values)
    if n < 2:
        return {"n": n, "mean": mean, "low": None, "high": None}
    half = _t_crit(n - 1) * statistics.stdev(values) / math.sqrt(n)
    return {"n": n, "mean": mean, "low": mean - half, "high": mean + half}


def paired(conn: sqlite3.Connection, experiment_id: str) -> dict[str, Any]:
    """購入検討者ごとの対応のある比較（画面の確認用．本分析は書き出した表で混合モデルを使う）.

    H4：購入検討者ごとに，課題時間の対数の差（提案 − 自由記述）を求め，比（幾何平均の比）と95%区間に
    戻す．両方の相がそろった購入検討者だけを使い，使った人数を示す.
    """
    times: dict[str, dict[str, float]] = {}
    for r in phase_rows(conn, experiment_id):
        if r["task_sec"] and r["completed"]:  # 制限時間で終えた課題（未完了）は含めない
            times.setdefault(r["session_id"], {})[r["condition"]] = r["task_sec"]
    h4 = []
    for session_id, by in times.items():
        if by.get("role") and by.get("free_text"):
            h4.append(
                {
                    "session_id": session_id,
                    "role": by["role"],
                    "free_text": by["free_text"],
                    "log_ratio": math.log(by["role"] / by["free_text"]),
                }
            )
    log_ci = _mean_ci([r["log_ratio"] for r in h4])
    ratio = {
        k: (math.exp(v) if v is not None and k != "n" else v) for k, v in log_ci.items()
    }
    return {"h4": {"buyers": h4, **ratio, "log": log_ci}}


# --- 書き出し ----------------------------------------------------------------

_BASE = [
    "session_id",
    "seq",
    "group",
    "order",
    "first_slot",
    "condition",
    "phase",
    "slot_ord",
    "product",
]
_ANSWER_SHEET = [
    "pass",
    "answer_id",
    "product",
    "question",
    "answer_choice",
    "answer_number",
    "answer_text",
    "need_id",
    "need",
    "condition_value",
    "required",
    "examples",
    "level",
]


def _survey():
    from review_study.studies.study2 import survey

    return survey


TABLES = {
    "question-sheet": (
        question_sheet,
        [
            "question_id",
            "product",
            "question",
            "need_id",
            "need",
            "key_points",
            "condition_value",
            "level",
        ],
    ),
    "answer-sheet": (
        answer_sheet,
        [
            "answer_id",
            "product",
            "question",
            "answer_choice",
            "answer_number",
            "answer_text",
            "need_id",
            "need",
            "key_points",
            "condition_value",
            "level",
        ],
    ),
    "mapping-sheet-1": (
        lambda conn, experiment_id: mapping_sheet(conn, experiment_id, "1"),
        [
            "pass",
            "question_id",
            "product",
            "question",
            "choices",
            "need_key",
            *presentation.COLUMNS,
        ],
    ),
    "mapping-sheet-2": (
        lambda conn, experiment_id: mapping_sheet(conn, experiment_id, "2"),
        [
            "pass",
            "question_id",
            "product",
            "question",
            "choices",
            "need_key",
            *presentation.COLUMNS,
        ],
    ),
    "mapping-final": (
        mapping_disagreements,
        [
            "pass",
            "question_id",
            "product",
            "question",
            "choices",
            "pass1",
            "pass2",
            "need_key",
            *presentation.COLUMNS,
        ],
    ),
    "rubric": (
        rubric_rows,
        [
            "slot_ord",
            "product",
            "need_id",
            "need_key",
            "need_kind",
            "need",
            "key_points",
            "condition_value",
            "required",
            "examples",
            "frozen_at",
        ],
    ),
    "answer-sheet-1": (
        lambda conn, experiment_id: answer_score_sheet(conn, experiment_id, "1"),
        _ANSWER_SHEET,
    ),
    "answer-sheet-2": (
        lambda conn, experiment_id: answer_score_sheet(conn, experiment_id, "2"),
        _ANSWER_SHEET,
    ),
    "answer-final": (
        answer_score_disagreements,
        [*_ANSWER_SHEET[:-1], "pass1", "pass2", "level"],
    ),
    "answer-scores": (
        answer_score_rows,
        [
            *_BASE,
            "frame_id",
            "answer_id",
            "need_id",
            "need_key",
            "pass1",
            "pass2",
            "final",
            "level",
            "status",
        ],
    ),
    "adequacy-sheet": (
        adequacy_sheet,
        [
            "question_id",
            "product",
            "question",
            "need_id",
            "need",
            "condition_value",
            "required",
            "adequate",
        ],
    ),
    "adequacy": (
        adequacy_rows,
        [
            *_BASE,
            "frame_id",
            "need_id",
            "need_key",
            "need_kind",
            "status",
            "mapped_questions",
            "first_question_id",
            "first_adequate",
            "later_questions",
            "later_adequate",
            "unjudged",
            "adequacy_class",
        ],
    ),
    "feedback": (
        lambda conn, experiment_id: _survey().feedback_rows(conn, experiment_id),
        [
            *_BASE,
            "frame_id",
            "need_id",
            "need_key",
            "need_kind",
            "request_id",
            "answer_id",
            "answer_level",
            "shown",
            "judgment",
            "judged_at",
        ],
    ),
    "frames": (
        frame_rows,
        [
            *_BASE,
            "frame_id",
            "need_id",
            "need_key",
            "need_kind",
            "need_topic",
            "status",
            "success",
            "success_partial_ok",
            "success_missing_as_fail",
            "request_id",
            "question_id",
            "question",
            "mapped_questions",
            "owner_session_id",
            "answer_id",
            "gate",
            "answer_level",
            "presentation",
        ],
    ),
    "mapping": (
        lambda conn, experiment_id: mapping_rows(conn, experiment_id),
        [
            *_BASE,
            "end",
            "question_id",
            "request_id",
            "question",
            "confirmed_at",
            "pass1",
            "pass2",
            "final",
            "need_id",
            "need_key",
            "need_topic",
            "status",
            "sent",
            "presentation",
            "presentation_text",
        ],
    ),
    "phases": (
        phase_rows,
        [
            *_BASE,
            "confirmed",
            "end",
            "started",
            "completed",
            "task_status",
            "task_sec",
            "hidden_sec",
            "active_sec",
            "brief_sec",
            "wait_sec",
            "generations",
            "records",
            "questions",
            "failed",
            "unconfirmed",
            "confirmed_choice",
            "own_text",
            *(f"rating_{k}" for k in study2_design.RATING_QUESTIONS),
        ],
    ),
}
"""書き出す表の名前，行を作る関数，列．画面（/research/experiments/<exp>/<名前>.csv）と CLI で共通に使う."""


def table_names() -> list[str]:
    """書き出せる表の名前．採点表と記録の表（TABLES）と，分析の表（study2.TABLES）と，補助分析の表（regeneration.TABLES）."""
    from review_study.studies.study2 import analysis as study2
    from review_study.studies.study2 import regeneration

    return [*TABLES, *study2.TABLES, *regeneration.TABLES]


def table(
    conn: sqlite3.Connection, experiment_id: str, name: str, *, seed: int | None = None
) -> tuple[list[str], list[dict[str, Any]]]:
    """表の列と行．seed は判定表（名前が sheet で終わる表）の並びの乱数の種（省くと回ごとに決まった並び）."""
    from review_study.studies.study2 import analysis as study2
    from review_study.studies.study2 import regeneration

    if name not in table_names():
        raise TrialError(f"表の名前は {', '.join(table_names())} のいずれか")
    if study2_planning.plan(conn, experiment_id)["ui"]["design"] != "within":
        raise TrialError("参加者内比較（design = within）の計画ではない")
    if name in study2.TABLES:
        rows_of, columns = study2.TABLES[name]
        return columns, rows_of(study2.analyze(conn, experiment_id))
    if name in regeneration.TABLES:
        rows_of, columns = regeneration.TABLES[name]
        if name.endswith("sheet"):
            return columns, rows_of(conn, experiment_id, seed=seed)
        return columns, rows_of(conn, experiment_id)
    rows_of, columns = TABLES[name]
    return columns, rows_of(conn, experiment_id)
