"""予備審査スライドを，公開ゼミナール発表スライド0807.pptx をテンプレートとして生成する．

使い方：uv run --no-project --with python-pptx python build.py
テンプレートの表紙・目次のスライドを残して書き換え，残りのスライドを削除してから，
テンプレートのレイアウト「3-a.章タイトル+コンテンツ」で本文と付録のスライドを追加する．
"""
import copy
import json
import re
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

D = Path(__file__).resolve().parent
ROOT = D.parents[3]
TEMPLATE = ROOT / "公開ゼミナール発表スライド0807.pptx"
FIG = ROOT / "docs/manuscripts/thesis/figures"
TREF = {int(k): v for k, v in json.loads((D / "thesis-refs.json").read_text(encoding="utf-8")).items()}
OUT = D / "preliminary-exam.pptx"

prs = Presentation(TEMPLATE)
LAYOUT = next(l for l in prs.slide_layouts if l.name.startswith("3-a"))
tpl_slides = list(prs.slides)
# footer and slide number of a content slide in the template (the layout does not copy them)
FOOTER_ELMS = [copy.deepcopy(sh._element) for sh in tpl_slides[2].shapes
               if sh.is_placeholder and sh.placeholder_format.idx in (11, 12)]

# ---------------------------------------------------------------- references
# numbered in order of first appearance across the deck, written as footnotes "n)" like the template
SHORT_ORDER = [1, 3, 4, 7, 6, 19, 24, 37, 20, 25, 27, 35, 38, 41, 42, 11, 40, 5, 43, 44, 45, 46]
REFNO = {n: i + 1 for i, n in enumerate(SHORT_ORDER)}
MAIN_REFS = SHORT_ORDER[:15]
APPX_REFS = SHORT_ORDER[15:]


def ref(*ns):
    return "".join(f"{REFNO[n]})" for n in ns)


# ---------------------------------------------------------------- drawing helpers
def theme(fill_or_font, color):
    fill_or_font.theme_color = color


def text_box(sl, x, y, w, h, runs, size=18, bold=False, color=MSO_THEME_COLOR.TEXT_1, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP, bullet=False):
    """runs: str or list of paragraphs; a paragraph is a str or a list of (text, {opts})."""
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    tf.vertical_anchor = anchor
    paras = runs if isinstance(runs, list) else [runs]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if bullet:
            set_bullet(p)
            p.space_after = Pt(6)
        parts = para if isinstance(para, list) else [(para, {})]
        for txt, o in parts:
            add_run(p, txt, size=o.get("size", size), bold=o.get("bold", bold), color=o.get("color", color),
                    rgb=o.get("rgb"))
    return tb


def add_run(p, txt, size=18, bold=False, color=MSO_THEME_COLOR.TEXT_1, rgb=None):
    # footnote markers like "1)" written as ⁽ⁿ⁾ are handled by marking "§n)§" in the text
    chunks = txt.split("§")
    for k, ch in enumerate(chunks):
        if not ch:
            continue
        r = p.add_run()
        r.text = ch
        r.font.size = Pt(size if k % 2 == 0 else max(size * 0.6, 9))
        r.font.bold = bold
        if rgb:
            r.font.color.rgb = rgb
        else:
            r.font.color.theme_color = color
        if k % 2 == 1:
            r.font._rPr.set("baseline", "30000")


def set_bullet(p):
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", str(Inches(0.28)))
    pPr.set("indent", str(-Inches(0.28)))
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum"):
        for e in pPr.findall(qn(tag)):
            pPr.remove(e)
    bu = pPr.makeelement(qn("a:buChar"), {"char": "◆"})
    pPr.append(bu)


def rect(sl, x, y, w, h, fill=MSO_THEME_COLOR.BACKGROUND_1, line=None, shape=MSO_SHAPE.RECTANGLE):
    s = sl.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.theme_color = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.theme_color = line
        s.line.width = Pt(1.25)
    s.shadow.inherit = False
    s.text_frame.text = ""
    return s


def cell(sl, x, y, w, h, txt, fill=MSO_THEME_COLOR.BACKGROUND_1, size=16, bold=False, color=MSO_THEME_COLOR.TEXT_1,
         align=PP_ALIGN.LEFT, line=None):
    s = rect(sl, x, y, w, h, fill, line)
    tf = s.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.1)
    tf.margin_top = tf.margin_bottom = Inches(0.03)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    lines = txt.split("\n")
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        add_run(p, ln, size=size, bold=bold, color=color)
    return s


def head(sl, x, y, w, h, txt, size=16, align=PP_ALIGN.CENTER):
    return cell(sl, x, y, w, h, txt, fill=MSO_THEME_COLOR.ACCENT_1, size=size, bold=True,
                color=MSO_THEME_COLOR.BACKGROUND_1, align=align)


def grid(sl, headers, rows, x, y, widths, row_h=0.55, size=15, head_h=0.45, highlight=(), first_bold=True):
    gap = 0.04
    xs = [x]
    for w in widths[:-1]:
        xs.append(xs[-1] + w + gap)
    for j, hd in enumerate(headers):
        head(sl, xs[j], y, widths[j], head_h, hd, size=size)
    for i, row in enumerate(rows):
        yy = y + head_h + gap + i * (row_h + gap)
        hl = i in highlight
        for j, v in enumerate(row):
            fill = MSO_THEME_COLOR.ACCENT_3 if hl and j == 0 else MSO_THEME_COLOR.BACKGROUND_1
            cell(sl, xs[j], yy, widths[j], row_h, v, fill=fill, size=size, bold=(j == 0 and first_bold) or hl)
    return y + head_h + gap + len(rows) * (row_h + gap)


def arrow(sl, x1, y1, x2, y2):
    c = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.theme_color = MSO_THEME_COLOR.TEXT_1
    c.line.width = Pt(2)
    ln = c.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle"}))
    return c


def steps(sl, items, x, y, w, h, focus=()):
    """横に並べた段階．items: [(見出し, 説明)]"""
    n, gap = len(items), 0.38
    bw = (w - gap * (n - 1)) / n
    for i, (t, d) in enumerate(items):
        xx = x + i * (bw + gap)
        f = i in focus
        head_fill = MSO_THEME_COLOR.ACCENT_3 if f else MSO_THEME_COLOR.ACCENT_1
        cell(sl, xx, y, bw, 0.62, t, fill=head_fill, size=16 if n > 3 else 17, bold=True,
             color=MSO_THEME_COLOR.TEXT_1 if f else MSO_THEME_COLOR.BACKGROUND_1, align=PP_ALIGN.CENTER)
        cell(sl, xx, y + 0.66, bw, h - 0.66, d, size=15)
        if i < n - 1:
            arrow(sl, xx + bw + 0.04, y + h / 2, xx + bw + gap - 0.04, y + h / 2)


