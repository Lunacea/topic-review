"""紙の「実験内容の説明と研究へのご協力のお願い」と「実験参加同意書」を作る.

文面は review_study.participants.consent（画面の同意と同じ）から取り，書式と連絡先は雛形の文書
（以前の実験で使った 実験説明書.docx）のものを使う．連絡先はリポジトリに置かないので，雛形から引き継ぐ．

使い方:
    uv run --package review-study python study/scripts/consent_docx.py 実験説明書.docx 出力先のフォルダ

owner（評価実験3と評価実験4の回答），buyer（評価実験4），survey（予備調査）の3つの文書を作る．
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from review_study.participants.consent import DOCUMENTS, RESEARCH_TITLE, Document

P = re.compile(r"<w:p[ >].*?</w:p>", re.S)
RUN = re.compile(r"<w:r[ >].*?</w:r>", re.S)
SDT = re.compile(r"<w:sdt>.*?</w:sdt>", re.S)


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _strip_ids(p: str) -> str:
    return re.sub(r' w14:(paraId|textId)="[^"]*"', "", p)


def set_text(p: str, text: str) -> str:
    """段落の書式（pPr，チェックボックス）を残し，文字を1つのランに置き換える."""
    sdts = SDT.findall(p)
    body = SDT.sub("\x00", p)
    runs = RUN.findall(body)
    rpr = ""
    if runs:
        m = re.search(r"<w:rPr>.*?</w:rPr>", runs[0], re.S)
        rpr = m.group(0) if m else ""
    new_run = f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(text)}</w:t></w:r>'
    for r in runs:
        body = body.replace(r, "", 1)
    head, tail = body.rsplit("</w:p>", 1)
    body = head + new_run + "</w:p>" + tail
    for s in sdts:
        body = body.replace("\x00", s, 1)
    return body


def build(template: Path, doc: Document, out: Path) -> None:
    work = Path(tempfile.mkdtemp())
    with zipfile.ZipFile(template) as z:
        z.extractall(work)
    path = work / "word" / "document.xml"
    x = path.read_text(encoding="utf-8")
    ps = P.findall(x)
    text = ["".join(re.findall(r"<w:t[^>]*>([^<]*)", p)) for p in ps]

    def find(prefix: str, start: int = 0) -> int:
        return next(i for i in range(start, len(ps)) if text[i].startswith(prefix))

    i_sec = find("研究の目的")
    i_break = next(i for i in range(i_sec, len(ps)) if 'w:type="page"' in ps[i])
    i_notes_h = find("留意事項")
    i_note0 = i_notes_h + 1
    i_contact = find("（連絡先）")
    i_note_end = max(i for i in range(i_note0, i_contact) if text[i].strip())
    i_form = find("実験参加同意書")
    i_items = find("説明を受けた項目", i_form)
    i_stmt = find("　私は", i_form)

    heading, body, blank = ps[i_sec], ps[find("画面上に表示")], ps[i_sec + 2]
    note_h, note_b = ps[i_note0], ps[i_note0 + 1]

    new: dict[int, str] = {}
    w = doc.word
    new[find("実験対象者")] = set_text(ps[find("実験対象者")], f"{w}参加者の方へ")
    new[find("実験内容の説明")] = set_text(ps[find("実験内容の説明")], doc.heading)
    t1 = find("レビュー文に対し")
    new[t1] = set_text(ps[t1], RESEARCH_TITLE[0])
    new[t1 + 1] = set_text(ps[t1 + 1], RESEARCH_TITLE[1])

    sec: list[str] = []
    for k, (h, paras) in enumerate(doc.sections):
        sec.append(_strip_ids(set_text(heading, h)))
        sec += [_strip_ids(set_text(body, para)) for para in paras]
        if k < len(doc.sections) - 1:
            sec.append(_strip_ids(blank))
    i_ask = i_break + 1
    ask = (
        f"{w}内容をご理解いただいたうえで，参加を承知してもよいとお思いの場合には，"
        f"以下の点に留意して「{doc.form_title}」に署名をお願いいたします．"
    )
    new[i_ask] = set_text(ps[i_ask], ask)

    notes: list[str] = []
    for h, b in doc.notes:
        notes.append(_strip_ids(set_text(note_h, h)))
        notes.append(_strip_ids(set_text(note_b, "　" + b)))

    i_grade = find("博士前期課程")
    new[i_grade] = ps[i_grade].replace("博士前期課程1年", "博士前期課程2年")
    i_mail = i_grade + 1
    new[i_mail] = ps[i_mail].replace("@s,iwate-pu", "@s.iwate-pu")

    new[i_form] = set_text(ps[i_form], doc.form_title)
    t2 = find("レビュー文に対し", i_form)
    new[t2] = set_text(ps[t2], RESEARCH_TITLE[0])
    new[t2 + 1] = set_text(ps[t2 + 1], RESEARCH_TITLE[1])
    items = [i for i in range(i_items + 1, i_stmt) if "w14:checkbox" in ps[i]]
    assert len(items) == len(doc.consent_items), "雛形の項目の数が違う"
    for n, (i, label) in enumerate(zip(items, doc.consent_items, strict=True), 1):
        new[i] = set_text(ps[i], f"\t{n}. {label}")
    new[i_stmt] = set_text(ps[i_stmt], "　" + doc.statement)

    pieces = P.split(x)
    assert len(pieces) == len(ps) + 1
    gaps = pieces[1:-1] + [""]  # gaps[i] は ps[i] の後ろ（ブックマークの終わりなど）

    out_ps: list[str] = []
    i = 0
    while i < len(ps):
        if i in (i_sec, i_note0):
            last = i_break - 1 if i == i_sec else i_note_end
            assert not "".join(gaps[i:last]).strip(), (
                "置き換える範囲に段落以外の要素がある"
            )
            out_ps += sec if i == i_sec else notes
            out_ps.append(gaps[last])
            i = last + 1
            continue
        out_ps.append(new.get(i, ps[i]) + gaps[i])
        i += 1

    path.write_text(pieces[0] + "".join(out_ps) + pieces[-1], encoding="utf-8")

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(work.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(work).as_posix())
    shutil.rmtree(work)


NAMES = {
    "owner": "実験説明書_評価実験3（使用経験の投稿と回答）.docx",
    "buyer": "実験説明書_評価実験4（質問の作成）.docx",
    "survey": "調査説明書_予備調査（知りたいことの書き出し）.docx",
}


def main() -> None:
    template, outdir = Path(sys.argv[1]), Path(sys.argv[2])
    for key, doc in DOCUMENTS.items():
        out = outdir / NAMES[key]
        build(template, doc, out)
        print(out)


if __name__ == "__main__":
    main()
