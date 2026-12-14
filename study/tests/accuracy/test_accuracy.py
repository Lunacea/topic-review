import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from review_study.accuracy import judging, prepare, summary
from review_study.cli import main
from review_study.core.errors import TrialError
from review_study.llm import prompts
from review_study.llm.client import StructuredCaller
from review_study.materials.ingest import import_material
from review_study.materials.targets import import_mentions
from review_study.web.app import create_app


@pytest.fixture
def material(conn):
    material_id = import_material(
        conn,
        {
            "productId": "accuracy-test",
            "name": "試験用の商品",
            "category": "家電",
            "reviews": [{"id": "r1", "text": "夜でも音が静かでした．"}],
        },
    )
    import_mentions(
        conn,
        {
            "material_id": material_id,
            "mentions": [
                {
                    "key": "m1",
                    "topic": "運転音",
                    "review": "r1",
                    "target": ["夜でも音が静かでした．"],
                },
            ],
            "absent_topics": ["充電時間"],
        },
    )
    return material_id


def caller(conn, settings):
    return StructuredCaller(conn, settings, prepare.OfflineAccuracyChat())


def test_question_prompt_distinguishes_review_events_from_buyer_conditions():
    reminder = "買い替えや故障を回答者に起きたとみなさない"
    assert reminder in prompts.request_user(spec={}, forms={})
    assert reminder not in prompts.request_user(
        spec={"note": "同じ商品を2台買い替えた場合について知りたい"}, forms={}
    )


def test_mention_proposals_keep_each_claim_of_the_same_attribute():
    review = "音が静かです．安いです．音が気になりません．説明書も読みやすいです．"
    proposal = prepare.MentionProposal(
        mentions=[
            prepare.ProposedMention(
                focus="動作音", attribute="音", quotes=["音が静かです"]
            ),
            prepare.ProposedMention(
                focus="価格", attribute="その他", quotes=["安いです"]
            ),
            prepare.ProposedMention(
                focus="気になる音", attribute="音", quotes=["音が気になりません"]
            ),
            prepare.ProposedMention(
                focus="説明書", attribute="その他", quotes=["説明書も読みやすいです"]
            ),
        ]
    )
    items, dropped = prepare.locate(review, proposal, ["音"])
    assert not dropped
    assert [(i["attribute"], i["text"]) for i in items] == [
        ("音", "音が静かです"),
        ("その他", "安いです"),
        ("音", "音が気になりません"),
        ("その他", "説明書も読みやすいです"),
    ]


def test_questions_use_participant_prompt_for_all_starts(conn, settings, material):
    task = prepare.prepare_questions(
        conn, caller(conn, settings), material, candidates=2
    )
    units = judging.units_of(conn, task)
    assert [(u["start_kind"], u["attribute"]) for u in units] == [
        ("passage", "運転音"),
        ("attribute", "運転音"),
        ("attribute", "充電時間"),
    ]
    assert units[-1]["payload"]["in_reviews"] is False
    assert units[-1]["payload"]["confirmed_absent"] is True
    assert len(judging.items_of(conn, task)) == 6
    assert {
        (row["kind"], row["prompt_version"])
        for row in conn.execute("SELECT kind, prompt_version FROM llm_run")
    } == {("request_candidates", prompts.REQUEST_VERSION)}
    assert judging.steps(conn, task, "1") == judging.steps(conn, task, "1")
    assert set(judging.steps(conn, task, "1")) == set(judging.steps(conn, task, "2"))


def test_mention_proposal_and_review_judgment_are_separate(conn, settings, material):
    before = list(conn.execute("SELECT * FROM mention"))
    task = prepare.prepare_mentions(conn, caller(conn, settings), material)
    assert list(conn.execute("SELECT * FROM mention")) == before
    item = judging.items_of(conn, task)[0]
    assert item["ranges"] == [[0, len("夜でも音が静かでした．")]]
    steps = judging.steps(conn, task, "1")
    assert [kind for kind, _ in steps] == ["item", "unit"]
    judging.start_pass(conn, task, "1", "筆者")
    with pytest.raises(TrialError, match="一覧"):
        judging.save(
            conn,
            task,
            "1",
            "筆者",
            *steps[0],
            {"range": "ok", "attribute": "wrong", "correct": "未登録"},
        )
    partial = judging.save(
        conn, task, "1", "筆者", *steps[0], {"range": "wide", "attribute": "wrong"}
    )
    assert not partial["complete"]
    judging.save(
        conn,
        task,
        "1",
        "筆者",
        *steps[0],
        {"range": "wide", "attribute": "wrong", "correct": "その他"},
    )
    judging.save(conn, task, "1", "筆者", *steps[1], {"missed": "2"})
    judging.finish_pass(conn, task, "1", "筆者")
    result = summary.summary(conn, [task], "筆者")
    assert result["passes"]["1"]["missed"] == 2
    assert result["passes"]["1"]["attribute_ok"]["k"] == 0
    assert result["passes"]["1"]["per_attribute"][0]["attribute"] == "運転音"
    with pytest.raises(TrialError, match="終えた"):
        judging.save(conn, task, "1", "筆者", *steps[1], {"missed": "0"})