def picture(sl, path, x, y, w, h, top=False):
    from PIL import Image
    iw, ih = Image.open(path).size
    q = min(w / iw, h / ih)
    pw, ph = iw * q, ih * q
    py = y if top else y + (h - ph) / 2
    sl.shapes.add_picture(str(path), Inches(x + (w - pw) / 2), Inches(py), Inches(pw), Inches(ph))
    return x + (w - pw) / 2, py, pw, ph


def figure(sl, file, caption, x, y, w, h, base=FIG, size=12):
    px, py, pw, ph = picture(sl, base / file, x, y, w, h - 0.38)
    text_box(sl, x, py + ph + 0.04, w, 0.34, caption, size=size, align=PP_ALIGN.CENTER)


def pending(sl, txt, x, y, w, h):
    s = rect(sl, x, y, w, h, fill=MSO_THEME_COLOR.BACKGROUND_2, line=MSO_THEME_COLOR.ACCENT_4)
    s.line.dash_style = 4
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    add_run(p, txt, size=16, bold=True, color=MSO_THEME_COLOR.ACCENT_4)


def note(sl, txt, x, y, w, h=0.4, size=13):
    return text_box(sl, x, y, w, h, txt, size=size)


# ---------------------------------------------------------------- slides
def text_width(t):
    """全角1，半角0.5として幅を数える"""
    return sum(0.5 if ord(c) < 0x2000 else 1 for c in t)


def short_cite(n):
    t = TREF[n]
    au = re.split(r"[：:]", t, 1)[0]
    year = re.findall(r"((?:19|20)\d\d)", t)[-1]
    if re.search(r"[A-Za-z]", au):
        first = au.split(",")[0]
        many = au.count(",") > 1 or " and " in au
        return f"{first}{' et al.' if many and au.count(',') > 3 else (' and ' + au.split(' and ')[-1].split(',')[0] if many else '')} ({year})"
    names = re.split(r"[，,・]", au)
    return f"{names[0]}{'ら' if len(names) > 2 else ('・' + names[1] if len(names) == 2 else '')}（{year}）"


