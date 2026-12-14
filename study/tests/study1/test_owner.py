"""研究1：使用経験者の反応と，購入検討者による当てはまりの判断.

使用条件の入力と群の割り付け，文ごとの反応（問1と問2）と使用条件の対応づけ，
仮説1の集計，第二段階の表示の固定，基準の判断と一致率を確かめる．
"""

from __future__ import annotations

import pytest

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import planning as study2_planning

CONDITIONS = {
    "period": ["1か月未満", "1か月〜1年", "1年以上"],
    "scene": ["寝室", "居間", "仕事部屋"],
    "usage": ["弱運転が中心", "強運転が中心"],
}
PROFILE = {"posted_review": "no", "usage_period": "1y_3y", "usage_frequency": "daily"}


@pytest.fixture
def material_id(conn):
    return study2_planning.plan(conn, demo.setup(conn)["experiment_id"])["slots"][0][
        "material_id"
    ]


@pytest.fixture
def owner_exp(conn, material_id):
    return owner.create_owner_plan(
        conn, name="研究1の試験", material_id=material_id, conditions=CONDITIONS
    )


def _helpful(conn, experiment_id: str) -> dict[str, int]:
    """試験用に全レビューの票数を明示する．欠測を0票とみなさない．"""
    plan = owner.owner_plan(conn, experiment_id)
    page = owner._page_from_snapshot(conn, plan["snapshot_id"])
    return {r["external_id"]: 0 for r in page["reviews"]}


def _spans(conn, experiment_id: str) -> list[str]:
    plan = owner.owner_plan(conn, experiment_id)
    return list(owner._page_from_snapshot(conn, plan["snapshot_id"])["role_text"])


def _owner(
    conn,
    experiment_id: str,
    scene: str,
    answers: dict[str, tuple[str, list[str]]],
    *,
    finish=True,
) -> str:
    code = owner.create_owner_invite(conn, experiment_id)
    session_id = owner.start_owner_session(conn, code)["id"]
    owner.save_conditions(
        conn,
        session_id,
        {"period": "1年以上", "scene": scene, "usage": "弱運転が中心"},
        profile=PROFILE,
    )
    for span_id, (consistency, depends) in answers.items():
        owner.save_reaction(conn, session_id, span_id, consistency, depends)
    if finish:
        owner.confirm_owner_task(conn, session_id)
        owner.save_owner_reflection(
            conn, session_id, {"burden": "2", "expressible": "4", "use": "4"}
        )
    return session_id


# --- 計画と入力 ------------------------------------------------------------


def test_the_plan_needs_options_for_every_condition(conn, material_id):
    with pytest.raises(core_errors.TrialError, match="使用した期間"):
        owner.create_owner_plan(
            conn,
            name="欠け",
            material_id=material_id,
            conditions={**CONDITIONS, "period": []},
        )
    with pytest.raises(core_errors.TrialError, match="照合に使う"):
        owner.create_owner_plan(
            conn,
            name="照合",
            material_id=material_id,
            conditions=CONDITIONS,
            match_on="color",
        )


def test_conditions_come_first_and_assign_groups_in_pairs_within_each_condition(
    conn, owner_exp
):
    code = owner.create_owner_invite(conn, owner_exp)
    first = owner.start_owner_session(conn, code)["id"]
    assert owner.owner_step(conn, first) == "conditions"
    with pytest.raises(core_errors.TrialError, match="いまはこの操作"):
        owner.save_reaction(conn, first, _spans(conn, owner_exp)[0], "consistent", [])
    with pytest.raises(core_errors.TrialError, match="選択肢から"):
        owner.save_conditions(
            conn,
            first,
            {"period": "10年", "scene": "寝室", "usage": "弱運転が中心"},
            profile=PROFILE,
        )
    owner.save_conditions(
        conn,
        first,
        {"period": "1年以上", "scene": "寝室", "usage": "弱運転が中心"},
        profile=PROFILE,
    )
    assert owner.owner_step(conn, first) == "task"
    second = owner.start_owner_session(
        conn, owner.create_owner_invite(conn, owner_exp)
    )["id"]
    owner.save_conditions(
        conn,
        second,
        {"period": "1か月未満", "scene": "寝室", "usage": "強運転が中心"},
        profile=PROFILE,
    )
    groups = {owner.get_owner_session(conn, s)["grp"] for s in (first, second)}
    assert groups == {"display", "reference"}  # 同じ条件の値の2人は別の群に入る
    # 使用条件を直しても群は変わらない
    before = owner.get_owner_session(conn, first)["grp"]
    owner.save_conditions(
        conn,
        first,
        {"period": "1年以上", "scene": "居間", "usage": "弱運転が中心"},
        profile=PROFILE,
    )
    assert owner.get_owner_session(conn, first)["grp"] == before
    counts = owner.group_counts(conn, owner_exp)
    assert counts["寝室"]["display"] == 1 and counts["寝室"]["reference"] == 1


