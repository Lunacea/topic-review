"""画面の設計の約束（余白の段階，引用の括弧，作業前の指示）."""

from __future__ import annotations

import re
from importlib import resources
from pathlib import Path

from review_study.studies.study2 import design as study2_design

CSS = Path(str(resources.files("review_study").joinpath("web/static/style.css")))

SPACING = re.compile(
    r"(?:^|[;{\s])((?:margin|padding|gap|row-gap|column-gap)(?:-[a-z]+)*)\s*:\s*([^;}]+)"
)
ALLOWED = re.compile(
    r"^(?:0|auto|-?\d*\.?\d+em|var\(--gap-(?:inside|control|item|group|section)\)|calc\(-1 \* var\(--gap-[a-z]+\)\))$"
)


def test_spacing_uses_only_the_five_relationship_levels():
    """余白は関係の強さの五段階（--gap-*）だけを使う．rem や px を直接書かない.

    例外は文字の大きさに合わせる em（アイコンの位置合わせなど）と，画面下の確定のバーの
    ための下余白（store-main の 8rem）だけである．
    """
    text = CSS.read_text(encoding="utf-8")
    body = text[text.index("* { box-sizing") :]
    bad = []
    for prop, value in SPACING.findall(body):
        if "scroll-padding" in prop:
            continue
        for part in re.findall(
            r"calc\([^()]*\([^()]*\)\)|var\([^()]*\)|\S+", value.strip()
        ):
            if not ALLOWED.match(part) and part not in ("1px", "2px", "8rem"):
                bad.append(f"{prop}: {value.strip()}")
    assert not bad, bad
    assert not re.search(r"--s\d\b", body)


def test_quotes_do_not_nest_brackets():
    assert (
        study2_design.quote("「うなりが聞こえる」とありましたが，本当です")
        == "「『うなりが聞こえる』とありましたが，本当です」"
    )
    assert study2_design.quote("静かです") == "「静かです」"


def test_each_method_step_is_short_and_has_no_internal_full_stop():
    ui = {"target_unit": "mention", "detail_fields": "cases_forms"}
    for method in study2_design.METHODS:
        for step in study2_design.method_steps(method, ui, True):
            assert "．" not in step["text"] and len(step["text"]) <= 60


def test_form_questions_show_whether_they_are_required():
    """質問紙の設問には，必須か任意かの印（need）を見出しに付ける．文の中の「（任意）」には頼らない.

    開閉する欄（details）の中の項目は，開く見出しに任意の印を付け，項目ごとには付けない.
    """
    templates = CSS.parents[1] / "templates"
    for name in (
        "p_intro.html",
        "p_rating.html",
        "p_profile.html",
        "p_reflection.html",
        "a_task.html",
        "j_task.html",
        "o_reflection.html",
    ):
        text = re.sub(
            r"<details.*?</details>",
            "",
            (templates / name).read_text(encoding="utf-8"),
            flags=re.S,
        )
        heads = re.findall(
            r"<legend[^>]*>.*?</legend>|<label for=[^>]*>.*?</label>", text
        )
        assert heads, name
        missing = [h for h in heads if "need(" not in h]
        assert not missing, (name, missing)
    for path in templates.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert "optional-tag" not in text and 'class="required"' not in text, path.name