def footnotes(ph, cites):
    """テンプレートと同じ「n) 書誌」の脚注．収まらない場合は略記にし，書誌は参考文献のスライドに示す"""
    full = [f"{REFNO[n]}) {TREF[n]}" for n in cites]
    lines = sum(-(-int(text_width(f) * 2) // 180) for f in full)
    tf = ph.text_frame
    bp = tf._txBody.bodyPr
    for e in list(bp):
        bp.remove(e)
    bp.set("anchor", "b")
    ph.left, ph.top, ph.width, ph.height = Inches(0.24), Inches(6.45), Inches(10.4), Inches(0.62)
    if lines <= 3:
        paras = full
    else:
        paras = ["　".join(f"{REFNO[n]}) {short_cite(n)}" for n in cites) + "（書誌は参考文献のスライド）"]
    for i, t in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = t
        for r in p.runs:
            r.font.size = Pt(8)


def new_slide(chapter, section, message, cites=(), notes=""):
    sl = prs.slides.add_slide(LAYOUT)
    for e in FOOTER_ELMS:
        sl.shapes._spTree.append(copy.deepcopy(e))
    for ph in sl.placeholders:
        idx = ph.placeholder_format.idx
        if idx == 16:
            ph.text_frame.text = chapter
        elif idx == 18:
            if text_width(section) > 30:
                print("WARN section too long:", section)
            ph.text_frame.text = section
        elif idx == 17:
            w = text_width(message)
            size = 24 if w <= 35 else 20
            if w > 42:
                print("WARN message too long:", section, message)
            ph.text_frame.text = message
            for r in ph.text_frame.paragraphs[0].runs:
                r.font.size, r.font.bold = Pt(size), True
        elif idx == 21:
            if cites:
                footnotes(ph, cites)
            else:
                ph._element.getparent().remove(ph._element)
    if notes:
        sl.notes_slide.notes_text_frame.text = notes
    return sl


LR = "レビュアーや潜在的レビュアー"
C1, C2, C3, C4, C5, C6 = ("01 はじめに", "02 既存のレビューシステムと課題", "03 関連研究と本研究の位置づけ",
                          "04 提案システムと実装", "05 生成した質問の候補の精度", "06 評価計画と今後の予定")
CZ, CA = "公開ゼミナールでの指摘への対応", "Appendix"

# ---------------- 表紙（テンプレートの1枚目を書き換える）
s1 = tpl_slides[0]
for ph in s1.placeholders:
    idx = ph.placeholder_format.idx
    tf = ph.text_frame
    if idx == 11:
        tf.text = "修士論文 予備審査"
    elif idx == 13:
        tf.text = "2026/○/○"
    elif idx == 15:
        lines = ["選択式の投稿により", "双方向のコミュニケーションを活性化する", "オンラインカスタマーレビューシステム"]
        p = tf.paragraphs[0]
        r0 = p.runs[0]._r
        for e in list(p._p):
            if e.tag in (qn("a:r"), qn("a:br")):
                p._p.remove(e)
        end = p._p.find(qn("a:endParaRPr"))
        for k, ln in enumerate(lines):
            if k:
                br = p._p.makeelement(qn("a:br"), {})
                br.append(copy.deepcopy(r0.find(qn("a:rPr"))))
                end.addprevious(br)
            r = copy.deepcopy(r0)
            r.find(qn("a:t")).text = ln
            r.find(qn("a:rPr")).set("sz", "4000")
            end.addprevious(r)
    elif idx == 14:
        pass  # 所属と指導教員はテンプレートのまま（【要確認】）

# ---------------- 目次（テンプレートの2枚目を書き換える）
s2 = tpl_slides[1]
INDEX = [("はじめに", 3), ("既存のレビューシステムと課題", 12), ("関連研究と本研究の位置づけ", 16),
         ("提案システムと実装", 20), ("生成した質問の候補の精度", 29), ("評価計画と今後の予定", 32)]
name_idx, page_idx = [13, 21, 24, 27, 30, 33], [19, 22, 25, 28, 31, 34]
for ph in s2.placeholders:
    idx = ph.placeholder_format.idx
    if idx in name_idx:
        k = name_idx.index(idx)
        r = ph.text_frame.paragraphs[0].runs[0]
        r.text = INDEX[k][0]
        for rr in ph.text_frame.paragraphs[0].runs[1:]:
            rr._r.getparent().remove(rr._r)
    elif idx in page_idx:
        k = page_idx.index(idx)
        r = ph.text_frame.paragraphs[0].runs[0]
        r.text = f"P.{INDEX[k][1]}"
        for rr in ph.text_frame.paragraphs[0].runs[1:]:
            rr._r.getparent().remove(rr._r)
for sh in s2.shapes:
    if not sh.is_placeholder and sh.has_text_frame and "参考文献" in sh.text_frame.text:
        r = sh.text_frame.paragraphs[0].runs[0]
        r.text = "公開ゼミナールでの指摘への対応 / 参考文献"
        for rr in sh.text_frame.paragraphs[0].runs[1:]:
            rr._r.getparent().remove(rr._r)

# ---------------- テンプレートの3枚目以降を削除する
sldIdLst = prs.slides._sldIdLst
for sld in list(sldIdLst)[2:]:
    rId = sld.get(qn("r:id"))
    prs.part.drop_rel(rId)
    sldIdLst.remove(sld)

# ================================================================ 01 はじめに
sl = new_slide(C1, "1.1 研究背景", "使用経験のある第三者のレビューが購入前の重要な情報源になっている", [1, 3])
text_box(sl, 0.3, 2.1, 5.6, 4.2, [
    "ECでは，使用して初めて分かる商品の性質を購入前に確かめにくい",
    "国内BtoC-EC市場は拡大している（図1）",
    f"一般人によるレビューは，販売事業者の情報より信頼される（図2）§{ref(1)}§",
    f"購入時にレビューを参考にする者は86.4%§{ref(3)}§"], size=18, bullet=True)
figure(sl, "fig_market.png", f"図1　国内BtoC-EC市場規模の推移§{ref(1)}§", 6.1, 2.0, 3.2, 4.4)
figure(sl, "fig_trust.png", f"図2　情報の信頼度§{ref(1)}§", 9.4, 2.0, 3.2, 4.4)

sl = new_slide(C1, "1.2 レビューシステムと関係者", "レビューシステムには4つの立場の者が関わる",
               notes="潜在的レビュアーは，使ったけれどレビューを書いていない人です．本研究で重要な立場です．")
note(sl, "レビューシステム：商品を使用した者が投稿したレビュー（評価点と本文）を商品ページに表示する機能", 0.3, 2.0, 12.2, 0.4, 16)
grid(sl, ["立場", "定義"], [["販売事業者", "商品ページで商品を提示し，その説明を行う事業者"],
                          ["レビュアー", "商品を使用した経験を持ち，その経験をレビューとして投稿した者"],
                          ["潜在的レビュアー", "商品を使用した経験を持つが，レビューを投稿していない者"],
                          ["閲覧者", "商品をまだ購入していないが，購入する可能性があり，商品ページを閲覧する者"]],
     0.3, 2.5, [2.6, 9.5], row_h=0.55, size=16, highlight=(2,))
note(sl, "閲覧者は，レビューを読んでレビュアーから使用経験に基づく情報を得る", 0.3, 5.75, 12.2, 0.4, 17)

sl = new_slide(C1, "1.3 課題の概要（1/2）", "課題(1) レビューの偏り：レビューの経験は全体の経験を代表するとは限らない", [4])
steps(sl, [("投稿する者の偏り", f"レビュアーは商品を使用した者の一部で，強い満足や不満を持つ者に偏る§{ref(4)}§"),
           ("文章を作成する負担", "レビュー本文を書く負担も，偏りの一因となりうる"),
           ("全体を代表しない", f"レビューの経験は，{LR}全体の経験を代表するとは限らない"),
           ("確かめる機能がない", f"ほかの{LR}もその経験をしたかを示す機能はない")], 0.3, 2.2, 12.2, 3.4, focus=(3,))

sl = new_slide(C1, "1.3 課題の概要（2/2）", "課題(2) レビューの一方向性：個々の記述について，情報が一方向に伝わる", [7, 6])
steps(sl, [("記述が足りない・ない", "何を書くかはレビュアーに委ねられ，知りたい情報の記述が不十分，またはどのレビューにもない"),
           ("どこかを示せない", "「参考になった」投票はレビュー全体が対象で，どの記述を詳しく知りたいかを示せない"),
           ("尋ねにくい", f"尋ねるには知りたいことを質問文で説明する必要があるが，明確な質問として表せるとは限らない§{ref(7, 6)}§")],
      0.3, 2.2, 12.2, 3.4, focus=(1,))

sl = new_slide(C1, "1.4 直接関連する代表的な先行研究", "近い研究はあるが，記述箇所を起点に回答を得ることは扱われていない", [19, 24, 37])
grid(sl, ["課題", "先行研究", "残っていること"], [
    ["課題(1)", f"レビューの投稿を依頼すると，評価点の極端な値への偏りが小さくなる§{ref(19)}§", "レビュー全体の評価点が対象．記述箇所ごとの経験は扱わない"],
    ["課題(2)", f"商品説明やレビューの抜粋から質問の候補を生成し，品質を評価§{ref(24)}§", "どの記述を用いるかを質問する者は指定しない．回答から必要な情報が得られるかは評価しない"],
    ["学部の研究", f"文ごとの選択式リアクション§{ref(37)}§", "リアクションの意味が立場で異なりうる．詳しく知りたいことに答える仕組みがない"]],
     0.3, 2.05, [1.7, 5.2, 5.2], row_h=1.0, size=15)
note(sl, "詳しくは3章（P.16〜19）", 0.3, 5.85, 6, 0.35, 13)

sl = new_slide(C1, "1.5 研究目的", "目的", notes="公開ゼミナールで，ゴールが分かりづらいとの指摘を受けました．目的は，閲覧者が何をできるようになるかで書いています．")
cell(sl, 0.3, 2.1, 12.2, 1.55, "レビューを介した情報の伝わり方を双方向にすることを目指し，閲覧者が，レビューだけでは得られない使用経験に基づく情報を，レビュアーだけでなく潜在的レビュアーからも，少ない負担で得られるようにする",
     size=20, bold=True)
text_box(sl, 0.3, 3.95, 12.2, 0.5, "提案：記述箇所や商品属性を介して，経験の回答と質問ができるレビューシステム", size=20, bold=True,
         color=MSO_THEME_COLOR.ACCENT_1)
note(sl, "記述箇所：レビューのうち1つの商品属性について述べた部分", 0.3, 4.6, 12.2, 0.4, 16)

sl = new_slide(C1, "1.6 課題と提案機能の対応", "課題(1)には機能A・B，課題(2)には機能C・Dで対応する")
grid(sl, ["課題", "機能", "利用する者"], [["(1) レビューの偏り", "A：経験が一致するかの集計を提示する機能", "閲覧者"],
                                     ["", "B：経験が一致するかを回答する機能", LR],
                                     ["(2) レビューの一方向性", "C：記述箇所や商品属性についての質問に回答する機能", LR],
                                     ["", "D：質問の候補を生成する機能", "閲覧者"]],
     0.3, 2.05, [3.0, 6.2, 2.9], row_h=0.62, size=16)
note(sl, "機能Bは偏りの一因となりうる文章を作成する負担を，機能Dは知りたい情報を質問文で説明する負担を軽減することを目指す", 0.3, 5.35, 12.2, 0.7, 15)

sl = new_slide(C1, "1.7 研究の流れ", "研究全体の流れ", [37])
rows = [("学部", f"センテンス単位での選択式リアクションによるレビュー評価§{ref(37)}§", "発表済"),
        ("修士", "記述箇所ごとの経験の回答と集計（機能A・B）", "実装済"),
        ("修士", "記述箇所などを起点にした質問の作成と回答（機能C・D）", "実装済"),
        ("今後", "評価実験1・2，修士論文", "実験・評価中")]
subs = ["リアクションの意味が立場で異なりうる．詳しく知りたいことに答える仕組みがない", "", "質問の候補の精度を確認（予備審査まで）"]
for i, (a, b, c) in enumerate(rows):
    y = 2.0 + i * 1.08
    cell(sl, 0.3, y, 1.5, 0.55, a, fill=MSO_THEME_COLOR.ACCENT_1 if i < 3 else MSO_THEME_COLOR.BACKGROUND_1, size=16,
         bold=True, color=MSO_THEME_COLOR.BACKGROUND_1 if i < 3 else MSO_THEME_COLOR.TEXT_1, align=PP_ALIGN.CENTER)
    cell(sl, 1.9, y, 8.3, 0.55, b, fill=MSO_THEME_COLOR.ACCENT_1, size=16, bold=True, color=MSO_THEME_COLOR.BACKGROUND_1)
    cell(sl, 10.3, y, 2.2, 0.55, c, fill=MSO_THEME_COLOR.ACCENT_3, size=15, bold=True, align=PP_ALIGN.CENTER)
    if i < 3 and subs[i]:
        note(sl, subs[i], 2.3, y + 0.6, 9.5, 0.4, 14)
note(sl, "【要確認】各段階の時期と状態", 0.3, 6.05, 6, 0.35, 13)

sl = new_slide(C1, "1.8 発表論文", "発表済みの論文と発表予定")
grid(sl, ["状態", "発表"], [
    ["発表済", "佐々木 海地，佐藤 究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7（2026年1月）"],
    ["発表予定", "情報処理学会 第130回CN研究会（CDS・DCC合同），2027年1月21〜22日（原稿の締切：2026年12月18日）"],
    ["【要確認】", "そのほかに申し込んだ，または予定している研究会・大会"]], 0.3, 2.05, [2.0, 10.1], row_h=1.0, size=15)

# ================================================================ 02 既存のレビューシステムと課題
sl = new_slide(C2, "2.1 既存のレビューシステムの機能", "リアクションは全体が対象で，生成AIも既存の情報の範囲で答える",
               notes="図3と図4はAmazonの公式発表の画像です．")
grid(sl, ["分類", "主な機能"], [["レビューの投稿とリアクション", "評価点と本文の投稿，「参考になった」投票，コメント，販売事業者による返信"],
                              ["既存の情報の提示", "評価点の分布と絞り込み，生成AIによる要約と商品属性による絞り込み，ショッピングアシスタント"],
                              ["商品Q&A", "質問の投稿と回答，回答できる者への通知，販売事業者の担当者向けの回答案の生成"]],
     0.3, 2.0, [2.6, 5.0], row_h=1.0, size=14)
note(sl, "投票，コメント，返信はいずれもレビュー全体が対象（全体はAppendix A2）", 0.3, 5.75, 7.6, 0.4, 13)
figure(sl, "fig_amazon.png", "図3　要約と商品属性の表示", 8.15, 1.95, 2.15, 4.45, size=10)
figure(sl, "fig_rufus.png", "図4　ショッピングアシスタント", 10.35, 1.95, 2.15, 4.45, size=9)

sl = new_slide(C2, "2.2 既存のレビューシステムにおける情報伝達", "レビューを介した情報は主にレビュアーから閲覧者へ流れる")
figure(sl, "fig_flow.png", "図5　既存のレビューシステムにおける関係者間の情報伝達", 0.3, 1.95, 5.6, 4.5)
text_box(sl, 6.2, 2.1, 6.3, 4.2, [
    "潜在的レビュアーの評価点，閲覧者の投票は，伝える内容があらかじめ用意された選択肢に限られる（破線）",
    "これらはレビュー全体に対する評価の程度しか伝えられない",
    "商品Q&Aは双方向だが，質問も回答も文章で作成する必要がある"], size=17, bullet=True)

sl = new_slide(C2, "2.3 課題(1)の詳細：レビューの偏り", "具体的な経験を伝える手段は，いずれも文章の作成を伴う", [4])
text_box(sl, 0.3, 2.05, 12.2, 3.9, [
    f"評価点の分布はJ字型：本，DVD，ビデオで評価点4以上が78%，73%，72%§{ref(4)}§（投稿する者の割合はAppendix A5）",
    "文章を伴わない評価点では，具体的な経験は伝えられない",
    "具体的な経験を伝える手段（レビュー本文，商品Q&Aの回答，コメント）は，いずれも文章の作成を伴う",
    "回答を支援する機能は，販売事業者の担当者向けに限られる（調査した範囲）",
    "評価点の分布や要約は投稿済みのレビューの傾向に限られ，潜在的レビュアーの経験を含まない"], size=17, bullet=True)

sl = new_slide(C2, "2.4 課題(2)の詳細：レビューの一方向性", "何について知りたいかを，質問文だけで説明する必要がある", [20])
text_box(sl, 0.3, 2.05, 12.2, 3.9, [
    f"要約やショッピングアシスタントは既存の情報の範囲に限られる§{ref(20)}§",
    "答えがなければ，商品Q&Aで新たに尋ねる必要がある",
    "質問を，きっかけとなったレビューの記述と対応づける機能がない",
    "何について知りたいかを質問文だけで説明する必要があり，前提が書かれなければ，回答する者は推測して答える"], size=17, bullet=True)

# ================================================================ 03 関連研究と本研究の位置づけ
sl = new_slide(C3, "3.1 投稿されるレビューの偏り", "いずれも評価点の分布が対象", [4, 19])
grid(sl, ["研究", "内容", "本研究との違い"], [
    [f"Huら§{ref(4)}§", "評価点のJ字型の分布．購入と投稿の2つの段階で偏りが生じる", "記述箇所の内容がほかの者にも当てはまるかは扱わない"],
    [f"Karaman§{ref(19)}§", "レビューの投稿の依頼で，評価点の極端な値への偏りが小さくなる", "レビュー全体の投稿を依頼．個々の記述箇所の内容について回答は得ない"]],
     0.3, 2.05, [2.2, 5.0, 4.9], row_h=1.1, size=15)

sl = new_slide(C3, "3.2 質問の作成支援", "質問する者が記述を指定して候補を作る研究は見つからなかった", [7, 6, 24, 25, 27],
               notes="Vedulaらもレビューの抜粋を使いますが，どの記述を使うかを質問する人が選ぶわけではありません．")
end = grid(sl, ["研究", "内容"], [
    [f"Taylor§{ref(7)}§，Belkinら§{ref(6)}§", "知りたい情報を最初から質問として表せないことがある"],
    [f"Vedulaら§{ref(24)}§，Kuziら§{ref(25)}§", "買い物や検索で質問の候補を生成し，品質を評価．Vedulaらの入力にはレビューの抜粋も含まれるが，抜粋はシステム側が用意したもの"],
    [f"Zamaniら§{ref(27)}§", "検索で明確化質問と回答の候補を提示"]], 0.3, 1.95, [3.2, 8.9], row_h=0.72, size=14)
cell(sl, 0.3, end + 0.05, 12.2, 0.5, "いずれもシステムが用いる質問．回答から必要な情報が得られるかは評価しない", fill=MSO_THEME_COLOR.ACCENT_3,
     size=15, bold=True)

sl = new_slide(C3, "3.3 既存の情報による回答と記述の単位", "既存の情報の範囲，投稿済みのレビュー，届ける相手の選び方が対象", [20, 35, 37, 38])
grid(sl, ["研究", "内容", "本研究との違い"], [
    [f"Rozenら§{ref(20)}§", "商品情報やレビューなど既存の情報で質問に答える", "既存の情報の範囲にとどまる"],
    [f"喩・牛尼§{ref(35)}§", "商品属性ごとに，ほかのレビューの支持・不支持の比率を示す", "投稿済みのレビューだけが対象"],
    [f"佐々木・佐藤§{ref(37)}§", "文ごとの選択式リアクション", "投稿済みのレビューへの反応．経験の一致は尋ねない"],
    [f"Horowitz・Kamvar§{ref(38)}§", "質問を，回答できる者に届ける質問ルーティング", "届ける相手の選び方が対象．本研究は扱わない"]],
     0.3, 1.95, [2.8, 5.0, 4.3], row_h=0.66, size=14)

sl = new_slide(C3, "3.4 本研究の位置づけ", "閲覧者が指定した起点を介して回答を得て，回答から得られる情報で評価する", [19, 37, 38, 4, 35, 20, 24, 25],
               notes="レビューから質問を作ること自体は先行研究にもあります．違いは，閲覧者が起点を指定し，その起点を介して回答を得て，回答から得られる情報で評価することです．")
cw, X, Y = [1.9, 3.4, 3.4, 3.4], 0.3, 1.95
xs = [X]
for w in cw[:-1]:
    xs.append(xs[-1] + w + 0.04)
for j, h in enumerate(["", "レビュー全体", "レビューの一部（文・商品属性・記述箇所）", "質問"]):
    if j:
        head(sl, xs[j], Y, cw[j], 0.48, h, size=14)
cells = [["新たにデータを得る", [f"投稿の依頼§{ref(19)}§"], [f"文ごとのリアクション§{ref(37)}§", "★本研究：機能A・B"], [f"質問ルーティング§{ref(38)}§", "★本研究：機能C・D"]],
         ["既存のデータを用いる", [f"評価点の分布の偏り§{ref(4)}§"], [f"商品属性ごとの集計§{ref(35)}§"], [f"既存の情報による回答§{ref(20)}§", f"質問の候補の生成§{ref(24, 25)}§"]]]
for i, row in enumerate(cells):
    y = Y + 0.52 + i * 1.78
    for j, c in enumerate(row):
        if j == 0:
            head(sl, xs[0], y, cw[0], 1.74, c, size=14)
            continue
        rect(sl, xs[j], y, cw[j], 1.74)
        for k, e in enumerate(c):
            star = e.startswith("★")
            cell(sl, xs[j] + 0.12, y + 0.14 + k * 0.78, cw[j] - 0.24, 0.62, e.replace("★", ""),
                 fill=MSO_THEME_COLOR.ACCENT_3 if star else MSO_THEME_COLOR.BACKGROUND_2, size=14, bold=star)
note(sl, "修士論文の図12の簡略版", 0.3, 6.05, 6, 0.35, 12)

# ================================================================ 04 提案システムと実装
sl = new_slide(C4, "4.1 記述箇所", "レビューを文ではなく商品属性ごとに区切る")
text_box(sl, 0.3, 2.05, 6.6, 4.0, [
    "記述箇所：レビューのうち1つの商品属性について述べた部分",
    "1つの文で複数の商品属性に触れる → 商品属性ごとに分ける",
    "1つの商品属性について複数の文で述べる → まとめて1つの記述箇所にする",
    "商品属性の一覧には，どのレビューにも記述がない商品属性も含める"], size=17, bullet=True)
head(sl, 7.3, 2.1, 5.2, 0.5, "例：掃除機のレビュー", size=15, align=PP_ALIGN.LEFT)
for k, (ln, f) in enumerate([("吸引力は十分．", None), ("ごみ捨ては簡単．", MSO_THEME_COLOR.ACCENT_2),
                             ("音は少し大きい．", None)]):
    cell(sl, 7.3, 2.66 + k * 0.56, 5.2, 0.52, ln, fill=f or MSO_THEME_COLOR.BACKGROUND_1, size=17)
note(sl, "黄色：「ごみ捨て」についての記述箇所", 7.3, 4.4, 5.2, 0.35, 13)

sl = new_slide(C4, "4.2 提案システムにおける情報伝達", "閲覧者からレビュアーや潜在的レビュアーへも情報が伝わる")
figure(sl, "fig_proposal.png", "図13　提案システムにおける関係者間の情報伝達", 0.3, 1.95, 5.5, 4.5)
text_box(sl, 6.1, 2.1, 6.4, 4.2, [
    "色付きの太線：図5に対して新たに加わる，または内容が変わる矢印",
    "加わるもの：記述箇所への回答と集計，記述箇所や商品属性を起点にした質問",
    "文章を入力するのは，閲覧者が候補を修正・自作する場合と，質問に回答する場合だけ（Appendix A4）"], size=17, bullet=True)

sl = new_slide(C4, "4.3 機能A・B（1/2）", "経験が一致するかの回答と集計")
picture(sl, D / "fig14a.png", 0.9, 1.95, 11.0, 2.75)
note(sl, "図14(a)　機能Bと機能Aの流れ（掃除機の例）", 0.3, 4.72, 12.2, 0.35, 12).text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
head(sl, 0.3, 5.15, 6.0, 0.45, "機能B（レビュアーや潜在的レビュアー）", size=14)
cell(sl, 0.3, 5.62, 6.0, 0.62, "記述箇所ごとに，自身の使用経験と一致するかを選択式で回答", size=14)
head(sl, 6.5, 5.15, 6.0, 0.45, "機能A（閲覧者）", size=14)
cell(sl, 6.5, 5.62, 6.0, 0.62, "その集計を，記述箇所とともに閲覧者に提示", size=14)

sl = new_slide(C4, "4.3 機能A・B（2/2）", "回答の意味を一つに定め，ほかの者の回答の影響を避ける", [41, 42])
grid(sl, ["設計", "根拠"], [
    ["選択肢は，記述箇所の内容を表す文と反対の内容を表す文（「一致しますか」と尋ねない）", f"同意を問う形式より，内容に即した選択肢のほうが回答の質が高い§{ref(41)}§"],
    ["回答する前には集計結果を見せない", f"先に見たほかの者の評価が，後の評価に影響しうる§{ref(42)}§"],
    ["「経験していない・覚えていない」の選択肢", "経験がない者に一致・不一致を答えさせない"]], 0.3, 2.05, [6.0, 6.1], row_h=0.95, size=15)

sl = new_slide(C4, "4.4 機能C・D（1/2）", "閲覧者が示した起点から質問の候補を作り，起点とともに尋ねる")
picture(sl, D / "fig14b.png", 1.4, 1.95, 10.0, 2.85)
note(sl, "図14(b)　機能Dと機能Cの流れ（掃除機の例）", 0.3, 4.82, 12.2, 0.35, 12).text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
head(sl, 0.3, 5.2, 6.0, 0.45, "機能D（閲覧者）", size=14)
cell(sl, 0.3, 5.67, 6.0, 0.62, "示した記述箇所や指定した商品属性を起点に質問の候補を生成．閲覧者が選択・修正して確定", size=13)
head(sl, 6.5, 5.2, 6.0, 0.45, "機能C（レビュアーや潜在的レビュアー）", size=14)
cell(sl, 6.5, 5.67, 6.0, 0.62, "確定した質問を，起点とともに提示して回答を得る", size=13)

sl = new_slide(C4, "4.4 機能C・D（2/2）", "候補は閲覧者が確定し，起点を示して質問の前提を伝える", [27, 7])
grid(sl, ["設計", "根拠"], [
    ["候補は閲覧者が確認・修正してから確定する", f"候補がクリックされたことは，利用者の意図だけでは説明できない§{ref(27)}§．候補が知りたい情報を正確に表すとは限らない"],
    ["質問とともに起点の記述箇所や商品属性を提示する", "何についての質問かを伝え，回答する者が前提を推測する必要を減らす"],
    ["質問の候補を示す", f"知りたい情報を最初から明確な質問として表せるとは限らない§{ref(7)}§"]], 0.3, 2.05, [5.0, 7.1], row_h=0.95, size=15)

sl = new_slide(C4, "4.5 システム構成", "Webアプリケーションとして機能A〜Dを実装した")
figure(sl, "fig_system.png", "図15　提案システムの構成", 0.3, 1.95, 7.6, 4.5)
text_box(sl, 8.2, 2.1, 4.3, 4.2, [
    "サーバ：FastAPI（Python），データベース：SQLite",
    "質問の候補の生成：研究室内のサーバで動作する大規模言語モデル",
    "画面：閲覧者が使う画面，レビュアーや潜在的レビュアーが回答に使う画面，管理者が使う画面"], size=16, bullet=True)

sl = new_slide(C4, "4.6 実装した画面", "商品ページ，回答画面，質問の候補の確認画面")
for i, v in enumerate(["商品ページ\n（記述箇所の強調，リアクション，集計の表示）", "回答画面", "質問の候補の確認画面"]):
    pending(sl, f"【要準備】スクリーンショット\n{v}", 0.3 + i * 4.1, 2.0, 3.9, 4.2)

sl = new_slide(C4, "4.7 質問の候補の生成方法", "大規模言語モデルで，起点に応じた質問の候補を生成する", [7],
               notes="公開ゼミナールで技術的背景が分かりづらいとの指摘を受けました．候補を示す理由をここで説明します．")
text_box(sl, 0.3, 1.95, 7.3, 0.35, "表4　質問の候補を生成する際にモデルに入力する情報", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table4.png", 0.3, 2.3, 7.3, 3.9)
text_box(sl, 7.9, 2.1, 4.6, 4.2, [
    "モデル：○○【要確認】，候補の数：○件",
    "指示文はAppendix A11",
    f"候補を示す理由：知りたい情報を最初から明確な質問として表せるとは限らない§{ref(7)}§"], size=16, bullet=True)

# ================================================================ 05 生成した質問の候補の精度
sl = new_slide(C5, "5.1 精度確認の目的と方法", "評価実験の前提として，生成した候補が実験で使える品質かを確かめる")
grid(sl, ["項目", "内容"], [
    ["対象", "2商品（○○，○○）の記述箇所○件と商品属性○件を起点に生成した候補，計○件【要確認】"],
    ["観点", "(1) 起点について尋ねているか　(2) 使用経験がないと答えられない質問か　(3) 一つの意味に読めるか　(4) 誤りや不適切な表現がないか"],
    ["判定", "筆者が判定し，2週間以上の間隔をおいて再判定（一致率）【要確認】第三者の判定"],
    ["基準", "不適切な候補が○%を超えたら指示文を改めて再確認．評価実験の前に指示文を固定【要確認】"]],
     0.3, 1.95, [1.5, 10.6], row_h=0.8, size=14)
note(sl, "評価実験の主な問い（必要な情報が得られるか）の代わりではない", 0.3, 5.95, 10, 0.35, 13)

sl = new_slide(C5, "5.2 精度確認の結果（1/2）", "観点別・起点別の割合")
pending(sl, "【要準備】観点ごとの適切な候補の割合，起点の種類（記述箇所，商品属性）別の割合，再判定の一致率（表）", 0.3, 2.0, 12.2, 4.2)

sl = new_slide(C5, "5.2 精度確認の結果（2/2）", "不適切な例と指示文の修正")
pending(sl, "【要準備】観点ごとの不適切な候補の例，指示文の修正内容，修正後の再確認の結果", 0.3, 2.0, 12.2, 4.2)

# ================================================================ 06 評価計画と今後の予定
sl = new_slide(C6, "6.1 評価実験の全体像（実験・評価中）", "2つの評価実験で，得られる情報と負担を評価する",
               notes="公開ゼミナールで統制群についての指摘を受けました．比較の相手と条件のそろえ方を次のスライドから説明します．")
grid(sl, ["実験", "目的", "比較の相手", "進み具合"], [
    ["予備調査", "シナリオの候補を，筆者の考案に頼らず収集", "－", "【要確認】"],
    ["評価実験1（機能A・B）", "投稿済みのレビューでは得られない情報が得られるか，回答する負担", "同じ商品ページに掲載したレビューの集計", "【要確認】"],
    ["評価実験2（機能C・D）", "質問の作成時間を短縮しつつ，必要な情報と回答する負担を許容幅内に保てるか", "自由記述（既存の商品Q&Aと同じ）", "【要確認】"]],
     0.3, 1.95, [2.6, 4.6, 3.2, 1.6], row_h=1.05, size=14)

sl = new_slide(C6, "6.2 評価実験1：機能A・B（1/2）", "機能Bで得た回答と投稿済みのレビューの集計を，同じ基準で比べる")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：投稿済みのレビューでは得られない情報が得られるか．回答する負担はどの程度か",
    "実験参加者：対象の2商品をどちらも使用したことがある者（レビューを投稿したかも尋ねる）",
    "手順：機能Bの回答画面で，記述箇所ごとに自身の経験に当てはまる選択肢を選ぶ",
    "比較の相手：同じ商品ページに掲載したレビューを，記述箇所ごとに同じ基準で判定した集計",
    "詳細（記述箇所の選び方，判定の手順）はAppendix A7"], size=17, bullet=True)

sl = new_slide(C6, "6.2 評価実験1：機能A・B（2/2）", "評価指標")
text_box(sl, 0.3, 1.95, 7.0, 0.35, "表6　経験の回答と集計の機能の評価指標（要約）", size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "示すこと"], [
    ["同じ経験をしたと回答した者の割合", "記述箇所の経験が，回答した実験参加者の間でどの程度共通するか"],
    ["投稿済みのレビューの集計との差", "投稿済みのレビューの集計と回答の集計のずれ"],
    ["情報が得られた記述箇所の割合", "情報源ごとに，情報が得られた記述箇所の割合"],
    ["記述箇所1件あたりの回答時間", "回答する負担の大きさ"]], 0.3, 2.3, [3.1, 3.9], row_h=0.78, size=14)