def test_each_sentence_records_consistency_the_condition_types_and_its_own_condition(
    conn, owner_exp
):
    spans = _spans(conn, owner_exp)
    session_id = _owner(conn, owner_exp, "寝室", {}, finish=False)
    owner.save_reaction(conn, session_id, spans[0], "consistent", ["scene", "period"])
    owner.save_reaction(conn, session_id, spans[1], "inconsistent", [])
    owner.set_sentence_condition(
        conn,
        session_id,
        spans[1],
        {"period": "1年以上", "scene": "居間", "usage": "強運転が中心"},
    )
    with pytest.raises(core_errors.TrialError, match="問2だけ"):
        owner.save_reaction(conn, session_id, spans[2], "", ["scene"])
    with pytest.raises(core_errors.TrialError, match="選んだ答え"):
        owner.save_reaction(conn, session_id, spans[2], "maybe", [])
    current = owner.current_reactions(conn, session_id)
    assert (
        current[spans[0]]["depends"] == ["scene", "period"]
        and current[spans[0]]["condition"]["scene"] == "寝室"
    )
    assert (
        current[spans[1]]["condition"]["scene"] == "居間"
        and current[spans[1]]["condition_changed"]
    )
    owner.save_reaction(conn, session_id, spans[0], "", [])  # 取り消す
    assert set(owner.current_reactions(conn, session_id)) == {spans[1]}


def test_only_finished_owners_are_counted(conn, owner_exp):
    spans = _spans(conn, owner_exp)
    _owner(conn, owner_exp, "寝室", {spans[0]: ("consistent", [])}, finish=False)
    assert owner.owner_rows(conn, owner_exp) == []


def test_changing_default_conditions_does_not_relabel_saved_experiences(
    conn, owner_exp
):
    span = _spans(conn, owner_exp)[0]
    sid = _owner(conn, owner_exp, "寝室", {span: ("consistent", [])}, finish=False)
    owner.save_conditions(
        conn,
        sid,
        {"period": "1年以上", "scene": "居間", "usage": "弱運転が中心"},
        profile=PROFILE,
    )
    assert owner.base_condition(conn, sid)["scene"] == "居間"
    assert owner.current_reactions(conn, sid)[span]["condition"]["scene"] == "寝室"


def test_default_changes_also_preserve_reactions_saved_by_the_previous_v7_implementation(
    conn, owner_exp
):
    sid = _owner(conn, owner_exp, "寝室", {}, finish=False)
    span = _spans(conn, owner_exp)[0]
    # 旧版7は反応だけを保存し，文の条件は初期値から読み出していた．
    db.insert(
        conn,
        "owner_reaction",
        {
            "id": "legacy-reaction",
            "session_id": sid,
            "span_id": span,
            "consistency": "consistent",
            "depends": "",
            "created_at": db.now(),
        },
    )
    assert owner.sentence_conditions(conn, sid) == {}
    owner.save_conditions(
        conn,
        sid,
        {"period": "1年以上", "scene": "居間", "usage": "弱運転が中心"},
        profile=PROFILE,
    )
    assert owner.current_reactions(conn, sid)[span]["condition"]["scene"] == "寝室"


