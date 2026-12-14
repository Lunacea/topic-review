"""JavaScriptを含む参加者の操作をChromiumで確認する．

実行: uv run --with playwright==1.64.1 --package review-study --group dev pytest study/tests/web/test_browser.py
ブラウザは事前に playwright install chromium で導入する．
素材・回答はすべて一時DBに置き，実験のDBや実際の参加者の回答には触れない．
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from review_study.core import db
from review_study.demo import setup as demo
from review_study.legacy import owner_judging as legacy_owner_judging
from review_study.studies.study1 import service as owner
from review_study.studies.study2 import design as study2_design

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
PROFILE = {"posted_review": "no", "usage_period": "1y_3y", "usage_frequency": "daily"}


@pytest.fixture(scope="module")
def browser_site(tmp_path_factory):
    path = tmp_path_factory.mktemp("browser") / "study.db"
    conn = db.open_db(path)
    result = demo.setup(conn)
    exp = result["owner_experiment_id"]
    plan = owner.owner_plan(conn, exp)
    conditions = {k: v[0] for k, v in plan["conditions"].items()}
    span = next(iter(owner._page_from_snapshot(conn, plan["snapshot_id"])["role_text"]))
    for _ in range(12):
        sid = owner.start_owner_session(conn, owner.create_owner_invite(conn, exp))[
            "id"
        ]
        owner.save_conditions(conn, sid, conditions, profile=PROFILE)
        owner.save_reaction(conn, sid, span, "consistent", ["scene"])
        owner.confirm_owner_task(conn, sid)
        owner.save_owner_reflection(
            conn, sid, {"burden": "2", "expressible": "4", "use": "4"}
        )
    reviews = owner._page_from_snapshot(conn, plan["snapshot_id"])["reviews"]
    judge = legacy_owner_judging.create_judge_plan(
        conn,
        name="ブラウザ試験専用",
        owner_experiment_id=exp,
        situations=[
            {"key": "s", "text": "寝室で使う人です．", "condition": conditions["scene"]}
        ],
        helpful={r["external_id"]: 3 for r in reviews},
    )
    codes = {
        d: legacy_owner_judging.create_judge_invite(
            conn, judge, display=d, situation="s"
        )
        for d in legacy_owner_judging.DISPLAYS
    }
    conn.close()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "STUDY_DB": str(path)}
    # 利用者の研究者用トークンを試験に持ち込まない．外部には公開しない．
    env.pop("STUDY_RESEARCH_TOKEN", None)
    process = subprocess.Popen(
        [sys.executable, "-m", "review_study.cli", "serve", "--port", str(port)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(base + "/p", timeout=1).close()
                break
            except OSError:
                if process.poll() is not None:
                    pytest.fail("試験サーバが終了した")
                time.sleep(0.1)
        else:
            pytest.fail("試験サーバが起動しなかった")
        yield base, conditions, codes
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture
def page(browser_site):
    with pw.sync_playwright() as driver:
        browser = driver.chromium.launch()
        context = browser.new_context(viewport={"width": 1100, "height": 850})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        yield page
        browser.close()
        assert not errors


def start_buyer(page, base, code):

    page.goto(base + "/p")
    page.locator('[name="code"]').fill(code)
    page.locator('button[type="submit"]').click()
    for check in study2_design.INTRO_CHECKS:
        page.locator(f'input[name="{check["key"]}"][value="{check["answer"]}"]').check()
    page.get_by_role("button", name="1つめの商品ページへ進む").click()
    page.locator("#brief-go").click()
    pw.expect(page.locator("#reviews")).to_be_visible()


def open_first_mention(page):
    """レビューのトピックのボタンで記述を強調し，最初の記述のカードを開く."""
    page.locator(".review-topics button").first.click()
    mark = page.locator("a.mention-mark").first
    pw.expect(mark).to_be_visible()
    mark.click()
    card = page.locator(f"#{mark.get_attribute('data-open')}")
    pw.expect(card).to_be_visible()
    pw.expect(mark).to_have_class(re.compile("is-open"))  # どの記述のカードかを枠で示す
    return card


def test_owner_can_save_and_clear_with_javascript(page, browser_site):
    base, conditions, _ = browser_site
    page.goto(base + "/o")
    page.locator('[name="code"]').fill("demo-owner")
    page.locator('button[type="submit"]').click()
    for key, value in PROFILE.items():
        page.locator(f"#profile-{key}-{value}").check(force=True)
    for key, value in conditions.items():
        page.locator(f'[name="{key}"]').select_option(value)
    page.locator('button[type="submit"]').click()
    page.locator("#brief-go").click()
    card = open_first_mention(page)
    card.locator('[value="content"]').check(force=True)
    card.get_by_role("button", name="保存", exact=True).click()
    pw.expect(page.locator("#bar-count")).to_contain_text("1")
    card.get_by_role("button", name="答えを取り消す").click()
    pw.expect(page.locator("#bar-count")).to_contain_text("0")
    page.get_by_role("button", name="確定して次へ").click()
    pw.expect(page).to_have_url(base + "/o/reflection")


def test_role_keeps_the_used_reaction_when_the_detail_is_cleared(page, browser_site):
    base, _, _ = browser_site
    start_buyer(page, base, "demo-role")
    card = open_first_mention(page)
    used = card.locator('button[id^="used-"]')
    used.click()
    pw.expect(used).to_have_attribute("aria-pressed", "true")
    detail = card.locator('button[id^="detail-"]')
    detail.click()
    pw.expect(
        card.locator(".card-optional")
    ).to_be_visible()  # 任意の部分は面を分けて出す
    pw.expect(card.locator(".tag", has_text="既定")).to_have_count(
        0
    )  # 候補に既定を設けない（D65）
    pw.expect(page.locator(".record-list .tag", has_text="未確認")).to_be_visible()
    card.locator('button[id^="detail-"]').click()
    pw.expect(card.locator(".card-optional")).to_have_count(0)
    pw.expect(card.locator('button[id^="used-"]')).to_have_attribute(
        "aria-pressed", "true"
    )


def test_free_text_drafts_survive_other_saves_and_failed_requests(page, browser_site):
    base, _, _ = browser_site
    start_buyer(page, base, "demo-comments")
    page.locator("#free-text").fill("商品への未保存の質問")
    mark = page.locator("a.sentence-mark").first
    mark.click()
    card = page.locator(f"#{mark.get_attribute('data-open')}")
    card.locator("textarea").fill("この文へのコメント")
    card.get_by_role("button", name="コメントを追加").click()
    pw.expect(page.locator("#input")).to_contain_text("この文へのコメント")
    pw.expect(page.locator("#free-text")).to_have_value("商品への未保存の質問")
    card.locator("textarea").fill("文への未保存のコメント")
    page.locator("#free-text-add").click()
    pw.expect(page.locator("#unwritten")).to_contain_text("商品への未保存の質問")
    pw.expect(card.locator("textarea")).to_have_value("文への未保存のコメント")
    calls = []

    def fail_save(route):
        calls.append(route.request.method)
        route.abort()

    page.route("**/p/task/1/free-text", fail_save)
    page.locator("#free-text").fill("通信失敗時にも保持する")
    page.locator("#free-text-add").click()
    pw.expect(page.locator("#flash")).to_contain_text("保存結果を確認できません")
    pw.expect(page.locator("#free-text-add")).to_be_enabled()
    pw.expect(page.locator("#free-text")).to_have_value("通信失敗時にも保持する")
    assert calls == ["POST"]


@pytest.mark.parametrize("display", legacy_owner_judging.DISPLAYS)
def test_judge_can_finish_each_display_on_mobile(page, browser_site, display):
    base, _, codes = browser_site
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(base + "/j")
    page.locator('[name="code"]').fill(codes[display])
    page.locator('button[type="submit"]').click()
    page.locator('button[type="submit"]').click()
    pw.expect(page.locator(".judge-info")).to_be_visible()
    if display == "D1":
        pw.expect(page.locator(".judge-info")).to_contain_text("3")
        pw.expect(page.locator(".judge-info")).not_to_contain_text("経験と一致する")
    page.locator('[value="holds"]').check()
    page.locator('[name^="confidence:"][value="4"]').check()
    page.get_by_role("button", name="判断を確定する").click()
    pw.expect(page).to_have_url(base + "/j/done")


def _answer_scale(page, value: str) -> None:
    for fieldset in page.locator("fieldset.likert").all():
        fieldset.locator(f'input[value="{value}"]').check()


def test_within_demo_walks_from_the_proposal_to_free_text_with_javascript(
    page, browser_site
):
    """現在の研究2のデモ（demo-g1：前半が提案，後半が自由記述）を，説明から終了まで操作する."""

    base, _, _ = browser_site
    page.goto(base + "/p")
    page.locator('[name="code"]').fill("demo-g1")
    page.locator('button[type="submit"]').click()
    pw.expect(page.locator("body")).to_contain_text(
        "記録のしかたが変わることがあります"
    )
    for check in study2_design.INTRO_CHECKS:
        page.locator(f'input[name="{check["key"]}"][value="{check["answer"]}"]').check()
    page.get_by_role("button", name="1つめの商品ページへ進む").click()
    page.locator("#brief-go").click()
    pw.expect(page.locator("#reviews")).to_be_visible()
    page.locator(".review-topics button", has_text="モーターの音").first.click()
    mark = page.locator("a.mention-mark").first
    pw.expect(mark).to_be_visible()
    mark.click()
    card = page.locator(f"#{mark.get_attribute('data-open')}")
    card.locator('button[id^="detail-"]').click()
    confirm = card.locator(".confirm-box")
    pw.expect(confirm).to_be_visible()
    confirm.locator('input[name="choice"]').first.check()
    pw.expect(card.locator(".confirm-box button[type=submit]")).to_contain_text(
        "選び直す"
    )
    page.get_by_role("button", name="終了", exact=True).click()
    _answer_scale(page, "3")
    page.get_by_role("button", name="2つめの商品ページへ進む").click()
    page.locator("#brief-go").click()
    page.locator("#free-text").fill("1回の充電で何分使えますか")
    page.locator("#free-text-add").click()
    pw.expect(page.locator("#input")).to_contain_text("1回の充電で何分使えますか")
    page.get_by_role("button", name="終了", exact=True).click()
    _answer_scale(page, "4")
    page.get_by_role("button", name="最後の質問へ進む").click()
    for fieldset in page.locator("fieldset.question").all():
        fieldset.locator('input[type="radio"]').first.check()
    page.get_by_role("button", name="回答を送って終える").click()
    pw.expect(page.locator("body")).to_contain_text("入力は以上です")