text_box(sl, 7.6, 2.3, 4.9, 3.8, [
    "主な結果：2種類の記述箇所の数",
    [("投稿済みのレビューでは情報が得られなかった記述箇所", {"size": 15})],
    [("反対の内容を表す文を選んだ者が一人以上いた記述箇所", {"size": 15})],
    "記述箇所1件あたりの回答時間（中央値と四分位範囲）"], size=16, bullet=True)

sl = new_slide(C6, "6.3 評価実験2：機能C・D（1/2）", "提案の方式と自由記述を，同じ条件で比べる")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：必要な情報が得られた割合の低下と回答する負担の増加を許容幅以内に抑えながら，質問の作成時間を短縮できるか",
    "比較：提案の方式（機能D→機能C）と自由記述（既存の商品Q&Aと同じく自分で書く）",
    "2商品×2方式の参加者内計画．商品と方式の組と順序を釣り合わせる",
    "シナリオは予備調査から作成．同じ商品ページ，同じ回答の手順",
    "採点は方式名を伏せて行う（詳細はAppendix A8）"], size=17, bullet=True)

sl = new_slide(C6, "6.3 評価実験2：機能C・D（2/2）", "3つの条件をすべて満たせば，方式全体として改善したと判断する")
text_box(sl, 0.3, 1.95, 6.6, 0.35, "表8　質問の作成と回答の機能の評価指標（要約）", size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "定義"], [
    ["質問の作成時間", "商品ページを表示してから終了のボタンを押すまでの時間（候補の生成を待つ時間，確認を含む）"],
    ["必要な情報が得られた割合", "知りたい情報のうち，質問への回答から必須情報がすべて得られたものの割合"],
    ["回答する負担", "知りたい情報1件あたりの回答時間"]], 0.3, 2.3, [2.4, 4.2], row_h=1.0, size=13)