def test_invalid_reaction_does_not_partially_save_its_conditions(conn, owner_exp):
    span = _spans(conn, owner_exp)[0]
    sid = _owner(conn, owner_exp, "寝室", {span: ("consistent", [])}, finish=False)
    with pytest.raises(core_errors.TrialError, match="問2"):
        owner.save_reaction(
            conn,
            sid,
            span,
            "inconsistent",
            ["invalid"],
            condition={"period": "1年以上", "scene": "居間", "usage": "強運転が中心"},
        )
    r = owner.current_reactions(conn, sid)[span]
    assert r["consistency"] == "consistent" and r["condition"]["scene"] == "寝室"


def test_group_balance_does_not_depend_on_the_order_invites_were_opened(
    conn, owner_exp, monkeypatch
):
    choices = iter(["display", "reference"])
    monkeypatch.setattr(
        owner.random.SystemRandom, "choice", lambda self, seq: next(choices)
    )
    sessions = [
        owner.start_owner_session(conn, owner.create_owner_invite(conn, owner_exp))[
            "id"
        ]
        for _ in range(4)
    ]
    for i in [2, 0, 1, 3]:
        owner.save_conditions(
            conn,
            sessions[i],
            {"period": "1年以上", "scene": "寝室", "usage": "弱運転が中心"},
            profile=PROFILE,
        )
    counts = owner.group_counts(conn, owner_exp)["寝室"]
    assert counts["display"] == counts["reference"] == 2


def test_usage_questions_are_required_before_assignment_and_exported(conn, material_id):
    exp = owner.create_owner_plan(
        conn,
        name="使用確認",
        material_id=material_id,
        conditions=CONDITIONS,
        usage_questions=[
            {"key": "operation", "text": "電源の入れ方を説明してください"}
        ],
    )
    sid = owner.start_owner_session(conn, owner.create_owner_invite(conn, exp))["id"]
    values = {"period": "1年以上", "scene": "寝室", "usage": "弱運転が中心"}
    with pytest.raises(core_errors.TrialError, match="確認の質問"):
        owner.save_conditions(conn, sid, values, profile=PROFILE)
    assert owner.base_condition(conn, sid) is None
    assert owner.get_owner_session(conn, sid)["grp"] is None
    owner.save_conditions(
        conn,
        sid,
        values,
        usage_responses={"operation": "正面のボタンを押す"},
        profile=PROFILE,
    )
    row = owner.owner_session_rows(conn, exp)[0]
    assert row["usage_answers"] == {"operation": "正面のボタンを押す"}
    assert row["reactions"] == 0 and row["task_sec"] is None and not row["finished"]


# --- 仮説1 ------------------------------------------------------------


def test_h1_finds_a_larger_excess_where_owners_say_it_depends_on_conditions(
    conn, owner_exp
):
    a, b, c = _spans(conn, owner_exp)[:3]
    # 文 a：寝室では一致，居間では異なる．多くが「条件によって異なる」を付ける
    # 文 b：条件によらず意見が分かれる．「条件によって異なる」は付かない
    # 文 c：条件によらず一致する
    for i in range(6):
        _owner(
            conn,
            owner_exp,
            "寝室",
            {
                a: ("consistent", ["scene"]),
                b: ("consistent" if i % 2 else "inconsistent", []),
                c: ("consistent", []),
            },
        )
        _owner(
            conn,
            owner_exp,
            "居間",
            {
                a: ("inconsistent", ["scene"] if i % 3 else []),
                b: ("inconsistent" if i % 2 else "consistent", []),
                c: ("consistent", []),
            },
        )
    result = owner.h1_analysis(conn, owner_exp, bootstrap=200, seed=1)
    per = result["per_span"]
    assert (
        per[a]["within_disagreement"] == 0.0 and per[a]["between_disagreement"] == 1.0
    )
    assert per[b]["excess"] == pytest.approx(
        per[b]["between_disagreement"] - per[b]["within_disagreement"]
    )
    assert per[a]["excess"] > per[b]["excess"]
    assert (
        result["slope"] > 0 and result["ci95"][0] > 0 and result["p_one_sided"] < 0.05
    )


