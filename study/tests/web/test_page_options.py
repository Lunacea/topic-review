"""商品ページの共通の土台と，予備調査で決める見せ方，事後の質問紙，参照判定.

- レビューの要約と特徴のボタンが，どの方式の商品ページにも同じように出ること
- 特徴のボタンで絞り込んでも，記録の対象は変わらないこと
- トピックの見せ方と既存の記述の表示を，計画ごとに切り替えられること
- 振り返りでは記録ごとに理由を必須にし，使い道は後半の記録だけで尋ねること
- 参照判定の画面では自動判定を見せず，その判断から判定の精度を求められること
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from support.common import caller_for

from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core.ids import random_id
from review_study.demo import setup as demo
from review_study.legacy import analysis, reference
from review_study.legacy import trial_analysis as legacy_trial_analysis
from review_study.llm import prompts
from review_study.materials import digest
from review_study.materials.ingest import base_corpus, corpus_revision
from review_study.studies.study2 import design as study2_design
from review_study.studies.study2 import invitations as study2_invitations
from review_study.studies.study2 import pages as study2_pages
from review_study.studies.study2 import planning as study2_planning
from review_study.studies.study2 import scenarios as study2_scenarios
from review_study.studies.study2 import tasks as trial
from review_study.web.app import create_app


@pytest.fixture
def demo_plan(conn):
    return study2_planning.plan(conn, demo.setup(conn)["experiment_id"])


def _slots(plan, *, with_digest: bool = True) -> list[study2_scenarios.SlotSpec]:
    return [
        study2_scenarios.SlotSpec(
            s["material_id"],
            s["item_set_id"],
            s["scenario_id"],
            s["digest_id"] if with_digest else None,
        )
        for s in plan["slots"]
    ]


def _session(conn, experiment_id: str, method: str) -> str:
    code = study2_invitations.create_invite(
        conn, experiment_id, method=method, first_slot=0
    )
    session_id = study2_invitations.start_session(conn, code)["id"]
    trial.complete_intro(conn, session_id)
    return session_id


def _assess_all(conn, plan) -> None:
    """公開した質問項目すべてに，最初のレビューの文を根拠とする自動判定を付ける."""
    for slot in plan["slots"]:
        span = digest.review_spans(conn, slot["material_id"])[0]
        corpus = base_corpus(slot["material_id"])
        for item in conn.execute(
            "SELECT id FROM item WHERE item_set_id = ?", (slot["item_set_id"],)
        ):
            with db.transaction(conn):
                db.insert(
                    conn,
                    "assessment",
                    {
                        "id": random_id("asm"),
                        "item_id": item["id"],
                        "corpus_key": corpus,
                        "corpus_revision": corpus_revision(conn, corpus),
                        "status": "partial",
                        "evidence": db.jdump(
                            [{"span_id": span["id"], "element": "e1"}]
                        ),
                        "created_at": db.now(),
                    },
                )


# --- 要約と特徴のボタン ---------------------------------------------------------


def test_the_same_digest_is_shown_for_every_method(conn, demo_plan):
    experiment_id = demo_plan["experiment"]["id"]
    digests = set()
    for method in study2_design.DEFAULT_METHODS:
        view = study2_pages.page(
            conn,
            study2_invitations.get_session(conn, _session(conn, experiment_id, method)),
            1,
        )
        assert view["digest"]["features"]
        digests.add(json.dumps(view["digest"], ensure_ascii=False, sort_keys=True))
    assert len(digests) == 1


def test_a_feature_button_narrows_the_reviews_but_not_what_can_be_recorded(
    conn, demo_plan
):
    session_id = _session(conn, demo_plan["experiment"]["id"], "role")
    session = study2_invitations.get_session(conn, session_id)
    view = study2_pages.page(conn, session, 1)
    feature = view["digest"]["features"][0]
    trial.set_feature(conn, session_id, 1, feature["key"])
    assert trial.active_feature(conn, session_id, 1) == feature["key"]
    shown = study2_pages.apply_feature(view, feature["key"])
    assert 0 < len(shown["reviews"]) < len(view["reviews"])
    # 言及のある計画では，特徴を言及のトピックとして扱い，その言及の範囲に重なる文を強調する
    mention_docs = {view["mentions"][m]["document_id"] for m in feature["mention_ids"]}
    assert (
        feature["mention_ids"] and {r["id"] for r in shown["reviews"]} == mention_docs
    )
    assert shown["topic"] == feature["name"] and shown["highlight"]
    assert study2_pages.page(conn, session, 1)["topics"] == view["topics"]

    trial.set_feature(conn, session_id, 1, "")
    assert trial.active_feature(conn, session_id, 1) == ""
    with pytest.raises(core_errors.TrialError, match="ないトピック"):
        trial.set_feature(conn, session_id, 1, "f99")


def test_a_plan_can_leave_out_the_digest(conn, demo_plan):
    experiment_id = study2_planning.create_plan(
        conn, name="要約なし", slots=_slots(demo_plan), ui={"show_digest": False}
    )
    view = study2_pages.page(
        conn,
        study2_invitations.get_session(conn, _session(conn, experiment_id, "role")),
        1,
    )
    assert view["digest"] is None
    assert study2_planning.plan(conn, experiment_id)["slots"][0]["digest_id"] is None


def test_a_plan_that_shows_a_digest_needs_one_for_each_product(
    conn, demo_plan, monkeypatch
):
    monkeypatch.setattr(digest, "latest", lambda conn, material_id: None)
    with pytest.raises(core_errors.TrialError, match="要約がない"):
        study2_planning.create_plan(
            conn, name="要約が足りない", slots=_slots(demo_plan, with_digest=False)
        )


def test_a_hand_written_digest_points_to_sentences_by_quote(conn, demo_plan):
    material_id = demo_plan["slots"][0]["material_id"]
    span = digest.review_spans(conn, material_id)[2]
    data = {
        "summary": "試験のために書いた要約です．二つめの文です．",
        "features": [
            {
                "name": "試験の特徴",
                "sentiment": "mixed",
                "summary": "引用で根拠を示した特徴です．",
                "evidence": [{"review": span["review"], "quote": span["text"][:8]}],
            }
        ],
    }
    loaded = digest.load(conn, digest.import_digest(conn, material_id, data))
    assert loaded["origin"] == "manual"
    assert loaded["features"][0]["span_ids"] == [span["id"]]
    assert (
        digest.latest(conn, material_id) == loaded["id"]
    )  # 研究者が直したものを優先する
    data["features"][0]["evidence"] = [
        {"review": span["review"], "quote": "どこにもない文"}
    ]
    with pytest.raises(digest.DigestError):
        digest.import_digest(conn, material_id, data)


def test_a_generated_digest_drops_features_without_real_evidence(
    conn, settings, demo_plan
):
    material_id = demo_plan["slots"][0]["material_id"]
    response = json.dumps(
        {
            "summary": "多くのレビューで，雑音をよく消すと評価されています．",
            "features": [
                {
                    "name": "雑音",
                    "sentiment": "positive",
                    "summary": "よく消すという声です．",
                    "evidence": ["S1", "S2"],
                },
                {
                    "name": "架空",
                    "sentiment": "negative",
                    "summary": "根拠のない特徴です．",
                    "evidence": ["S999"],
                },
            ],
        },
        ensure_ascii=False,
    )
    loaded = digest.load(
        conn, digest.generate(conn, caller_for(conn, settings, [response]), material_id)
    )
    assert [f["name"] for f in loaded["features"]] == ["雑音"]
    assert (
        loaded["origin"] == "model"
        and loaded["prompt_version"] == prompts.DIGEST_VERSION
    )
    assert "架空" in loaded["note"]


# --- 予備調査で決める見せ方 ------------------------------------------------------


def test_the_default_screen_uses_the_accordion_and_hides_existing_statements(demo_plan):
    assert study2_design.normalize_ui({}) == {
        "topic_layout": "accordion",
        "show_digest": True,
        "show_existing": False,
        "target_unit": "sentence",
        "detail_fields": "lack_types",
        "confirm": True,
        "inference": "template",
        "design": "between",
        "on_failure": "fail",
        "frame_link": "attribute",
        "agreement_display": False,
        "candidates": 3,
        "attempts": 1,
        "answer_max": 8,
    }
    assert demo_plan["ui"] == study2_design.normalize_ui(demo.DEMO_UI)
    # 回答枠の抽出数は使わない設定：以前の計画に残る値は読むときに捨てる（D84）
    assert study2_design.normalize_ui(
        {"frame_per_kind": 2}
    ) == study2_design.normalize_ui({})
    with pytest.raises(core_errors.TrialError):
        study2_design.normalize_ui({"topic_layout": "tabs"})
    with pytest.raises(core_errors.TrialError):
        study2_design.normalize_ui({"unknown": True})


def test_existing_statements_need_an_automatic_judgement_for_every_item(
    conn, demo_plan
):
    with pytest.raises(core_errors.TrialError, match="判定のない質問項目"):
        study2_planning.create_plan(
            conn, name="判定なし", slots=_slots(demo_plan), ui={"show_existing": True}
        )
    _assess_all(conn, demo_plan)
    experiment_id = study2_planning.create_plan(
        conn, name="既存の記述あり", slots=_slots(demo_plan), ui={"show_existing": True}
    )
    view = study2_pages.page(
        conn,
        study2_invitations.get_session(conn, _session(conn, experiment_id, "role")),
        1,
    )
    existing = next(iter(view["existing"].values()))
    assert (
        existing["status"] == "partial" and existing["quotes"][0]["source"] == "review"
    )


def test_only_known_screen_operations_are_logged(conn, demo_plan):
    session_id = _session(conn, demo_plan["experiment"]["id"], "role")
    trial.log_ui_event(conn, session_id, 1, "topic_open", "asp_x")
    with pytest.raises(core_errors.TrialError):
        trial.log_ui_event(conn, session_id, 1, "anything", "")
    with pytest.raises(core_errors.TrialError):
        trial.log_ui_event(conn, session_id, 2, "topic_open", "asp_x")


# --- 事後の質問紙 --------------------------------------------------------------


def _to_reflection(conn, session_id: str) -> None:
    session = study2_invitations.get_session(conn, session_id)
    for phase in (1, 2):
        item = study2_pages.page(conn, session, phase)["topics"][0]["items"][0]["id"]
        trial.set_item(conn, session_id, phase, item, True)
        trial.set_no_match(conn, session_id, phase, True)
        trial.confirm_task(conn, session_id, phase)
        if phase == 1:
            trial.save_ratings(
                conn, session_id, {"expressive": 3, "burden": 3, "use": 3}
            )
    trial.finish_recall(conn, session_id)


def test_the_reflection_asks_a_reason_for_every_record_and_the_use_only_for_the_second_half(
    conn, demo_plan
):
    session_id = _session(conn, demo_plan["experiment"]["id"], "role")
    _to_reflection(conn, session_id)
    targets = trial.reflection_targets(conn, session_id)
    assert [(t["phase"], t["ask_use"]) for t in targets] == [(1, False), (2, True)]
    assert all(t["kind"] != "no_match" for t in targets)
    assert set(trial.reflection_questions(conn, session_id)) == {
        "hard",
        "missing",
        "digest",
    }

    with pytest.raises(core_errors.TrialError, match="理由"):
        trial.save_reflection(
            conn, session_id, {targets[0]["id"]: {"reason": "眠るとき"}}, {}
        )
    second = {"origin": "質問の一覧を見て", "importance": "少し大事"}
    with pytest.raises(core_errors.TrialError, match="質問にない"):
        trial.save_reflection(
            conn,
            session_id,
            {t["id"]: {"reason": "x", **second} for t in targets},
            {"other": "x"},
        )
    with pytest.raises(core_errors.TrialError, match="気になった時点"):
        trial.save_reflection(
            conn, session_id, {t["id"]: {"reason": "x"} for t in targets}, {}
        )
    with pytest.raises(core_errors.TrialError, match="気になった時点"):
        # 質問の一覧がない方式の選択肢は，質問項目の選択でだけ選べるものと違う
        trial.save_reflection(
            conn,
            session_id,
            {t["id"]: {"reason": "x", **second, "origin": "どこか"} for t in targets},
            {},
        )
    trial.save_reflection(
        conn,
        session_id,
        {
            targets[0]["id"]: {
                "reason": "状況に夜勤とあった",
                "use": "前半では保存しない",
            },
            targets[1]["id"]: {
                "reason": "子どもと使う",
                "use": "買うかどうか決める",
                **second,
            },
        },
        {"hard": "", "missing": "音の高さ"},
    )
    saved = {
        (a["record_id"], a["question"]): a["value"]
        for a in trial.answers(conn, session_id, "reflection")
    }
    assert (targets[0]["id"], "use") not in saved
    assert saved[(targets[1]["id"], "use")] == "買うかどうか決める"
    assert saved[(targets[1]["id"], "origin")] == "質問の一覧を見て"
    assert (targets[0]["id"], "origin") not in saved
    assert saved[(None, "missing")] == "音の高さ" and (None, "hard") not in saved
    assert trial.current_step(conn, session_id) == "profile"


def test_the_profile_comes_last_accepts_only_listed_answers_and_ends_the_session(
    conn, demo_plan
):
    session_id = _session(conn, demo_plan["experiment"]["id"], "free_text")
    for phase in (1, 2):
        trial.confirm_task(conn, session_id, phase)
        if phase == 1:
            trial.save_ratings(
                conn, session_id, {"expressive": 3, "burden": 3, "use": 3}
            )
    trial.finish_recall(conn, session_id)
    trial.save_reflection(conn, session_id, {}, {})
    questions = trial.profile_questions(conn, session_id)
    assert {"own_1", "own_2", "ai_assistant"} <= set(questions)
    answers = {
        k: options[-1] if options else "25" for k, (_, options) in questions.items()
    }
    with pytest.raises(core_errors.TrialError, match="すべての質問"):
        trial.save_profile(
            conn, session_id, {k: v for k, v in answers.items() if k != "age"}
        )
    with pytest.raises(core_errors.TrialError, match="年齢"):
        trial.save_profile(conn, session_id, {**answers, "age": "25歳"})
    trial.save_profile(conn, session_id, answers)
    assert trial.current_step(conn, session_id) == "done"
    assert (
        legacy_trial_analysis.session_metrics(conn, session_id)["profile"][
            "ai_assistant"
        ]
        == "知らない"
    )
    assert study2_invitations.get_session(conn, session_id)["ended_at"]


# --- 生成の指示文 --------------------------------------------------------------


def test_the_generation_prompt_states_how_to_form_topics():
    for words in (
        "使う場面と条件",
        "長く使ったとき",
        "使う人による違い",
        "側面どうしで中身を重ねない",
    ):
        assert words in prompts.ITEMS_SYSTEM
    assert prompts.ITEMS_VERSION == "items-5"


# --- 既存の記述の参照判定 ---------------------------------------------------------


def test_reference_judgements_give_the_accuracy_of_the_automatic_judgement(
    conn, demo_plan
):
    _assess_all(conn, demo_plan)
    slot = demo_plan["slots"][0]
    items = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM item WHERE item_set_id = ?", (slot["item_set_id"],)
        )
    ]
    span = digest.review_spans(conn, slot["material_id"])[0]["id"]
    assert len(reference.queue(conn, "判断者A", [slot["item_set_id"]])) == len(items)
    with pytest.raises(reference.JudgeError, match="根拠"):
        reference.save(
            conn, judge="判断者A", item_id=items[0], status="partial", evidence=[]
        )
    reference.save(
        conn, judge="判断者A", item_id=items[0], status="partial", evidence=[span]
    )
    reference.save(
        conn, judge="判断者A", item_id=items[1], status="not_found", evidence=[]
    )
    assert (
        len(reference.queue(conn, "判断者A", [slot["item_set_id"]])) == len(items) - 2
    )

    summary = analysis.rq2_summary(
        conn, item_ids=items, corpus_key=base_corpus(slot["material_id"])
    )
    assert summary["items_compared"] == 2
    assert summary["accuracy"] == 0.5
    assert summary["evidence_agreement"] == 1.0


def test_the_judging_screen_hides_the_automatic_judgement(settings, conn, demo_plan):
    _assess_all(conn, demo_plan)
    item_set = demo_plan["slots"][0]["item_set_id"]
    page = (
        TestClient(create_app(settings))
        .get(f"/judge?judge=判断者A&sets={item_set}")
        .text
    )
    assert "答えは書かれているか" in page and 'name="evidence"' in page
    for word in ("自動判定の結果", "一部しか回答できない", "全部回答できる"):
        assert word not in page
    assert "checked" not in page


# --- 画面 ------------------------------------------------------------------


def _client(settings, conn, experiment_id: str, method: str) -> tuple[TestClient, str]:
    code = study2_invitations.create_invite(
        conn, experiment_id, method=method, first_slot=0
    )
    client = TestClient(create_app(settings))
    client.post("/p", data={"code": code})
    client.post("/p/intro", data=study2_design.INTRO_CHECK_ANSWERS)
    client.post("/p/task/1/brief")
    return client, client.cookies.get("tsid")


def test_the_items_page_lists_topic_headers_that_open_and_show_the_selected_count(
    settings, conn, demo_plan
):
    # 質問項目を一覧で示すのは，質問項目だけの方式（以前の提案）である．立場別の反応ではトピックの中に入れる
    with_items = study2_planning.create_plan(
        conn, name="一覧", slots=_slots(demo_plan), methods=study2_design.METHODS
    )
    client, session_id = _client(settings, conn, with_items, "items")
    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    topic = view["topics"][0]
    page = client.get("/p/task/1").text
    assert page.count('<details class="topic"') == len(view["topics"])
    assert not any(f'data-topic="{t["id"]}" open' in page for t in view["topics"])
    assert (
        "この人の状況と気にしていること（もう一度）" in page
    )  # 前半は記録の欄にも状況の文を出す
    page = client.post(
        "/p/task/1/item",
        data={
            "item_id": topic["items"][0]["id"],
            "selected": 1,
            "topic_id": topic["id"],
        },
    ).text
    assert f'id="topic-{topic["id"]}" data-topic="{topic["id"]}" open' in page
    assert "1件選択中" in page

    expanded = study2_planning.create_plan(
        conn,
        name="全部開く",
        slots=_slots(demo_plan),
        ui={"topic_layout": "expanded"},
        methods=study2_design.METHODS,
    )
    page = _client(settings, conn, expanded, "items")[0].get("/p/task/1").text
    assert '<details class="topic"' not in page and '<fieldset class="topic">' in page


def test_the_feature_buttons_appear_for_every_method_and_filter_the_reviews(
    settings, conn, demo_plan
):
    for method in study2_design.DEFAULT_METHODS:
        client, session_id = _client(
            settings, conn, demo_plan["experiment"]["id"], method
        )
        page = client.get("/p/task/1").text
        assert "お客様のご意見" in page and 'action="/p/task/1/feature"' in page
        view = study2_pages.page(
            conn, study2_invitations.get_session(conn, session_id), 1
        )
        feature = view["digest"]["features"][0]
        page = client.post("/p/task/1/feature", data={"feature": feature["key"]}).text
        reviews = page.split('id="reviews"')[1].split("</section>")[0]
        shown = study2_pages.apply_feature(view, feature["key"])["reviews"]
        assert reviews.count('class="review"') == len(shown)
        assert "絞り込みを解除して全" in reviews
        assert (
            ("<mark>" in reviews)
            or ("hl" in reviews)
            or ('class="mention-mark' in reviews)
        )


def test_screen_operations_are_accepted_only_from_the_current_task(
    settings, conn, demo_plan
):
    client, _ = _client(settings, conn, demo_plan["experiment"]["id"], "role")
    assert (
        client.post(
            "/p/task/1/event", data={"name": "topic_open", "target": "x"}
        ).status_code
        == 204
    )
    assert (
        client.post(
            "/p/task/1/event", data={"name": "delete", "target": "x"}
        ).status_code
        == 400
    )


def test_a_reflection_with_a_missing_reason_keeps_what_was_written(
    settings, conn, demo_plan
):
    client, session_id = _client(
        settings, conn, demo_plan["experiment"]["id"], "free_text"
    )
    client.post("/p/task/1/free-text", data={"text": "夜勤明けの昼に使えるか"})
    client.post("/p/task/1/confirm")
    client.post("/p/rating", data={"expressive": 3, "burden": 3, "use": 3})
    client.post("/p/task/2/free-text", data={"text": "旅行に持って行けるか"})
    client.post("/p/task/2/confirm")
    page = client.post("/p/recall/done").text
    assert "記録したことを振り返って" in page and "夜勤明けの昼に使えるか" in page
    first, second = trial.reflection_targets(conn, session_id)
    response = client.post(
        "/p/reflection",
        data={
            f"reason:{first['id']}": "状況に夜勤とあった",
            f"use:{second['id']}": "かばんに入るか見る",
        },
    )
    assert response.status_code == 400
    assert (
        "状況に夜勤とあった" in response.text and "かばんに入るか見る" in response.text
    )
    page = client.post(
        "/p/reflection",
        data={
            f"reason:{first['id']}": "状況に夜勤とあった",
            f"reason:{second['id']}": "出張が多い",
            f"origin:{second['id']}": "商品ページを見る前から",
            f"importance:{second['id']}": "大事",
        },
    ).text
    assert "あなたについて" in page and "AmazonのRufus" in page
    sheet = (
        TestClient(create_app(settings)).get(f"/research/sessions/{session_id}").text
    )
    assert (
        "状況に夜勤とあった" in sheet
        and "出張が多い" in sheet
        and "商品ページを見る前から" in sheet
    )


# --- 評価の理由と，画面の使いやすさ -----------------------------------------------


def test_rating_reasons_are_optional_saved_and_kept_when_an_answer_is_missing(
    settings, conn, demo_plan
):
    client, session_id = _client(
        settings, conn, demo_plan["experiment"]["id"], "free_text"
    )
    page = client.post("/p/task/1/confirm").text
    assert "理由" in page and "need opt" in page
    response = client.post(
        "/p/rating",
        data={"expressive": 4, "reason:burden": "言葉を選ぶのに時間がかかった"},
    )
    assert (
        response.status_code == 400 and "言葉を選ぶのに時間がかかった" in response.text
    )
    client.post(
        "/p/rating",
        data={
            "expressive": 4,
            "burden": 4,
            "use": 2,
            "reason:burden": "言葉を選ぶのに時間がかかった",
        },
    )
    m = legacy_trial_analysis.session_metrics(conn, session_id)
    assert m["rating"] == {"expressive": 4, "burden": 4, "use": 2}
    assert m["rating_reasons"] == {"burden": "言葉を選ぶのに時間がかかった"}


def test_the_task_page_supports_keyboard_and_screen_reader_use(
    settings, conn, demo_plan
):
    client, session_id = _client(settings, conn, demo_plan["experiment"]["id"], "role")
    page = client.get("/p/task/1").text
    assert 'class="skip" href="#input"' in page  # 記録の欄へ読み飛ばせる
    assert (
        'id="announce"' in page and 'role="status"' in page
    )  # 差し替えない読み上げ領域
    assert 'role="img" aria-label="5点中' in page  # 星の評価を読み上げる
    view = study2_pages.page(conn, study2_invitations.get_session(conn, session_id), 1)
    # 差し替えのあとにフォーカスを戻せるよう，押せるものには id がある
    assert f'id="feature-{view["digest"]["features"][0]["key"]}"' in page
    assert 'id="utopic-other"' in page
    # 記号の文字ではなくアイコン（SVG）を使い，意味は文字でも示す
    assert "✓" not in page and "★" not in page and 'class="icon mark"' in page
    assert "おおむね好評" in page
    # エラーは記録の欄のすぐ上に出る
    assert page.index('id="flash"') > page.index('id="reviews"')