grid(sl, ["条件", "内容"], [["(1)", "質問の作成時間が有意に短い"],
                          ["(2)", "必要な情報が得られた割合の差の下限が−10ポイントを上回る"],
                          ["(3)", "回答する負担の差の上限が30秒を下回る"]], 7.2, 2.3, [0.8, 4.5], row_h=0.8, size=14)
note(sl, "許容幅は事前に定める．分析の方法はAppendix A9", 7.2, 5.3, 5.3, 0.35, 12)

sl = new_slide(C6, "6.4 今後の予定", "質問の候補の精度を確認したうえで評価実験を行う")
grid(sl, ["時期", "予定"], [
    ["【要確認】", "質問の候補の精度確認と指示文の固定"],
    ["【要確認】", "予備調査，評価実験1・2の実施と分析"],
    ["2026年12月18日", "第130回CN研究会の原稿提出"],
    ["2027年1月21〜22日", "第130回CN研究会で発表"],
    ["【要確認】", "修士論文（第9・10章）の執筆と提出，本審査"]], 0.3, 1.95, [2.9, 9.2], row_h=0.55, size=14)
note(sl, "結果のまとめ方：評価実験1は得られた情報の範囲，評価実験2は3つの条件による判断．自発的な利用の程度とレビュアーへの提示の効果は限界として扱う（Appendix A10）",
     0.3, 5.45, 12.2, 0.7, 13)