# --- 第二段階 ------------------------------------------------------------


@pytest.fixture
def owners_ready(conn, owner_exp):
    """表示群と基準群に6人ずつ，寝室の使用経験者が文 a に反応した状態."""
    a, b = _spans(conn, owner_exp)[:2]
    sessions = []
    counts = {"display": 0, "reference": 0}
    for _ in range(12):
        sid = _owner(conn, owner_exp, "寝室", {}, finish=False)
        group = owner.get_owner_session(conn, sid)["grp"]
        # 無作為な割付の偶然によって「拮抗」の試験条件が崩れないよう，各群内で交互にする．
        owner.save_reaction(conn, sid, a, "consistent", ["scene"])
        owner.save_reaction(
            conn, sid, b, "inconsistent" if counts[group] % 2 else "consistent", []
        )
        counts[group] += 1
        owner.confirm_owner_task(conn, sid)
        owner.save_owner_reflection(
            conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
        )
        sessions.append(sid)
    return {"a": a, "b": b, "sessions": sessions}


def _situations():
    return [
        {
            "key": "s1",
            "text": "6畳の寝室で，寝るときに使うつもりの人です．",
            "condition": "寝室",
        }
    ]


def test_the_display_is_frozen_from_the_display_group_only(
    conn, owner_exp, owners_ready
):
    helpful = _helpful(conn, owner_exp)
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="第二段階",
        owner_experiment_id=owner_exp,
        situations=_situations(),
        helpful=helpful,
    )
    plan = legacy_owner_judging.judge_plan(conn, exp)
    display = {
        r["session_id"] for r in owner.owner_rows(conn, owner_exp, group="display")
    }
    assert set(plan["settings"]["display_sessions"]) == display and len(display) == 6
    target = next(
        t for t in plan["page"]["targets"] if t["span_id"] == owners_ready["a"]
    )
    assert target["aggregate"]["counts"]["consistent"] == 6
    assert target["aggregate"]["by_condition"] == {
        "寝室": {"consistent": 6, "inconsistent": 0}
    }
    # あとから使用経験者が増えても，固定した表示は変わらない
    _owner(conn, owner_exp, "寝室", {owners_ready["a"]: ("inconsistent", [])})
    assert legacy_owner_judging.judge_plan(conn, exp)["page"] == plan["page"]
    with pytest.raises(core_errors.TrialError, match="condition"):
        legacy_owner_judging.create_judge_plan(
            conn,
            name="誤り",
            owner_experiment_id=owner_exp,
            situations=[{**_situations()[0], "condition": "屋外"}],
        )


def test_each_display_shows_only_its_own_information(conn, owner_exp, owners_ready):
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="表示",
        owner_experiment_id=owner_exp,
        situations=_situations(),
        helpful=_helpful(conn, owner_exp),
    )
    infos = {}
    for display in legacy_owner_judging.DISPLAYS:
        code = legacy_owner_judging.create_judge_invite(
            conn, exp, display=display, situation="s1"
        )
        view = legacy_owner_judging.judge_view(
            conn, legacy_owner_judging.start_judge_session(conn, code)
        )
        infos[display] = next(
            t["info"] for t in view["targets"] if t["span_id"] == owners_ready["a"]
        )
    assert set(infos["D1"]) == {"display", "helpful"}
    assert "counts" in infos["D2"] and "by_condition" not in infos["D2"]
    assert infos["D3"]["by_condition"] == {"寝室": {"consistent": 6, "inconsistent": 0}}
    assert (
        infos["D3"]["counts"] == infos["D2"]["counts"]
    )  # 同じ反応から作り，対応の有無だけが違う


