from review_study.materials.textseg import (
    Segment,
    bigram_overlap,
    check_coverage,
    normalize_for_storage,
    segment,
)


def test_splits_on_sentence_end_and_keeps_offsets():
    text = "静かです。夜でも気になりません。風量は三段階でした。"
    segs = segment(text)
    assert [s.text for s in segs] == [
        "静かです。",
        "夜でも気になりません。",
        "風量は三段階でした。",
    ]
    for s in segs:
        assert text[s.start : s.end] == s.text
    check_coverage(text, segs)


def test_does_not_split_inside_brackets():
    text = "取扱説明書（「強」と「弱」の切替。以上）に記載があります。"
    segs = segment(text)
    assert len(segs) == 1
    check_coverage(text, segs)


def test_newline_is_a_boundary_and_blank_lines_are_dropped():
    text = "良い点\n\n静かでした\n悪い点\n重いです"
    segs = segment(text)
    assert [s.text for s in segs] == ["良い点", "静かでした", "悪い点", "重いです"]
    check_coverage(text, segs)


def test_emoji_and_multibyte_offsets_are_codepoints():
    text = "最高でした🎉。買ってよかった。"
    segs = segment(text)
    assert segs[0].text == "最高でした🎉。"
    assert text[segs[0].start : segs[0].end] == segs[0].text
    assert segs[1].start == len("最高でした🎉。")
    check_coverage(text, segs)


def test_long_sentence_is_split_at_clause_marks():
    body = "とても長い説明が続きます" * 12
    text = f"{body[:60]}、{body[:60]}、{body[:40]}です。"
    segs = segment(text, max_chars=50)
    assert len(segs) > 1
    check_coverage(text, segs)
    assert "".join(s.text for s in segs) == text


def test_long_sentence_without_clause_marks_is_kept_whole():
    text = "あ" * 300 + "。"
    segs = segment(text, max_chars=50)
    assert len(segs) == 1
    check_coverage(text, segs)


def test_repeated_enders_stay_together():
    text = "これはすごい！！本当に。"
    segs = segment(text)
    assert segs[0].text == "これはすごい！！"


def test_normalize_keeps_fullwidth_and_removes_control_chars():
    text = "Ａ１　です" + chr(13) + chr(10) + "つぎ" + chr(7)
    out = normalize_for_storage(text)
    assert out == "Ａ１　です\nつぎ"


def test_check_coverage_detects_dropped_text():
    text = "あいうえお。かきくけこ。"
    bad = [Segment(0, 6, text[0:6])]
    try:
        check_coverage(text, bad)
    except ValueError as exc:
        assert "末尾" in str(exc)
    else:
        raise AssertionError("見逃した本文を検出できていない")


def test_bigram_overlap():
    assert bigram_overlap("連続再生時間", "連続再生時間は何時間か") == 1.0
    assert bigram_overlap("連続再生時間", "色はとても綺麗") == 0.0