# ================================================================ 公開ゼミナールの指摘・参考文献
sl = new_slide(CZ, "指摘と修正点", "公開ゼミナールでの指摘と修正点")
grid(sl, ["指摘", "修正した点", "ページ"], [
    ["ゴール（目的）が分かりづらい", "課題をレビューの偏りと一方向性の2つに整理し，課題と機能の対応を明示．目的を，閲覧者が何をできるようになるかで1文にした", "P.5〜9，14，15"],
    ["評価実験の統制群をもっと練るべき", "評価実験2は自由記述と，同じ商品ページ・シナリオ・回答の手順で比較．組と順序を釣り合わせ，方式名を伏せて採点．条件と許容幅は事前に決定", "P.32〜36"],
    ["技術的背景が分かりづらい（必要か，新規性はないか）", "候補を生成する理由と，既存の質問生成の研究との違いを明示．新規性は，閲覧者が起点を指定し，それを介して回答を得る仕組みとその評価", "P.7，17，19，28"]],
     0.3, 1.95, [3.0, 7.4, 1.7], row_h=1.1, size=13)
note(sl, "【要確認】指摘の正確な言い回しと，ゼミナール後に実際に変えた点", 0.3, 5.85, 10, 0.35, 12)

sl = new_slide(CZ, "参考文献", "参考文献")
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in MAIN_REFS], size=9.5)