def test_rejudging_wait_and_agreement(conn, settings, material, clock):
    task = prepare.prepare_questions(
        conn, caller(conn, settings), material, candidates=1
    )
    keys = [key for key, _ in judging.QUESTION_VIEWPOINTS]
    steps = judging.steps(conn, task, "1")
    for name in ("筆者", "判定者2"):
        judging.start_pass(conn, task, "1", name)
        for j, step in enumerate(steps):
            answer = dict.fromkeys(keys, "yes")
            if j == 1:
                answer["v1"] = "no"
            judging.save(conn, task, "1", name, *step, answer)
        judging.finish_pass(conn, task, "1", name)
    with pytest.raises(judging.TooEarly):
        judging.start_pass(conn, task, "2", "筆者")
    clock["offset"] = 14 * 86400 + 60
    assert not judging.start_pass(conn, task, "2", "筆者")["payload"]["override"]
    for j, step in enumerate(steps):
        answer = dict.fromkeys(keys, "yes")
        if j == 1:
            answer["v1"] = "no"
        judging.save(conn, task, "2", "筆者", *step, answer)
    judging.finish_pass(conn, task, "2", "筆者")
    result = summary.summary(conn, [task], "筆者")
    assert result["agreement"][0]["percent"] == result["agreement"][0]["kappa"] == 1
    assert result["inter_rater"][0]["rows"][0]["kappa"] == 1


def test_cli_prepares_and_exports(conn, settings, material, capsys, tmp_path):
    args = ["--db", str(settings.db_path), "accuracy"]
    assert (
        main(
            [
                *args,
                "prepare",
                "--material",
                material,
                "--kind",
                "questions",
                "--offline",
                "--candidates",
                "2",
            ]
        )
        == 0
    )
    task = json.loads(capsys.readouterr().out)
    assert task["returned_models"] == ["offline-accuracy"]
    assert task["items"] == 6
    path = tmp_path / "accuracy.csv"
    assert main([*args, "export", "--task", task["id"], "--out", str(path)]) == 0
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    assert len(rows) == 6
    assert {row["start_kind"] for row in rows} == {"passage", "attribute"}


def test_web_resumes_partial_answers_and_keeps_pass2_blind(conn, settings, material):
    task = prepare.prepare_questions(
        conn, caller(conn, settings), material, candidates=1
    )
    root = "/research/accuracy"
    base = f"{root}/{task}"
    first = {"rater": "筆者", "round": "1"}
    with TestClient(create_app(settings)) as client:
        assert "精度確認" in client.get("/research").text
        assert "3件から3件を生成" in client.get(root).text
        page = client.post(base + "/start", data=first)
        assert (
            "質問のきっかけとなるレビュー要素や商品属性について尋ねているか"
            in page.text
        )
        assert "仕様表を読めば答えられる質問は「いいえ」" in page.text
        assert "質問文と合わない回答の選択肢" in page.text
        saved = client.post(
            base + "/judge/1",
            data={
                **first,
                "v1": "yes",
                "note": "1回目だけの記録",
                "action": "autosave",
            },
        )
        assert saved.json() == {"complete": False, "done": 0}
        assert "1回目だけの記録" in client.post(base + "/start", data=first).text
        for number in range(1, 4):
            client.post(
                f"{base}/judge/{number}",
                data={
                    **first,
                    **{key: "yes" for key, _ in judging.QUESTION_VIEWPOINTS},
                    "note": "1回目だけの記録",
                },
            )
        assert client.post(base + "/finish", data=first).status_code == 200
        second = {**first, "round": "2"}
        warned = client.post(base + "/start", data=second)
        assert "確認して2回目を始める" in warned.text
        page = client.post(base + "/start", data={**second, "override": "true"})
        assert "2回目" in page.text
        assert "1回目だけの記録" not in page.text and "checked" not in page.text
        assert (
            "2回目の判定を終えると"
            in client.get(root + "/summary", params={"task": task}).text
        )
        assert (
            "2回目の判定を終えると"
            in client.get(root + "/export", params={"task": task}).text
        )
        assert judging.pass_events(conn, task, "筆者", "2")["start"]["payload"][
            "override"
        ]


