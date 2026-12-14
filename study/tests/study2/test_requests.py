"""研究2：言及を対象にした反応，依頼の作成と確認，使用経験者の回答.

言及と条件の語彙の取り込み，言及の強調の区切り，「どの場合について」と「どんな情報を」，
依頼の候補と確認，方式ごとの依頼の作り方，使用経験者の回答の画面と書き出しを確かめる．
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from support.common import caller_for

from review_study.core import errors as core_errors
from review_study.demo import setup as demo
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.llm import requests
from review_study.materials import targets
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app


@pytest.fixture
def plan(conn):
    return study2_planning.plan(conn, demo.setup(conn)["experiment_id"])


def _session(conn, plan, method: str, first_slot: int = 0) -> str:
    code = study2_invitations.create_invite(
        conn, plan["experiment"]["id"], method=method, first_slot=first_slot
    )
    session_id = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, session_id)
    return session_id


def _view(conn, session_id: str, phase: int = 1) -> dict:
    return study2_pages.page(
        conn, study2_invitations.get_session(conn, session_id), phase
    )


def _mention(conn, session_id: str, phrase: str) -> str:
    return next(
        mid
        for mid, m in _view(conn, session_id)["mentions"].items()
        if phrase in m["target_text"]
    )


def _span(conn, session_id: str, phrase: str) -> str:
    return next(
        sid
        for sid, t in _view(conn, session_id)["sentence_text"].items()
        if phrase in t
    )


# --- 言及と語彙 -------------------------------------------------------------


def test_mentions_are_quoted_from_one_review_and_must_not_overlap_within_a_topic(
    conn, plan
):
    material_id = plan["slots"][0]["material_id"]
    base = {"material_id": material_id}
    with pytest.raises(core_errors.TrialError, match="本文にない"):
        targets.import_mentions(
            conn,
            {
                **base,
                "mentions": [
                    {
                        "key": "x1",
                        "topic": "音",
                        "review": "レビュー2",
                        "target": ["存在しない引用"],
                    }
                ],
            },
        )
    with pytest.raises(core_errors.TrialError, match="複数ある"):
        targets.import_mentions(
            conn,
            {
                **base,
                "mentions": [
                    {
                        "key": "x2",
                        "topic": "音",
                        "review": "レビュー2",
                        "target": ["音"],
                    }
                ],
            },
        )
    overlap = [
        {
            "key": "x3",
            "topic": "音",
            "review": "レビュー2",
            "target": ["静かにはなりません"],
        },
        {
            "key": "x4",
            "topic": "音",
            "review": "レビュー2",
            "target": ["かのどちらかで，静かには"],
        },
    ]
    with pytest.raises(core_errors.TrialError, match="重なっている"):
        targets.import_mentions(conn, {**base, "mentions": overlap})
    other_topic = [overlap[0], {**overlap[1], "topic": "音量の調整"}]
    assert len(targets.import_mentions(conn, {**base, "mentions": other_topic})) == 2


def test_the_vocab_needs_the_owner_fields(conn, plan):
    material_id = plan["slots"][0]["material_id"]
    with pytest.raises(core_errors.TrialError, match="選択肢が要る"):
        targets.import_vocab(
            conn,
            {
                "material_id": material_id,
                "vocab": {"scene": ["寝室"], "usage": [], "period": ["1年以上"]},
            },
        )
    with pytest.raises(core_errors.TrialError, match="語彙にない欄"):
        targets.import_vocab(
            conn, {"material_id": material_id, "vocab": {"color": ["白"]}}
        )


def test_choosing_a_topic_highlights_its_mentions_with_their_context(conn, plan):
    session_id = _session(conn, plan, "role")
    trial.set_mention_topic(conn, session_id, 1, "モーターの音")
    view = _view(conn, session_id)
    pieces = study2_pages.mention_pieces(
        view, trial.active_mention_topic(conn, session_id, 1)
    )
    review3 = next(
        r for r in view["reviews"] if "モーターのうなりが聞こえる" in r["text"]
    )
    kinds = [p["kind"] for p in pieces[review3["id"]]]
    assert "target" in kinds and "context" in kinds
    assert "".join(p["text"] for p in pieces[review3["id"]]) == review3["text"]
    with pytest.raises(core_errors.TrialError, match="ないトピック"):
        trial.set_mention_topic(conn, session_id, 1, "色")


def test_mention_topics_must_match_the_digest_features_so_one_set_of_buttons_serves_both(
    conn, plan
):
    material_id = plan["slots"][0]["material_id"]
    targets.import_mentions(
        conn,
        {
            "material_id": material_id,
            "mentions": [
                {
                    "key": "x9",
                    "topic": "見た目",
                    "review": "レビュー2",
                    "target": ["とても単純なサウンドマシンで"],
                }
            ],
        },
    )
    slots = [
        study2_scenarios.SlotSpec(s["material_id"], s["item_set_id"], s["scenario_id"])
        for s in plan["slots"]
    ]
    with pytest.raises(core_errors.TrialError, match="要約にないトピック: 見た目"):
        study2_planning.create_plan(
            conn, name="トピックの不一致", slots=slots, ui={"target_unit": "mention"}
        )


# --- 立場別の反応と依頼の確認 ---------------------------------------------------------


def test_want_more_detail_on_a_mention_makes_candidates_to_confirm(conn, plan):
    session_id = _session(conn, plan, "role")
    mention = _mention(conn, session_id, "モーターのうなりが聞こえる")
    record_id = trial.set_buyer_detail(
        conn,
        session_id,
        1,
        mention,
        [],
        cases={"scene": "寝室（大人）"},
        forms=["result"],
    )
    request = trial.requests_of(conn, session_id, 1)[record_id]
    assert request["origin"] == "pending" and request["inference"] == "template"
    assert request["candidates"][0]["text"].startswith("寝室（大人）のとき，")
    assert request["candidates"][0]["options"] == requests.YES_NO_OPTIONS
    # 元のレビューの文脈（音量を最大）は，知りたい場合として候補に入れない
    assert all("最大" not in c["text"] for c in request["candidates"])
    trial.confirm_request(conn, session_id, 1, record_id, 0)
    assert trial.requests_of(conn, session_id, 1)[record_id]["origin"] == "confirmed"
    with pytest.raises(core_errors.TrialError, match="短く書いて"):
        trial.confirm_request(conn, session_id, 1, record_id, -1, "")
    trial.confirm_request(
        conn, session_id, 1, record_id, -1, "寝室で寝ているとき，うなりで目が覚めないか"
    )
    final = trial.requests_of(conn, session_id, 1)[record_id]
    assert final["origin"] == "own_text" and final["text"].startswith(
        "寝室で寝ているとき"
    )


def test_the_lightest_reaction_works_and_unconfirmed_requests_are_not_sent(conn, plan):
    session_id = _session(conn, plan, "role")
    mention = _mention(conn, session_id, "ファンがカタカタ鳴る")
    record_id = trial.set_buyer_detail(conn, session_id, 1, mention, [])
    request = trial.requests_of(conn, session_id, 1)[record_id]
    assert request["candidates"][0]["text"].endswith("について，もっと詳しく知りたい")
    assert len(request["candidates"]) == 3
    trial.set_buyer_used(
        conn,
        session_id,
        1,
        _mention(conn, session_id, "上の階の住人の大きな足音"),
        True,
    )
    trial.confirm_task(conn, session_id, 1)
    final = trial.requests_of(conn, session_id, 1)[record_id]
    assert (
        final["origin"] == "pending" and final["text"] == ""
    )  # 確認なしに先頭の候補を送らない（D65）
    assert (
        legacy_trial_analysis.session_metrics(conn, session_id)["control_affirmed"]
        == 1.0
    )


def test_cases_must_come_from_the_vocab_and_lack_types_are_not_used_in_this_plan(
    conn, plan
):
    session_id = _session(conn, plan, "role")
    mention = _mention(conn, session_id, "ファンがカタカタ鳴る")
    with pytest.raises(core_errors.TrialError, match="選択肢から"):
        trial.set_buyer_detail(
            conn, session_id, 1, mention, [], cases={"scene": "屋外"}
        )
    with pytest.raises(core_errors.TrialError, match="使わない"):
        trial.set_buyer_detail(conn, session_id, 1, mention, ["scene"])
    with pytest.raises(core_errors.TrialError, match="言及ではない"):
        trial.set_buyer_used(
            conn, session_id, 1, _span(conn, session_id, "カタカタ"), True
        )


def test_each_method_makes_its_requests_in_its_own_way(conn, plan):
    role = _session(conn, plan, "role")
    item = _view(conn, role)["topics"][0]["items"][0]
    trial.set_item(conn, role, 1, item["id"], True)
    trial.add_free_text(conn, role, 1, "タイマーで切れるか", topic="モーターの音")
    origins = {
        r["origin"]: r["text"] for r in trial.requests_of(conn, role, 1).values()
    }
    assert origins["confirmed"] in (
        item["text"],
        "モーターの音について：タイマーで切れるか",
    )
    assert len(trial.requests_of(conn, role, 1)) == 2

    generic = _session(conn, plan, "reactions")
    trial.set_reaction(
        conn, generic, 1, _span(conn, generic, "カタカタ鳴る"), "want_detail"
    )
    trial.set_reaction(conn, generic, 1, _span(conn, generic, "上の階の住人"), "clear")
    (request,) = trial.requests_of(conn, generic, 1).values()
    assert request["origin"] == "inferred" and request["text"].endswith(
        "について，もっと詳しく知りたい"
    )
    assert (
        "（モーターの音）" in request["text"]
    )  # 推定には，言及への反応と同じ注釈のトピックを渡す

    free = _session(conn, plan, "free_text")
    trial.add_free_text(conn, free, 1, "タイマーはありますか")
    assert {r["origin"] for r in trial.requests_of(conn, free, 1).values()} == {
        "written"
    }
    with pytest.raises(
        core_errors.TrialError, match="使えない"
    ):  # 本実験の自由記述は商品への質問だけ
        trial.add_comment(
            conn,
            free,
            1,
            _span(conn, free, "カタカタ鳴る"),
            "何か月くらいで鳴りましたか",
        )

    comments = _session(conn, plan, "comments")  # 予備調査だけで試す方式
    trial.add_comment(
        conn,
        comments,
        1,
        _span(conn, comments, "カタカタ鳴る"),
        "何か月くらいで鳴りましたか",
    )
    assert {r["origin"] for r in trial.requests_of(conn, comments, 1).values()} == {
        "written"
    }


def test_model_candidates_drop_conditions_that_were_not_asked_and_fall_back_when_unusable(
    conn, settings
):
    vocab = {"scene": ["寝室", "居間"], "usage": [], "period": [], "person": []}
    spec = {
        "kind": "detail",
        "target_text": "音は気になりません",
        "context_text": "居間で強運転",
        "cases": {"scene": "寝室"},
        "forms": [],
    }
    good = json.dumps(
        {
            "candidates": [
                {
                    "text": "寝室で寝ているとき，音が気になるか",
                    "options": ["気にならない", "気になる"],
                },
                {"text": "居間で使ったとき，音が気になるか", "options": []},
            ]
        },
        ensure_ascii=False,
    )
    caller = caller_for(conn, settings, [good])
    candidates, method, run_id = requests.candidates_for(
        spec, "model", caller=caller, vocab=vocab
    )
    assert method == "model" and run_id
    assert [c["text"] for c in candidates] == ["寝室で寝ているとき，音が気になるか"]
    broken = caller_for(conn, settings, ["{}"], model="broken")
    fallback, used, _ = requests.candidates_for(
        spec, "model", caller=broken, vocab=vocab
    )
    assert fallback == requests.template_candidates(spec)
    assert used.startswith(
        "fallback:"
    )  # 規則の候補に切り替えたことを，実際に使った方式として残す


# --- 使用経験者の回答 ---------------------------------------------------------


def _requests_ready(conn, plan) -> dict[str, str]:
    role = _session(conn, plan, "role")
    mention = _mention(conn, role, "モーターのうなりが聞こえる")
    record = trial.set_buyer_detail(
        conn, role, 1, mention, [], cases={"scene": "寝室（大人）"}, forms=["result"]
    )
    trial.confirm_request(conn, role, 1, record, 0)
    trial.confirm_task(conn, role, 1)
    free = _session(conn, plan, "free_text")
    trial.add_free_text(conn, free, 1, "タイマーはありますか")
    trial.confirm_task(conn, free, 1)
    generic = _session(conn, plan, "reactions")
    trial.set_reaction(
        conn, generic, 1, _span(conn, generic, "上の階の住人"), "want_detail"
    )
    trial.confirm_task(conn, generic, 1)
    other_product = _session(conn, plan, "free_text", first_slot=1)
    trial.add_free_text(conn, other_product, 1, "充電は何回もちますか")
    trial.confirm_task(conn, other_product, 1)
    return {"role": role, "free": free, "generic": generic}


def test_owners_answer_requests_of_their_product_without_seeing_the_method(conn, plan):
    _requests_ready(conn, plan)
    code = answer.create_answer_invite(conn, plan["experiment"]["id"], slot_ord=0)
    session_id = answer.start_answer_session(conn, code)["id"]
    assert answer.answer_step(conn, session_id) == "conditions"
    with pytest.raises(core_errors.TrialError, match="選択肢から"):
        answer.save_conditions(
            conn,
            session_id,
            {"scene": "屋外", "usage": "音を大きめにしている", "period": "1年以上"},
        )
    answer.save_conditions(
        conn,
        session_id,
        {"scene": "寝室（大人）", "usage": "音を大きめにしている", "period": "1年以上"},
    )
    items = answer.queue(conn, session_id)
    assert (
        len(items) == 3 and len({i["method"] for i in items[:3]}) == 3
    )  # 方式ごとに順に並ぶ
    assert all("充電" not in i["text"] for i in items)  # ほかの商品の依頼は来ない

    role_item = next(i for i in items if i["method"] == "role")
    view = answer.request_view(
        conn, role_item, answer.get_answer_session(conn, session_id)
    )
    assert "method" not in {k for k in view if k == "method"}
    assert {p["kind"] for p in view["pieces"]} >= {"target", "context"}
    assert view["options"] == requests.YES_NO_OPTIONS
    assert (
        "people" not in view and "matched" not in view
    )  # 本実験では人数と条件の呼びかけを示さない

    with pytest.raises(core_errors.TrialError, match="答えを選ぶか"):
        answer.save_answer(conn, session_id, role_item["id"], gate="can")
    with pytest.raises(core_errors.TrialError, match="選択肢から"):
        answer.save_answer(
            conn, session_id, role_item["id"], gate="can", choice="たぶん"
        )
    answer.mark_shown(conn, session_id, role_item["id"])
    answer.save_answer(
        conn,
        session_id,
        role_item["id"],
        gate="can",
        choice="そう言える",
        text="寝室では気になりません",
    )
    rest = answer.queue(conn, session_id)
    assert len(rest) == 2
    for item in rest:
        answer.save_answer(conn, session_id, item["id"], gate="unknown")
    assert answer.answer_step(conn, session_id) == "finish"
    rows = answer.answer_rows(conn, plan["experiment"]["id"])
    assert {r["method"] for r in rows} == {"role", "free_text", "reactions"}
    role_row = next(r for r in rows if r["method"] == "role")
    assert role_row["choice"] == "そう言える" and role_row[
        "owner_conditions"
    ].startswith("scene=寝室（大人）")
    assert role_row["seconds"] is not None
    request_rows = answer.request_rows(conn, plan["experiment"]["id"])
    assert {r["origin"] for r in request_rows} == {"confirmed", "written", "inferred"}
    assert (
        next(r for r in request_rows if r["method"] == "role")["cases"]
        == "scene=寝室（大人）"
    )


def test_the_assignment_is_fixed_balanced_and_keeps_one_topic_to_one_method_per_owner(
    conn, plan
):
    role = _session(conn, plan, "role")
    record = trial.set_buyer_detail(
        conn, role, 1, _mention(conn, role, "モーターのうなりが聞こえる"), []
    )
    trial.confirm_request(conn, role, 1, record, 0)
    trial.confirm_task(conn, role, 1)
    generic = _session(conn, plan, "reactions")  # 同じトピック（モーターの音）の文
    trial.set_reaction(
        conn, generic, 1, _span(conn, generic, "カタカタ鳴る"), "want_detail"
    )
    trial.confirm_task(conn, generic, 1)
    free = _session(conn, plan, "free_text")
    trial.add_free_text(conn, free, 1, "タイマーはありますか")
    trial.confirm_task(conn, free, 1)

    code = answer.create_answer_invite(
        conn, plan["experiment"]["id"], slot_ord=0, reusable=False
    )
    first = answer.start_answer_session(conn, code)["id"]
    owner = {
        "scene": "寝室（大人）",
        "usage": "音を大きめにしている",
        "period": "1年以上",
    }
    answer.save_conditions(conn, first, owner)
    order = [r["id"] for r in answer.queue(conn, first)]
    methods = {r["method"] for r in answer.queue(conn, first)}
    assert (
        len(order) == 2
        and "free_text" in methods
        and not {"role", "reactions"} <= methods
    )
    assert [r["id"] for r in answer.queue(conn, first)] == order  # 何度求めても同じ順
    answer.save_answer(conn, first, order[0], gate="unknown")
    assert [r["id"] for r in answer.queue(conn, first)] == order[
        1:
    ]  # 回答済みを除くだけ

    code2 = answer.create_answer_invite(conn, plan["experiment"]["id"], slot_ord=0)
    second = answer.start_answer_session(conn, code2)["id"]
    rest = answer.queue(conn, second)
    assert (
        len(rest) == 1 and rest[0]["method"] in {"role", "reactions"} - methods
    )  # 一つの依頼に一人
    keys = {
        r["topic_key"] for r in conn.execute("SELECT topic_key FROM answer_assignment")
    }
    assert "モーターの音" in keys and "" in keys  # 商品への質問はトピックを持たない


def test_each_review_offers_its_own_topics_and_highlights_only_that_review(
    settings, conn, plan
):
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": "demo-role"})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    session_id = client.cookies.get("tsid")
    view = _view(conn, session_id)
    topics = study2_pages.review_topics(view)
    review = next(
        r for r in view["reviews"] if "モーターの音" in topics.get(r["id"], [])
    )
    page = client.get("/p/task/1").text
    assert (
        f'id="rtopic-{review["id"]}-1"' in page
    )  # 絞り込まずに見ていても，レビューごとにトピックを選べる
    assert 'class="mention-mark' not in page  # 何も選ばなければ強調しない
    page = client.post(
        "/p/task/1/review-topic", data={"review": review["id"], "topic": "モーターの音"}
    ).text
    marked = {
        m["document_id"]
        for m in view["mentions"].values()
        if m["id"] in page and m["topic"] == "モーターの音"
    }
    assert marked == {review["id"]}  # 選んだレビューだけを強調する
    with pytest.raises(core_errors.TrialError, match="言及のないトピック"):
        trial.set_review_topic(
            conn,
            session_id,
            1,
            review["id"],
            "旅行・持ち運び"
            if "旅行・持ち運び" not in topics[review["id"]]
            else "電池",
        )
    feature = next(f for f in view["digest"]["features"] if f["name"] == "モーターの音")
    client.post("/p/task/1/feature", data={"feature": feature["key"]})
    assert (
        trial.active_review_topics(conn, session_id, 1) == {}
    )  # 特徴を選ぶとレビューごとの選択は解除する


# --- 画面 ----------------------------------------------------------------


def test_the_role_page_lets_a_buyer_pick_a_topic_react_and_confirm_without_javascript(
    settings, conn, plan
):
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": "demo-role"})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    session_id = client.cookies.get("tsid")
    page = client.get("/p/task/1").text
    assert (
        'id="mtopic-' not in page and "「お客様のご意見」のトピックでも選べる" in page
    )  # トピックのボタンは特徴のボタンと一つにする
    feature = next(
        f
        for f in _view(conn, session_id)["digest"]["features"]
        if f["name"] == "モーターの音"
    )
    page = client.post("/p/task/1/feature", data={"feature": feature["key"]}).text
    mention = _mention(conn, session_id, "モーターのうなりが聞こえる")
    assert f'id="m-{mention}"' in page and 'class="ctx"' in page
    assert (
        f'id="used-{mention}"' in page and f'id="detail-{mention}"' in page
    )  # 二つの反応はすぐに押せる
    page = client.post(
        "/p/task/1/buyer-detail", data={"target": mention}
    ).text  # 最も軽い操作
    assert (
        "この商品を使った人への質問" in page
        and "知りたいことを書き添える" in page
        and 'class="card-optional"' in page
    )
    # 使用条件の選択肢は出さず，どんな場合について何を知りたいかを任意で書き添える（修士論文の表4）
    assert f'id="note-{mention}"' in page and f'id="case-{mention}-scene"' not in page
    page = client.post(
        "/p/task/1/buyer-detail",
        data={"target": mention, "note": "寝室で寝るときに，うなりが気になるか"},
    ).text
    assert (
        "この商品を使った人への質問" in page
        and 'title="選んで「これにする」を押さないと，この商品を使った人には送られません">未確認'
        in page
    )
    assert "寝室で寝るときに，うなりが気になるか</textarea>" in page
    candidates = next(iter(trial.requests_of(conn, session_id, 1).values()))[
        "candidates"
    ]
    assert not any(c["text"].startswith("寝室（大人）") for c in candidates)
    record_id = next(iter(trial.requests_of(conn, session_id, 1)))
    page = client.post(
        "/p/task/1/request", data={"record_id": record_id, "choice": "0"}
    ).text
    assert "この商品を使った人への質問" in page and "未確認" not in page
    page = client.post(
        "/p/task/1/free-text",
        data={"text": "タイマーで切れるか", "topic": "モーターの音"},
    ).text
    assert (
        '<p class="excerpt">タイマーで切れるか</p>' in page
        and '<span class="tag ">モーターの音</span>' in page
    )


def test_an_owner_answers_through_the_answer_pages(settings, conn, plan):
    _requests_ready(conn, plan)
    client = TestClient(create_app(settings))
    page = client.post("/a", data={"code": "demo-answer"}).text
    assert "ふだんの使い方" in page
    page = client.post(
        "/a/conditions",
        data={
            "scene": "寝室（大人）",
            "usage": "音を大きめにしている",
            "period": "1年以上",
        },
    ).text
    assert (
        "この画面ですること" in page and 'id="outcome-answer"' not in page
    )  # 作業の前に指示を示す
    page = client.post("/a/brief").text
    assert 'id="outcome-answer"' in page and "残り 3 件" in page
    assert (
        "回答できない" in page and "回答しない" in page
    )  # 回答と別に，回答できない・回答しないを選べる
    session_id = client.cookies.get("asid")
    outcomes = ["answer", "cannot", "decline"]
    for outcome in outcomes:
        current = answer.queue(conn, session_id)[0]
        data = {"request_id": current["id"], "outcome": outcome}
        if outcome == "answer":
            data |= (
                {"choice": current["options"][0]}
                if current["options"]
                else {"text": "分かりません"}
            )
        page = client.post("/a/answer", data=data).text
    assert "質問は以上です" in page
    assert "入力は以上です" in client.post("/a/finish").text
    csv_text = (
        TestClient(create_app(settings))
        .get(f"/research/experiments/{plan['experiment']['id']}/answers.csv")
        .text
    )
    assert "gate" in csv_text and "role" in csv_text
    assert {"answered", "cannot_answer", "declined"} <= set(
        csv_text.replace("\n", ",").split(",")
    )


# --- 書かれていない事柄の入口 ---------------------------------------------------------


def test_topics_without_review_mentions_take_a_want_reaction_with_generated_candidates(
    conn, plan
):
    """トピックを起点にしても，記述を起点にした場合と同じ生成の道具で候補を作る（S10.5，C2）.

    デモの計画は規則による生成（template）なので，記述を指さずにトピックについて尋ねる候補になる．
    """
    session_id = _session(conn, plan, "role")
    view = _view(conn, session_id)
    assert view["unwritten_topics"] == ["手入れ"]
    trial.set_unwritten_topic(conn, session_id, 1, "手入れ")
    assert trial.active_unwritten_topic(conn, session_id, 1) == "手入れ"
    record_id = trial.set_topic_want(conn, session_id, 1, "手入れ", True)
    request = trial.requests_of(conn, session_id, 1)[record_id]
    assert request["origin"] == "pending" and request["inference"] == "template"
    texts = [c["text"] for c in request["candidates"]]
    assert texts and all("手入れ" in t and "この記述" not in t for t in texts)
    trial.confirm_request(conn, session_id, 1, record_id, 0)
    assert trial.requests_of(conn, session_id, 1)[record_id]["text"] == texts[0]
    # 言及のあるトピック（特徴）にも同じ入口がある．特徴を選ぶと，記述のないトピックの選択は閉じる
    feature = view["digest"]["features"][0]
    trial.set_feature(conn, session_id, 1, feature["key"])
    assert trial.active_unwritten_topic(conn, session_id, 1) == ""
    assert trial.set_topic_want(conn, session_id, 1, feature["name"], True)
    trial.set_topic_want(conn, session_id, 1, "手入れ", False)
    kinds = [
        r["detail"].get("topic")
        for r in trial.current_records(conn, session_id, 1)
        if r["kind"] == "topic"
    ]
    assert kinds == [feature["name"]]
    with pytest.raises(core_errors.TrialError, match="ないトピック"):
        trial.set_topic_want(conn, session_id, 1, "色", True)


def test_the_entry_for_unwritten_things_sits_above_the_reviews_in_role_and_free_text(
    settings, conn, plan
):
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": "demo-role"})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    page = client.get("/p/task/1").text
    assert page.index('id="unwritten"') < page.index('class="review"')
    assert "レビューに記述なし" in page and 'id="utopic-other"' in page
    page = client.post("/p/task/1/unwritten-topic", data={"topic": "手入れ"}).text
    assert (
        "「手入れ」に触れたレビューは見つかりませんでした" in page
        and 'id="want-unwritten"' in page
    )
    page = client.post("/p/task/1/topic-want", data={"topic": "手入れ", "on": 1}).text
    assert (
        "この商品を使った人への質問" in page and "既定" not in page
    )  # 候補に既定を設けない（D65）
    page = client.post(
        "/p/task/1/unwritten-topic", data={"topic": study2_design.OTHER_TOPIC}
    ).text
    page = client.post(
        "/p/task/1/free-text", data={"text": "タイマーで切れるか", "back": "unwritten"}
    ).text
    assert "タイマーで切れるか" in page

    free = TestClient(create_app(settings))
    free.post("/p", data={"code": "demo-free"})
    free.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    page = free.post("/p/task/1/brief").text
    assert page.index('id="free-text"') < page.index('class="review"')


def test_plans_cannot_skip_the_confirmation(conn):
    """送る質問は本人が確認して決めるので，確認を省く計画は作れない（D65）."""
    with pytest.raises(core_errors.TrialError, match="確認は省けない"):
        study2_planning.create_plan(
            conn, name="確認なし", slots=[], ui={"confirm": False}
        )