def test_without_helpful_counts_only_d2_and_d3_are_used(conn, owner_exp, owners_ready):
    exp = legacy_owner_judging.create_judge_plan(
        conn, name="D1なし", owner_experiment_id=owner_exp, situations=_situations()
    )
    invites = legacy_owner_judging.create_judge_invites(conn, exp, blocks=2, seed=3)
    assert sorted({i["display"] for i in invites}) == ["D2", "D3"] and len(invites) == 4
    with pytest.raises(core_errors.TrialError, match="使わない表示条件"):
        legacy_owner_judging.create_judge_invite(
            conn, exp, display="D1", situation="s1"
        )


def test_the_reference_comes_from_the_reference_group_with_the_same_condition(
    conn, owner_exp, owners_ready
):
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="基準",
        owner_experiment_id=owner_exp,
        situations=_situations(),
        helpful=_helpful(conn, owner_exp),
    )
    refs = legacy_owner_judging.reference_judgements(conn, exp)
    assert (
        refs[("s1", owners_ready["a"])]["reference"] == "holds"
        and refs[("s1", owners_ready["a"])]["n"] == 6
    )
    assert (
        refs[("s1", owners_ready["b"])]["reference"] is None
    )  # 意見が分かれて基準を定めない

    code = legacy_owner_judging.create_judge_invite(
        conn, exp, display="D3", situation="s1"
    )
    session_id = legacy_owner_judging.start_judge_session(conn, code)["id"]
    assert legacy_owner_judging.judge_step(conn, session_id) == "intro"
    legacy_owner_judging.complete_judge_intro(conn, session_id)
    targets = [
        t["span_id"]
        for t in legacy_owner_judging.judge_view(
            conn, legacy_owner_judging.get_judge_session(conn, session_id)
        )["targets"]
    ]
    with pytest.raises(core_errors.TrialError, match="すべての文"):
        legacy_owner_judging.save_judgements(
            conn, session_id, {targets[0]: ("holds", 4)}
        )
    answers = {
        s: ("holds", 4) if s == owners_ready["a"] else ("unknown", 2) for s in targets
    }
    legacy_owner_judging.save_judgements(conn, session_id, answers)
    assert legacy_owner_judging.judge_step(conn, session_id) == "done"
    rows = {r["span_id"]: r for r in legacy_owner_judging.judge_rows(conn, exp)}
    assert (
        rows[owners_ready["a"]]["agree"] == 1
        and rows[owners_ready["b"]]["agree"] is None
    )
    summary = legacy_owner_judging.judge_summary(conn, exp)
    assert summary["by_display"]["D3"]["agreement"] == 1.0
    assert summary["by_display"]["D3"]["unknown_rate_undetermined"] == 1.0
    assert summary["reference_coverage"]["determined"] >= 1


def test_reference_judgements_are_frozen_even_when_more_owners_finish(
    conn, owner_exp, owners_ready
):
    exp = legacy_owner_judging.create_judge_plan(
        conn,
        name="固定した基準",
        owner_experiment_id=owner_exp,
        situations=_situations(),
    )
    before = legacy_owner_judging.reference_judgements(conn, exp)
    for _ in range(4):
        _owner(conn, owner_exp, "寝室", {owners_ready["a"]: ("inconsistent", [])})
    assert legacy_owner_judging.reference_judgements(conn, exp) == before
    assert len(owner.owner_rows(conn, owner_exp, group="reference")) > len(
        legacy_owner_judging.judge_plan(conn, exp)["settings"]["reference_rows"]
    )


def test_d1_does_not_turn_missing_helpful_votes_into_zero(
    conn, owner_exp, owners_ready
):
    with pytest.raises(core_errors.TrialError, match="票数がない"):
        legacy_owner_judging.create_judge_plan(
            conn,
            name="票欠測",
            owner_experiment_id=owner_exp,
            situations=_situations(),
            helpful={},
        )
    with pytest.raises(core_errors.TrialError, match="0以上の整数"):
        legacy_owner_judging.create_judge_plan(
            conn,
            name="負の票",
            owner_experiment_id=owner_exp,
            situations=_situations(),
            helpful={k: -1 for k in _helpful(conn, owner_exp)},
        )