# ================================================================ Appendix
sl = new_slide(CA, "A1 用語の定義", "用語の定義")
grid(sl, ["用語", "定義"], [["レビュー", "商品を使用した者が投稿した使用経験に基づく情報（評価点と本文）"], ["評価点", "商品を段階で評価した点数"],
                          ["レビューシステム", "レビューを商品ページに表示する機能（商品Q&Aや要約なども含めて扱う）"], ["商品属性", "商品の性質"],
                          ["記述箇所", "レビューのうち1つの商品属性について述べた部分"], ["リアクション", "投稿されたレビューに閲覧者などが示す反応"],
                          ["回答者", "第8章：質問に回答する実験参加者"]], 0.3, 1.95, [2.6, 9.5], row_h=0.5, size=14)

sl = new_slide(CA, "A2 既存の主な機能（表1）", "表1　既存のレビューシステムの主な機能", [11])
_, py, _, ph = picture(sl, D / "table1a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table1b.png", 6.5, 1.95, 6.0, 4.45, top=True)
note(sl, [f"Amazonはレビューへのコメントの機能を，利用が少ないことを理由に終了§{ref(11)}§",
          "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.7, 12)

sl = new_slide(CA, "A3 既存の問題点と課題（表2）", "表2　既存のレビューシステムの問題点と課題")
_, py, _, ph = picture(sl, D / "table2a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table2b.png", 6.5, 1.95, 6.0, 4.45, top=True)
note(sl, ["立場ごとに問題点を挙げ，似たものを2つの課題にまとめた．実験で計測できないものと，閲覧者が情報を得ることに直接関わらないものは対象外",
          "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.9, 12)

sl = new_slide(CA, "A4 書き込みを求める場面を限定する設計", "閲覧者には書き込みを求めず，レビュアーや潜在的レビュアーには回答を依頼する", [11, 40])
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    f"Amazonはレビューへのコメントの機能を，利用が少ないことを理由に終了§{ref(11)}§",
    f"投稿しない理由の最多は「読むだけで十分」（53.9%）§{ref(40)}§",
    "閲覧者には書き込みを求めない．機能Aの集計は読むだけで使える",
    f"{LR}には回答を依頼する想定（依頼の方法は実装しない）"], size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, "表3　提案システムで利用者が入力する情報", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table3.png", 6.8, 2.3, 5.7, 4.0)

sl = new_slide(CA, "A5 レビューを投稿する者の割合", "レビューを投稿するのは，商品を使用した者の一部にとどまる", [5])
text_box(sl, 0.3, 2.0, 12.2, 2.0, [f"映画の評価サイトで，推定鑑賞者100万人あたりの評価投稿数は週平均79件§{ref(5)}§"], size=18, bullet=True)

sl = new_slide(CA, "A6 予備調査の方法（第6章）", "シナリオの候補を，筆者の考案に頼らず収集する")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    "手順：商品ページを見て知りたい情報を書き出し，筆者がインタビュー",
    "シナリオの候補の条件：(1) 関連する記述が足りないか，ない　(2) 使用経験がないと答えられない　(3) 購入の判断に影響する　(4) 回答に含まれるべき情報を書ける"],
         size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, "表5　書き出された知りたい情報について確認すること", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table5.png", 6.8, 2.3, 5.7, 4.0)

sl = new_slide(CA, "A7 評価実験1の詳細", "記述箇所の選び方と投稿済みのレビューの判定")
text_box(sl, 0.3, 2.0, 12.2, 4.3, [
    "回答してもらう記述箇所：掲載したレビューのすべての記述箇所から，4つの基準をすべて満たすものを選択",
    "選択肢：記述箇所の内容を表す文と反対の内容を表す文を筆者が作成",
    "投稿済みのレビューの判定：同じ点に触れた記述箇所ごとに，同じ経験か，異なる経験か，判断できないかを判定．2回判定し，異なったものは原文を再確認",
    "予備実験：両商品を使用したことがある1名で手順を確認"], size=16, bullet=True)

sl = new_slide(CA, "A8 評価実験2の詳細", "回答の取得と採点")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    "回答の取得：質問を知りたい情報に対応づけ，知りたい情報ごとに最初に確定した質問を回答者に割り当てる",
    "提示：提案の方式は起点（記述箇所や商品属性）とともに，自由記述は質問文だけ",
    "採点：必須情報と採点の例を回答の収集前に定め，方式名を伏せて採点"], size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, "表7　シナリオの行と必須情報の例", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table7.png", 6.8, 2.3, 5.7, 1.6)

sl = new_slide(CA, "A9 分析の方法", "区間推定と非劣性の評価", [43, 44, 45, 46])
text_box(sl, 0.3, 2.0, 12.2, 4.0, [
    f"記述箇所ごとの割合の信頼区間：Wilsonの方法§{ref(43)}§",
    f"二元のクラスタに頑健な分散と，少ないほうのクラスタ数から1を引いた自由度のt分布§{ref(44)}§",
    f"非劣性の評価§{ref(45, 46)}§：許容幅は−10ポイント（10件につき1件），30秒（1問約2分の約25%）",
    "感度分析：未完了の課題の質問の作成時間を制限時間に置き換えた分析"], size=16, bullet=True)

sl = new_slide(CA, "A10 研究の限界", "評価実験で示せないこと")
text_box(sl, 0.3, 2.0, 12.2, 4.0, [
    "依頼による回答であり，自発的な利用の程度は評価しない",
    "回答の依頼の方法とレビュアーへの提示は実装しない",
    "機能Cと機能Dの効果は分けて評価しない",
    "評価実験1の情報の範囲は，掲載したレビューに限られる"], size=17, bullet=True)

sl = new_slide(CA, "A11 質問の候補を生成する指示文", "指示文と入出力の例")
pending(sl, "【要準備】モデルに入力する指示文，入力の例（表4の項目），出力の例", 0.3, 2.0, 12.2, 4.2)

sl = new_slide(CA, "A12 学部の研究の概要", "文ごとの選択式リアクションから引き継いだ点と改めた点", [37])
figure(sl, "fig_e01.png", f"図10　先行研究で提案したシステムの画面§{ref(37)}§", 0.3, 1.95, 7.2, 4.3)
text_box(sl, 7.8, 2.1, 4.7, 4.0, [
    "文ごとに6種類の選択式リアクションを付与",
    "引き継いだ点：文章を書かずに選択式で反応する",
    "改めた点：リアクションの意味を，記述箇所の内容と自身の経験の関係に限定した"], size=15, bullet=True)

sl = new_slide(CA, "A13 Appendixの参考文献", "Appendixの参考文献")
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in APPX_REFS], size=11)

prs.save(OUT)
print("wrote", OUT, len(prs.slides), "slides")