def test_web_displays_highlights_review_counts_and_csv(
    conn, settings, material, monkeypatch
):
    task = prepare.prepare_mentions(conn, caller(conn, settings), material)
    root = "/research/accuracy"
    base = f"{root}/{task}"
    monkeypatch.setenv("STUDY_RESEARCH_TOKEN", "test-secret")
    with TestClient(create_app(settings)) as client:
        first = {"rater": "筆者", "round": "1"}
        assert client.get(root, follow_redirects=False).status_code == 303
        assert client.post(base + "/start", data=first).status_code == 403
        assert client.get(root, params={"token": "test-secret"}).status_code == 200
        span_page = client.post(base + "/start", data=first)
        assert "<mark>夜でも音が静かでした．</mark>" in span_page.text
        assert "余分な部分と抜けている部分の両方があるとき" in span_page.text
        full_review = client.post(
            base + "/judge/1", data={**first, "range": "ok", "attribute": "ok"}
        )
        assert "モデルが見落とした記述箇所の数" in full_review.text
        assert (
            "範囲や商品属性を直すだけで済む場合は，見落としに含めません"
            in full_review.text
        )
        assert (
            client.post(base + "/judge/2", data={**first, "missed": "0"}).status_code
            == 200
        )
        assert client.post(base + "/finish", data=first).status_code == 200
        report = client.get(root + "/summary", params={"task": task})
        assert "モデルが付けた商品属性ごとの結果" in report.text
        response = client.get(root + "/export", params={"task": task})
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        assert [(r["row_type"], r["missed"]) for r in rows] == [
            ("span", ""),
            ("review", "0"),
        ]


def test_web_displays_reference_values_without_saving_or_showing_them_in_pass_two(
    conn, settings, material, monkeypatch, tmp_path
):
    task = prepare.prepare_questions(
        conn, caller(conn, settings), material, candidates=1
    )
    order = judging.steps(conn, task, "1")
    answer = {key: "yes" for key, _ in judging.QUESTION_VIEWPOINTS}
    reference = tmp_path / "reference.json"
    reference.write_text(
        json.dumps(
            {
                task: {
                    target: {"answer": answer, "reason": "判定案の根拠"}
                    for _, target in order
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("STUDY_ACCURACY_REFERENCE", str(reference))
    base = f"/research/accuracy/{task}"
    first = {"rater": "筆者", "round": "1"}
    with TestClient(create_app(settings)) as client:
        page = client.post(base + "/start", data=first)
        assert "生成される質問の精度" in page.text
        assert "一つの意味に読めるか" in page.text
        assert "判定案の根拠" in page.text and page.text.count("checked") == 4
        assert "保存して次へ" in page.text
        assert not judging.latest(conn, task, "1", "筆者")
        result = client.post(
            base + "/judge/1",
            data={
                **first,
                **answer,
                "action": "autosave",
                "reference_shown": "1",
            },
        )
        assert result.json() == {"complete": False, "done": 0}
        assert not judging.latest(conn, task, "1", "筆者")
        for idx, _ in enumerate(order, 1):
            client.post(
                f"{base}/judge/{idx}",
                data={
                    **first,
                    **answer,
                    "v1": "no",
                    "reference_shown": "1",
                },
            )
        saved = judging.latest(conn, task, "1", "筆者")[order[0]]["answer"]
        assert saved["v1"] == "no" and saved["reference_used"] is True
        page = client.get(base + "/judge", params={**first, "step": 1})
        assert "判定案の根拠" not in page.text
        assert 'value="no" checked' in page.text
        exported = client.get("/research/accuracy/export", params={"task": task})
        rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
        assert {r["reference_used"] for r in rows} == {"1"}
        assert client.post(base + "/finish", data=first).status_code == 200
        page = client.post(
            base + "/start", data={**first, "round": "2", "override": "true"}
        )
        assert "判定案の根拠" not in page.text
        assert "checked" not in page.text


def test_web_displays_reference_mention_labels_and_zero_missed(
    conn, settings, material, monkeypatch, tmp_path
):
    task = prepare.prepare_mentions(conn, caller(conn, settings), material)
    (_, item), (_, unit) = judging.steps(conn, task, "1")
    reference = tmp_path / "reference.json"
    reference.write_text(
        json.dumps(
            {
                task: {
                    item: {
                        "answer": {
                            "range": "wide",
                            "attribute": "wrong",
                            "correct": "その他",
                        }
                    },
                    unit: {"answer": {"missed": 0}},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("STUDY_ACCURACY_REFERENCE", str(reference))
    base = f"/research/accuracy/{task}"
    first = {"rater": "筆者", "round": "1"}
    with TestClient(create_app(settings)) as client:
        page = client.post(base + "/start", data=first)
        assert 'value="wide" checked' in page.text
        assert 'value="wrong" checked' in page.text
        assert "<option selected>その他</option>" in page.text
        page = client.get(base + "/judge", params={**first, "step": 2})
        assert 'aria-describedby="missed-guide" value="0"' in page.text
        assert "保存して次へ" in page.text
        assert not judging.latest(conn, task, "1", "筆者")
