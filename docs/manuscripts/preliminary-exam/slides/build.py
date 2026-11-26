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
# 「研究の流れ」のスライド（6枚目）の図形
FLOW_ELMS = [copy.deepcopy(sh._element) for sh in tpl_slides[5].shapes if not sh.is_placeholder]

# ---------------------------------------------------------------- references
# numbered in order of first appearance across the deck, written as footnotes "n)" like the template
SHORT_ORDER = [1, 3, 4, 7, 6, 19, 24, 20, 25, 27, 35, 38, 41, 42, 11, 40, 5, 43, 44, 45, 46]
REFNO = {n: i + 1 for i, n in enumerate(SHORT_ORDER)}
MAIN_REFS = SHORT_ORDER[:14]
APPX_REFS = SHORT_ORDER[14:]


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
            if text_width(section) > 24:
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
CZ, CA = "公開ゼミナールでの指摘への対応", "付録"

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

# ---------------- テンプレートの3枚目以降を削除する
sldIdLst = prs.slides._sldIdLst
for sld in list(sldIdLst)[2:]:
    rId = sld.get(qn("r:id"))
    prs.part.drop_rel(rId)
    sldIdLst.remove(sld)

PAGE = {}


def mark(key):
    """次に追加するスライドのページ番号を記録する"""
    PAGE[key] = len(prs.slides) + 1


def yr(n):
    return re.findall(r"((?:19|20)\d\d)", TREF[n])[-1]


def au(name, n):
    """表で使う「著者（年）」と脚注番号"""
    return f"{name}（{yr(n)}）§{ref(n)}§"


def pg(*keys):
    """ページ番号の範囲を「P.5〜9，14」の形にする"""
    nums = sorted({PAGE[k] for k in keys})
    out, start, prev = [], nums[0], nums[0]
    for x in nums[1:] + [None]:
        if x is not None and x == prev + 1:
            prev = x
            continue
        out.append(f"{start}" if start == prev else f"{start}〜{prev}")
        if x is not None:
            start = prev = x
    return "P." + "，".join(out)


def chip(sl, x, y, w, h, txt, kind="navy", size=14, bold=True):
    fills = {"navy": (MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.BACKGROUND_1),
             "green": (MSO_THEME_COLOR.ACCENT_3, MSO_THEME_COLOR.TEXT_1),
             "yellow": (MSO_THEME_COLOR.ACCENT_2, MSO_THEME_COLOR.TEXT_1),
             "gray": (MSO_THEME_COLOR.BACKGROUND_1, MSO_THEME_COLOR.TEXT_1),
             "white": (MSO_THEME_COLOR.BACKGROUND_2, MSO_THEME_COLOR.TEXT_1)}
    f, c = fills[kind]
    return cell(sl, x, y, w, h, txt, fill=f, size=size, bold=bold, color=c, align=PP_ALIGN.CENTER,
                line=MSO_THEME_COLOR.TEXT_1 if kind == "white" else None)


def callout(sl, x, y, w, h, num, txt, size=15):
    """番号付きの説明"""
    s = sl.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y + 0.05), Inches(0.42), Inches(0.42))
    s.fill.solid()
    s.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_4
    s.line.fill.background()
    s.shadow.inherit = False
    tf = s.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    add_run(p, num, size=14, bold=True, color=MSO_THEME_COLOR.BACKGROUND_2)
    return text_box(sl, x + 0.5, y, w - 0.5, h, txt, size=size)


def dashed_arrow(sl, x1, y1, x2, y2, color=MSO_THEME_COLOR.ACCENT_4):
    c = arrow(sl, x1, y1, x2, y2)
    c.line.color.theme_color = color
    c.line.dash_style = 4
    return c


def bar_chart(sl, x, y, w, h, cats, vals, title):
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
    cd = CategoryChartData()
    cd.categories = cats
    cd.add_series("割合", vals)
    gf = sl.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    ch = gf.chart
    ch.has_legend = False
    ch.has_title = True
    ch.chart_title.text_frame.text = title
    for r in ch.chart_title.text_frame.paragraphs[0].runs:
        r.font.size = Pt(14)
        r.font.bold = True
    pl = ch.plots[0]
    pl.gap_width = 80
    pl.has_data_labels = True
    dl = pl.data_labels
    dl.number_format = '0"%"'
    dl.number_format_is_linked = False
    dl.position = XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size = Pt(16)
    dl.font.bold = True
    ser = pl.series[0]
    ser.format.fill.solid()
    ser.format.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
    va = ch.value_axis
    va.maximum_scale, va.minimum_scale = 100, 0
    va.has_major_gridlines = False
    va.visible = False
    ca = ch.category_axis
    ca.tick_labels.font.size = Pt(15)
    ca.format.line.color.theme_color = MSO_THEME_COLOR.TEXT_1
    return gf


def merged_grid(sl, headers, groups, x, y, widths, row_h=0.6, size=15, head_h=0.45):
    """1列目を課題ごとに結合した表．groups: [(1列目, [[2列目以降], ...])]"""
    gap = 0.04
    xs = [x]
    for w in widths[:-1]:
        xs.append(xs[-1] + w + gap)
    for j, hd in enumerate(headers):
        head(sl, xs[j], y, widths[j], head_h, hd, size=size)
    yy = y + head_h + gap
    for label, rows in groups:
        hgt = len(rows) * row_h + (len(rows) - 1) * gap
        cell(sl, xs[0], yy, widths[0], hgt, label, size=size, bold=True)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                cell(sl, xs[j + 1], yy + i * (row_h + gap), widths[j + 1], row_h, v, size=size, bold=(j == 0))
        yy += hgt + gap
    return yy


def shot(sl, file, caption, x, y, w, h):
    """スクリーンショットを枠付きで置き，下に説明を付ける"""
    px, py, pw, ph = picture(sl, D / file, x, y, w, h - 0.4, top=True)
    fr = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(px), Inches(py), Inches(pw), Inches(ph))
    fr.fill.background()
    fr.line.color.theme_color = MSO_THEME_COLOR.ACCENT_1
    fr.line.width = Pt(1)
    fr.shadow.inherit = False
    text_box(sl, x, py + ph + 0.05, w, 0.35, caption, size=12, align=PP_ALIGN.CENTER)


def shot_note(sl, txt):
    """画面の出典と語の対応を脚注の位置に書く"""
    text_box(sl, 0.24, 6.5, 10.4, 0.5, txt, size=9)


# ================================================================ 01 はじめに
mark("c1")
sl = new_slide(C1, "1.1 研究背景", "使用経験に基づく第三者のレビューが，購入前の重要な情報源となっている", [1, 3])
text_box(sl, 0.3, 2.1, 5.6, 4.2, [
    "ECでは，実際に使用して初めて分かる商品の性質を購入前に確認しにくい",
    "国内のBtoC-EC市場は拡大している（図1）",
    f"一般の消費者によるレビューは，販売事業者による情報より信頼されている（図2）§{ref(1)}§",
    f"商品の購入時にレビューを参考にする消費者は86.4%§{ref(3)}§"], size=18, bullet=True)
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
note(sl, "閲覧者は，レビューを読むことで，レビュアーから使用経験に基づく情報を得る", 0.3, 5.75, 12.2, 0.4, 17)

mark("issue1")
sl = new_slide(C1, "1.3 課題の概要（1/2）", "課題(1) レビューの偏り：書かれた経験が全体の経験を代表するとは限らない", [4])
rect(sl, 0.3, 2.0, 6.7, 3.75)
text_box(sl, 0.45, 2.05, 6.4, 0.4, "商品を使用した者", size=16, bold=True)
chip(sl, 0.5, 2.5, 2.7, 0.95, "レビュアー\n（投稿した一部の者）", "navy", size=15)
s = cell(sl, 0.5, 3.6, 6.3, 1.95, "潜在的レビュアー\n（投稿していない多くの者）", fill=MSO_THEME_COLOR.BACKGROUND_2,
         size=15, bold=True, align=PP_ALIGN.CENTER, line=MSO_THEME_COLOR.TEXT_1)
s.line.dash_style = 4
head(sl, 8.3, 2.0, 4.2, 0.45, "レビュー", size=15)
for k, ln in enumerate(["吸引力は十分．", "ごみ捨ては簡単．", "音は少し大きい．"]):
    cell(sl, 8.3, 2.5 + k * 0.5, 4.2, 0.46, ln, size=15)
arrow(sl, 3.25, 2.97, 8.25, 2.97)
text_box(sl, 3.35, 2.45, 4.9, 0.45, f"投稿：強い満足や不満を持つ者に偏る§{ref(4)}§", size=13)
dashed_arrow(sl, 6.85, 4.55, 8.25, 3.75)
text_box(sl, 8.3, 4.1, 4.2, 0.9, "ほかの者も同じ経験をしたかを\n確認する機能がない", size=15, bold=True, color=MSO_THEME_COLOR.ACCENT_4)
cell(sl, 0.3, 5.9, 12.2, 0.45, "レビュー本文を書く負担も，偏りを生む一因となりうる", size=15)

mark("issue2")
sl = new_slide(C1, "1.3 課題の概要（2/2）", "課題(2) レビューの一方向性：個々の記述について，情報が一方向にしか伝わらない", [7, 6])
head(sl, 0.3, 2.0, 5.6, 0.45, "レビュー", size=15)
for k, (ln, f) in enumerate([("吸引力は十分．", None), ("ごみ捨ては簡単．", MSO_THEME_COLOR.ACCENT_2), ("音は少し大きい．", None)]):
    cell(sl, 0.3, 2.5 + k * 0.5, 5.6, 0.46, ln, fill=f or MSO_THEME_COLOR.BACKGROUND_1, size=15)
chip(sl, 0.3, 4.1, 2.2, 0.45, "参考になった", "white", size=14)
text_box(sl, 0.3, 4.62, 5.6, 0.4, "閲覧者「容器に残ったごみを手で取り除く必要はある？」", size=13)
head(sl, 0.3, 5.1, 5.6, 0.45, "商品Q&A", size=15)
cell(sl, 0.3, 5.6, 5.6, 0.6, "質問文を入力してください", fill=MSO_THEME_COLOR.BACKGROUND_2, size=14,
     line=MSO_THEME_COLOR.TEXT_1)
callout(sl, 6.3, 2.55, 6.2, 1.1, "1", "何を書くかはレビュアーに委ねられ，知りたい情報（手が汚れるか）の記述が不十分か，どのレビューにもない")
callout(sl, 6.3, 4.05, 6.2, 0.9, "2", "「参考になった」投票はレビュー全体が対象で，詳しく知りたい記述（ごみ捨ては簡単）を示せない")
callout(sl, 6.3, 5.15, 6.2, 1.2, "3", f"尋ねるには，対象と前提を質問文だけで説明する必要がある．知りたいことを最初から明確な質問として表せるとは限らない§{ref(7, 6)}§")

mark("prior")
sl = new_slide(C1, "1.4 直接関連する代表的な先行研究", "近い研究はあるが，記述箇所を起点に新たな回答を得ることは扱われていない", [19, 24])
grid(sl, ["課題", "先行研究", "残っている点"], [
    ["課題(1)", f"{au('Karaman', 19)}：レビューの投稿を依頼すると，評価点の極端な値への偏りが小さくなる", "対象はレビュー全体の評価点で，記述箇所ごとの経験は扱わない"],
    ["課題(2)", f"{au('Vedulaら', 24)}：商品説明やレビューの抜粋から質問の候補を生成し，品質を評価", "用いる記述を質問する者は指定しない．回答から必要な情報が得られるかは評価しない"],
    ["学部の研究", "文ごとの選択式リアクション", "リアクションの意味が立場で異なりうる．詳しく知りたいことに答える仕組みがない"]],
     0.3, 2.05, [1.7, 5.2, 5.2], row_h=1.0, size=15)

mark("purpose")
sl = new_slide(C1, "1.5 研究目的と提案システムの概要", "目的", notes="公開ゼミナールで，ゴールが分かりづらいとの指摘を受けました．目的は，閲覧者が何をできるようになるかで書いています．")
cell(sl, 0.3, 2.0, 12.2, 1.25, "レビューを介した情報の伝わり方を双方向にすることを目指し，閲覧者が，レビューだけでは得られない使用経験に基づく情報を，レビュアーだけでなく潜在的レビュアーからも，少ない負担で得られるようにする",
     size=18, bold=True)
text_box(sl, 0.3, 3.4, 12.2, 0.45, "提案手法：記述箇所や商品属性を介して，経験の回答と質問ができるレビューシステム", size=18, bold=True,
         color=MSO_THEME_COLOR.ACCENT_1)
chip(sl, 0.3, 4.05, 2.6, 1.85, "記述箇所\n「ごみ捨ては簡単」\nや商品属性", "yellow", size=15)
for k, (a, who_a, b, who_b) in enumerate([("経験が一致するかを選択式で回答（機能A）", LR, "記述箇所ごとの集計を提示（機能B）", "閲覧者"),
                                          ("質問の候補から質問を作成（機能C）", "閲覧者", "質問に回答し，閲覧者に提示（機能D）", LR)]):
    yy = 4.05 + k * 1.0
    arrow(sl, 2.95, 4.97, 3.4, yy + 0.42)
    chip(sl, 3.45, yy, 4.3, 0.55, a, "navy", size=14)
    text_box(sl, 3.45, yy + 0.55, 4.3, 0.3, who_a, size=11, align=PP_ALIGN.CENTER)
    arrow(sl, 7.8, yy + 0.27, 8.15, yy + 0.27)
    chip(sl, 8.2, yy, 4.3, 0.55, b, "green", size=14)
    text_box(sl, 8.2, yy + 0.55, 4.3, 0.3, who_b, size=11, align=PP_ALIGN.CENTER)
note(sl, "記述箇所：レビュー本文のうち，1つの商品属性について述べた部分", 0.3, 6.0, 12.2, 0.35, 14)

mark("mapping")
sl = new_slide(C1, "1.6 課題と提案機能の対応", "課題(1)には機能A・B，課題(2)には機能C・Dで対応する")
merged_grid(sl, ["課題", "提案する機能", "利用する者"], [
    ("(1) レビューの偏り", [["A：経験が一致するかを回答する機能", LR], ["B：経験が一致するかの集計を提示する機能", "閲覧者"]]),
    ("(2) レビューの一方向性", [["C：質問の候補を生成する機能", "閲覧者"], ["D：記述箇所や商品属性についての質問に回答する機能", LR]])],
     0.3, 2.05, [3.0, 6.2, 2.9], row_h=0.62, size=16)
note(sl, "機能Aは偏りの一因となりうる文章を作成する負担を，機能Cは知りたい情報を質問文で説明する負担を減らすことを目指す", 0.3, 5.35, 12.2, 0.7, 15)

sl = new_slide(C1, "1.7 研究の流れ", "研究全体の流れ")
# 公開ゼミナールのスライド（テンプレートの6枚目）の図形を複製し，文字だけを書き換える
FLOW_TEXT = {
    "正方形/長方形 7": "-2025前半",
    "正方形/長方形 8": "センテンス単位での選択式リアクションによるレビュー評価",
    "正方形/長方形 23": "発表済",
    "正方形/長方形 18": "研究Ⅰ",
    "正方形/長方形 11": "記述箇所ごとの経験の回答と集計（機能A・B）",
    "正方形/長方形 25": "一部実装",
    "正方形/長方形 20": "研究Ⅱ",
    "正方形/長方形 14": "記述箇所などを起点にした質問と回答（機能C・D）",
    "正方形/長方形 27": "実装済",
}
FLOW_NOTE = [[("リアクションの意味", 1), ("を，", 0), ("記述箇所の内容と自身の使用経験の関係", 1), ("に限定", 0)],
             [("記述箇所や商品属性を起点", 1), ("に，質問して回答を得る", 0)]]
k = 0
for e in FLOW_ELMS:
    e = copy.deepcopy(e)
    sl.shapes._spTree.append(e)
    name = e.find(".//" + qn("p:cNvPr")).get("name")
    ps = e.findall(".//" + qn("a:p"))
    if not ps:
        continue
    p = ps[0]
    runs = p.findall(qn("a:r"))
    rpr = copy.deepcopy(runs[0].find(qn("a:rPr")))
    for r in p.findall(qn("a:r")) + p.findall(qn("a:br")):
        p.remove(r)
    end = p.find(qn("a:endParaRPr"))
    parts = [(FLOW_TEXT[name], None)] if name in FLOW_TEXT else FLOW_NOTE[k]
    if name not in FLOW_TEXT:
        k += 1
    for txt, u in parts:
        r = p.makeelement(qn("a:r"), {})
        rp = copy.deepcopy(rpr)
        if u is not None:
            rp.set("sz", "1800")
            rp.set("u", "sng") if u else rp.attrib.pop("u", None)
        r.append(rp)
        t = r.makeelement(qn("a:t"), {})
        t.text = txt
        r.append(t)
        if end is not None:
            end.addprevious(r)
        else:
            p.append(r)
note(sl, ["現時点（2026年11月）：機能A，C，Dを実装済み．機能Bの集計を商品ページに表示する部分は未実装",
          "予備審査までに質問の候補の精度を確認し，その後に評価実験1・2を行う"], 0.3, 5.85, 12.2, 0.6, 14)

sl = new_slide(C1, "1.8 発表論文", "発表済みの論文と発表予定")
for k, (tag, kind, txt) in enumerate([
        ("発表済", "gray", "佐々木 海地，佐藤 究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7（2026年1月）"),
        ("発表予定", "green", "第130回CN研究会（2027年1月21〜22日）")]):
    y = 2.2 + k * 1.4
    chip(sl, 0.3, y, 1.6, 0.6, tag, kind, size=16)
    text_box(sl, 2.1, y + 0.08, 10.4, 1.1, txt, size=17)

# ================================================================ 02 既存のレビューシステムと課題
mark("c2")
sl = new_slide(C2, "2.1 既存のレビューシステムの機能", "リアクションはレビュー全体が対象で，生成AIの回答も既存の情報の範囲に限られる",
               notes="図3と図4はAmazonの公式発表の画像です．")
grid(sl, ["分類", "主な機能"], [["レビューの投稿とリアクション", "評価点と本文の投稿，「参考になった」投票，コメント，販売事業者による返信"],
                              ["既存の情報の提示", "評価点の分布と絞り込み，生成AIによる要約と商品属性による絞り込み，ショッピングアシスタント"],
                              ["商品Q&A", "質問の投稿と回答，回答できる者への通知，販売事業者の担当者向けの回答案の生成"]],
     0.3, 2.0, [2.6, 5.0], row_h=1.0, size=14)
note(sl, "投票，コメント，返信はいずれもレビュー全体が対象", 0.3, 5.75, 7.6, 0.4, 13)
figure(sl, "fig_amazon.png", "図3　要約と商品属性の表示", 8.15, 1.95, 2.15, 4.45, size=10)
figure(sl, "fig_rufus.png", "図4　ショッピングアシスタント", 10.35, 1.95, 2.15, 4.45, size=9)

sl = new_slide(C2, "2.2 既存のシステムの情報伝達（1/2）", "レビューを介した情報は，主にレビュアーから閲覧者への一方向に伝わる")
figure(sl, "fig5a.png", "図5(a)　レビューを介した情報伝達", 0.3, 1.95, 8.4, 4.45, base=D)
text_box(sl, 8.9, 2.1, 3.6, 4.2, [
    "潜在的レビュアーの評価点や閲覧者の投票は，あらかじめ用意された選択肢でしか表せない（破線）",
    "いずれもレビュー全体に対する評価の程度しか伝えられない"], size=16, bullet=True)

sl = new_slide(C2, "2.2 既存のシステムの情報伝達（2/2）", "商品Q&Aは双方向だが，質問も回答も文章で作成する必要がある")
figure(sl, "fig5b.png", "図5(b)　商品Q&Aを介した情報伝達", 0.3, 1.95, 8.4, 4.45, base=D)
text_box(sl, 8.9, 2.1, 3.6, 4.2, [
    "閲覧者は質問文を，回答する者は回答文を作成する",
    "質問は，きっかけとなったレビューの記述と対応づけられない"], size=16, bullet=True)

mark("detail1")
sl = new_slide(C2, "2.3 課題(1)の詳細：レビューの偏り", "評価点は高い側に偏り，具体的な経験を伝える手段はいずれも文章の作成を伴う", [4])
picture(sl, D / "fig_hu_j.png", 0.3, 1.95, 4.6, 3.25)
text_box(sl, 0.3, 5.2, 4.6, 0.35, f"図　Amazonのレビューの評価点ごとの件数§{ref(4)}§", size=12, align=PP_ALIGN.CENTER)
text_box(sl, 0.3, 5.5, 4.6, 0.3, "■ 本　× DVD　▲ ビデオ（横軸：評価点，縦軸：件数）", size=10, align=PP_ALIGN.CENTER)
cell(sl, 0.3, 5.82, 4.6, 0.55, "5が最も多く，1も一定数あり，2〜4は少ない（J字型）．4以上が本78%，DVD 73%，ビデオ72%", size=11)
grid(sl, ["具体的な経験を伝える手段", "文章の作成", "伝えられること"], [
    ["評価点（本文なし）", "不要", "評価の程度だけ"],
    ["レビュー本文", "必要", "具体的な経験"],
    ["商品Q&Aの回答", "必要", "具体的な経験"],
    ["コメント", "必要", "具体的な経験"]], 5.2, 1.95, [3.0, 1.5, 2.7], row_h=0.5, size=14)
text_box(sl, 5.2, 4.75, 7.3, 1.5, [
    "調査した範囲では，回答を支援する機能は販売事業者の担当者向けに限られる",
    "評価点の分布や要約が示すのは投稿済みのレビューの傾向に限られ，潜在的レビュアーの経験を含まない"], size=14, bullet=True)

mark("detail2")
sl = new_slide(C2, "2.4 課題(2)の詳細：レビューの一方向性", "閲覧者は，何について知りたいかを質問文だけで説明する必要がある", [20])
COLS = [("要約・アシスタントに尋ねる", f"答えられるのは既存の情報の範囲に限られる§{ref(20)}§",
         "「ごみ捨ては簡単」とあるが，容器に残ったごみを手で取り除く必要があるかは，要約にもレビューにもない"),
        ("商品Q&Aで質問する", "既存の情報で答えが得られなければ，新たに質問する必要がある",
         "商品Q&Aの質問欄に入力する"),
        ("質問文だけで説明する", "きっかけとなったレビューの記述と質問を対応づける機能がない",
         "「手は汚れますか」とだけ書く．どの記述を見たか，どの場面かは伝わらない"),
        ("回答する者が推測する", "前提が書かれなければ，回答する者は推測して答える",
         "どの場面の話か分からず，推測して答える")]
x0, gap = 1.45, 0.32
cw = (12.5 - x0 - gap * 3) / 4
cell(sl, 0.3, 2.72, 1.05, 1.3, "起きる\nこと", size=14, bold=True, align=PP_ALIGN.CENTER)
head(sl, 0.3, 4.12, 1.05, 2.1, "例", size=15)
for k, (t, d, ex) in enumerate(COLS):
    xx = x0 + k * (cw + gap)
    f = k == 2
    cell(sl, xx, 2.0, cw, 0.62, t, fill=MSO_THEME_COLOR.ACCENT_3 if f else MSO_THEME_COLOR.ACCENT_1, size=14, bold=True,
         color=MSO_THEME_COLOR.TEXT_1 if f else MSO_THEME_COLOR.BACKGROUND_1, align=PP_ALIGN.CENTER)
    cell(sl, xx, 2.72, cw, 1.3, d, size=14)
    cell(sl, xx, 4.12, cw, 2.1, ex, fill=MSO_THEME_COLOR.BACKGROUND_2, size=14, line=MSO_THEME_COLOR.BACKGROUND_1)
    if k < 3:
        arrow(sl, xx + cw + 0.03, 2.31, xx + cw + gap - 0.03, 2.31)

# ================================================================ 03 関連研究と本研究の位置づけ
mark("c3")
sl = new_slide(C3, "3.1 投稿されるレビューの偏り", "既存の研究は評価点の分布が対象で，個々の記述の内容は扱わない", [4, 19])
grid(sl, ["研究", "内容", "本研究との違い"], [
    [au("Huら", 4), "評価点のJ字型の分布を分析し，購入と投稿の2つの段階で偏りが生じることを示した", "記述箇所の経験がほかの者にも共通するかは扱わない"],
    [au("Karaman", 19), "レビューの投稿を依頼すると，評価点の極端な値への偏りが小さくなることを示した", "レビュー全体の投稿の依頼にとどまり，記述箇所ごとの経験の回答は得ない"]],
     0.3, 2.05, [2.4, 5.0, 4.7], row_h=1.1, size=15)

mark("rel_q")
sl = new_slide(C3, "3.2 質問の作成支援", "質問する者が記述を指定し，質問の候補を生成する研究は見当たらない", [7, 6, 24, 25, 27],
               notes="Vedulaらもレビューの抜粋を使いますが，どの記述を使うかを質問する人が選ぶわけではありません．")
end = grid(sl, ["研究", "内容"], [
    [f"{au('Taylor', 7)}，{au('Belkinら', 6)}", "知りたい情報を最初から明確な質問として表せないことがあると指摘"],
    [f"{au('Vedulaら', 24)}，{au('Kuziら', 25)}", "買い物の対話支援や検索で質問の候補を生成し，品質を評価．Vedulaらはレビューの抜粋も入力するが，抜粋はシステムが選ぶ"],
    [au("Zamaniら", 27), "Web検索で明確化質問と回答の候補を提示"]], 0.3, 1.95, [3.6, 8.5], row_h=0.72, size=14)
cell(sl, 0.3, end + 0.05, 12.2, 0.5, "いずれもシステムが用いる質問が対象で，ほかの者の回答から必要な情報が得られるかは評価しない", fill=MSO_THEME_COLOR.ACCENT_3,
     size=15, bold=True)

sl = new_slide(C3, "3.3 既存の情報による回答と記述の単位", "既存の研究は，既存の情報による回答や集計，回答する者の選び方が対象", [20, 35, 38])
grid(sl, ["研究", "内容", "本研究との違い"], [
    [au("Rozenら", 20), "商品情報やレビューなど既存の情報を用いて質問に答える", "答えられる範囲が既存の情報にとどまる"],
    [au("喩・牛尼", 35), "商品属性ごとに，ほかのレビューの支持・不支持の比率を集計して示す", "投稿済みのレビューだけが対象で，潜在的レビュアーの経験を含まない"],
    ["学部の研究（2026）", "文ごとの選択式リアクション", "投稿済みのレビューへの反応にとどまり，経験が一致するかは尋ねない"],
    [au("Horowitz・Kamvar", 38), "質問を，回答できる者に届ける質問ルーティング", "届ける相手の選び方が対象で，本研究では扱わない"]],
     0.3, 1.95, [3.0, 4.9, 4.2], row_h=0.66, size=14)

mark("position")
sl = new_slide(C3, "3.4 本研究の位置づけ", "閲覧者が指定した起点を介して新たに回答を得て，得られた情報で評価する点が新しい", [19, 38, 4, 35, 20, 24, 25],
               notes="レビューから質問を作ること自体は先行研究にもあります．違いは，閲覧者が起点を指定し，その起点を介して回答を得て，回答から得られる情報で評価することです．")
cw, X, Y = [1.9, 3.4, 3.4, 3.4], 0.3, 1.95
xs = [X]
for w in cw[:-1]:
    xs.append(xs[-1] + w + 0.04)
for j, h in enumerate(["", "レビュー全体", "レビューの一部（文・商品属性・記述箇所）", "質問"]):
    if j:
        head(sl, xs[j], Y, cw[j], 0.48, h, size=14)
cells = [["新たにデータを得る", [f"投稿の依頼\n{au('Karaman', 19)}"], ["文ごとのリアクション\n学部の研究（2026）", "★本研究：機能A・B"],
          [f"質問ルーティング\n{au('Horowitz・Kamvar', 38)}", "★本研究：機能C・D"]],
         ["既存のデータを用いる", [f"評価点の分布の偏り\n{au('Huら', 4)}"], [f"商品属性ごとの集計\n{au('喩・牛尼', 35)}"],
          [f"既存の情報による回答\n{au('Rozenら', 20)}", f"質問の候補の生成\nVedulaら（{yr(24)}）§{ref(24)}§，Kuziら（{yr(25)}）§{ref(25)}§"]]]
for i, row in enumerate(cells):
    y = Y + 0.52 + i * 1.78
    for j, c in enumerate(row):
        if j == 0:
            head(sl, xs[0], y, cw[0], 1.74, c, size=14)
            continue
        rect(sl, xs[j], y, cw[j], 1.74)
        for k, e in enumerate(c):
            star = e.startswith("★")
            cell(sl, xs[j] + 0.1, y + 0.1 + k * 0.82, cw[j] - 0.2, 0.72, e.replace("★", ""),
                 fill=MSO_THEME_COLOR.ACCENT_3 if star else MSO_THEME_COLOR.BACKGROUND_2, size=12, bold=star)

# ================================================================ 04 提案システムと実装
mark("c4")
sl = new_slide(C4, "4.1 記述箇所", "文ではなく商品属性ごとに区切った記述箇所")
text_box(sl, 0.3, 2.05, 6.6, 4.0, [
    "記述箇所：レビュー本文のうち，1つの商品属性について述べた部分",
    "1つの文で複数の商品属性に触れる → 商品属性ごとに分ける",
    "複数の文で1つの商品属性について述べる → まとめて1つの記述箇所にする",
    "商品属性の一覧には，どのレビューにも書かれていない商品属性も含める"], size=17, bullet=True)
head(sl, 7.3, 2.1, 5.2, 0.5, "例：掃除機のレビュー", size=15, align=PP_ALIGN.LEFT)
for k, (ln, f) in enumerate([("吸引力は十分．", None), ("ごみ捨ては簡単．", MSO_THEME_COLOR.ACCENT_2),
                             ("音は少し大きい．", None)]):
    cell(sl, 7.3, 2.66 + k * 0.56, 5.2, 0.52, ln, fill=f or MSO_THEME_COLOR.BACKGROUND_1, size=17)
note(sl, "黄色の部分：「ごみ捨て」についての記述箇所", 7.3, 4.4, 5.2, 0.35, 13)

sl = new_slide(C4, "4.2 提案システムにおける情報伝達（1/2）", "記述箇所への回答と集計，記述箇所へのリアクションの追加")
figure(sl, "fig13a.png", "図13(a)　レビューを介した情報伝達", 0.3, 1.95, 8.0, 4.45, base=D)
text_box(sl, 8.5, 2.1, 4.0, 4.2, [
    "色付きの太線：既存のレビューシステム（図5）に対して新たに加わる，または内容が変わる矢印",
    "閲覧者は，詳しく知りたい記述箇所をリアクションで示す"], size=16, bullet=True)

sl = new_slide(C4, "4.2 提案システムにおける情報伝達（2/2）", "記述箇所などを起点にした，閲覧者からレビュアーや潜在的レビュアーへの質問")
figure(sl, "fig13b.png", "図13(b)　商品Q&Aを介した情報伝達", 0.3, 1.95, 8.0, 4.45, base=D)
text_box(sl, 8.5, 2.1, 4.0, 4.2, [
    "質問とともに，起点の記述箇所や商品属性を伝える",
    "文章を入力するのは，閲覧者が候補を修正・自作する場合と，質問に回答する場合だけ"], size=16, bullet=True)

sl = new_slide(C4, "4.3 機能A・B（1/2）", "経験が一致するかの選択式の回答（機能A）と記述箇所ごとの集計（機能B）")
px, py, pw, ph = picture(sl, D / "fig14a.png", 0.3, 1.95, 12.2, 2.75)
note(sl, "図14(a)　機能Aと機能Bの流れ（掃除機の例）", 0.3, py + ph + 0.02, 12.2, 0.35, 12).text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
FX = lambda a, b: (px + pw * a / 1600, pw * (b - a) / 1600)   # 図の中の枠の位置（画素）からスライド上の位置へ
for (a, b), hd, tx in [((12, 482), "記述箇所（管理者）", "記述箇所の範囲と2つの文を事前に用意"),
                       ((561, 1054), "機能A（レビュアーや潜在的レビュアー）", "記述箇所ごとに，自身の使用経験と一致するかを選択式で回答"),
                       ((1133, 1586), "機能B（閲覧者）", "機能Aの回答を集計し，記述箇所とともに閲覧者に提示")]:
    xx, ww = FX(a, b)
    head(sl, xx, 5.05, ww, 0.6, hd, size=12)
    cell(sl, xx, 5.68, ww, 0.7, tx, size=13)

sl = new_slide(C4, "4.3 機能A・B（2/2）", "回答の意味を一つに定め，ほかの者の回答の影響を避ける設計", [41, 42])
grid(sl, ["設計", "根拠"], [
    ["記述箇所の内容を表す文と反対の内容を表す文を選択肢にする（「一致しますか」とは尋ねない）", f"同意を問う形式より，内容に即した選択肢のほうが回答の質が高い§{ref(41)}§"],
    ["回答する前には集計結果を表示しない", f"先に見たほかの者の評価が，後の評価に影響しうる§{ref(42)}§"],
    ["「経験していない・覚えていない」の選択肢を設ける", "経験がない者に，一致・不一致の選択を強いないため"]], 0.3, 2.05, [6.0, 6.1], row_h=0.95, size=15)

sl = new_slide(C4, "4.4 機能C・D（1/2）", "起点からの質問候補の生成（機能C）と質問への回答（機能D）")
px, py, pw, ph = picture(sl, D / "fig14b.png", 0.3, 1.95, 12.2, 2.85)
note(sl, "図14(b)　機能Cと機能Dの流れ（掃除機の例）", 0.3, py + ph + 0.02, 12.2, 0.35, 12).text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
FX = lambda a, b: (px + pw * a / 1600, pw * (b - a) / 1600)
for (a, b), hd, tx in [((12, 1197), "機能C（閲覧者）", "示した記述箇所や指定した商品属性を起点に質問の候補を生成．閲覧者が選択・修正して確定"),
                       ((1244, 1586), "機能D（レビュアーや潜在的レビュアー）", "確定した質問を起点とともに提示して回答を得て，閲覧者に提示")]:
    xx, ww = FX(a, b)
    head(sl, xx, 5.15, ww, 0.6, hd, size=12)
    cell(sl, xx, 5.78, ww, 0.62, tx, size=12)

sl = new_slide(C4, "4.4 機能C・D（2/2）", "閲覧者による質問の確定と，起点の提示による前提の伝達", [27, 7])
grid(sl, ["設計", "根拠"], [
    ["閲覧者が候補を確認・修正してから質問を確定する", f"候補のクリックは利用者の意図だけでは説明できず§{ref(27)}§，候補が知りたい情報を正確に表すとは限らない"],
    ["質問とともに起点の記述箇所や商品属性を提示する", "質問の対象と前提を伝え，回答する者が前提を推測する必要を減らす"],
    ["質問の候補を提示する", f"閲覧者が知りたい情報を最初から明確な質問として表せるとは限らない§{ref(7)}§"]], 0.3, 2.05, [5.0, 7.1], row_h=0.95, size=15)

sl = new_slide(C4, "4.5 システム構成", "Webアプリケーションとしての提案システムの実装")
figure(sl, "fig_system.png", "図15　提案システムの構成", 0.3, 1.95, 7.6, 4.5)
text_box(sl, 8.2, 2.1, 4.3, 4.2, [
    "Webサーバ：FastAPI（Python），データベース：SQLite",
    "質問の候補の生成：研究室内のサーバで動作する大規模言語モデル（LLM）",
    "画面：閲覧者が使う画面，レビュアーや潜在的レビュアーが回答に使う画面，管理者が使う画面",
    "機能Bの集計を商品ページに表示する部分は未実装"], size=15, bullet=True)

SHOT_NOTE = "デモの画面（商品とレビュー：Amazon Reviews 2023の一部を翻訳したもの）．画面の「トピック」は商品属性，強調した文は記述箇所，「使用経験者」はレビュアーや潜在的レビュアーにあたる"
mark("screens")
sl = new_slide(C4, "4.6 実装した画面（1/3）", "閲覧者の商品ページ：商品属性による絞り込みと記述箇所へのリアクション")
shot(sl, "shot_page_top.png", "要約と商品属性のボタン（ボタンで絞り込み）", 0.3, 1.95, 6.6, 4.45)
shot(sl, "shot_page_reviews.png", "記述箇所の強調とリアクション", 7.1, 1.95, 5.4, 4.45)
shot_note(sl, SHOT_NOTE)

sl = new_slide(C4, "4.6 実装した画面（2/3）", "閲覧者の質問候補の確認画面（機能C）")
shot(sl, "shot_candidates.png", "記述箇所を起点にした候補", 0.3, 1.95, 5.9, 4.45)
shot(sl, "shot_candidates_attr.png", "レビューに書かれていない商品属性（手入れ）を起点にした候補", 6.4, 1.95, 6.1, 4.45)
shot_note(sl, SHOT_NOTE + "．撮影した候補は，モデルを使わない規則で生成したもの")

sl = new_slide(C4, "4.6 実装した画面（3/3）", "レビュアーや潜在的レビュアーの回答画面（機能A，機能D）")
shot(sl, "shot_answer_a.png", "機能A：記述箇所ごとに，経験に近い選択肢を選択", 0.3, 1.95, 7.0, 4.45)
shot(sl, "shot_answer_d.png", "機能D：質問とともに起点の記述箇所を提示", 7.5, 1.95, 5.0, 4.45)
shot_note(sl, SHOT_NOTE)

mark("gen")
sl = new_slide(C4, "4.7 質問の候補の生成方法", "LLMを用いた質問候補の生成", [7],
               notes="公開ゼミナールで技術的背景が分かりづらいとの指摘を受けました．候補を示す理由をここで説明します．")
text_box(sl, 0.3, 1.95, 7.3, 0.35, "表4　質問の候補を生成する際にモデルに入力する情報", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table4.png", 0.3, 2.3, 7.3, 3.9)
text_box(sl, 7.9, 2.1, 4.6, 4.2, [
    "使用したモデル：○○【要確認】，生成する候補の数：○件",
    f"候補を提示する理由：閲覧者が知りたい情報を最初から明確な質問として表せるとは限らない§{ref(7)}§"], size=16, bullet=True)

# ================================================================ 05 生成した質問の候補の精度
mark("c5")
sl = new_slide(C5, "5.1 精度確認の目的と方法", "評価実験の前の，質問候補が実験で使える品質かの確認")
grid(sl, ["項目", "内容"], [
    ["対象", "2商品（○○，○○）の記述箇所○件と商品属性○件を起点に生成した候補，計○件【要確認】"],
    ["観点", "(1) 起点について尋ねているか　(2) 使用経験がないと答えられない質問か　(3) 一つの意味に読めるか　(4) 誤りや不適切な表現がないか"],
    ["判定", "筆者が判定し，2週間以上あけて再判定（一致率を算出）【要確認】第三者の判定"],
    ["基準", "不適切な候補が○%を超えたら指示文を修正して再確認．評価実験の前に指示文を固定【要確認】"]],
     0.3, 1.95, [1.5, 10.6], row_h=0.8, size=14)
note(sl, "この確認は，評価実験で検証すること（必要な情報が得られるか）の代わりにはならない", 0.3, 5.95, 10, 0.35, 13)

sl = new_slide(C5, "5.2 精度確認の結果（1/2）", "観点別・起点の種類別の適切な候補の割合")
pending(sl, "【要準備】観点ごとの適切な候補の割合，起点の種類（記述箇所，商品属性）別の割合，再判定の一致率（表）", 0.3, 2.0, 12.2, 4.2)

sl = new_slide(C5, "5.2 精度確認の結果（2/2）", "不適切な候補の例と指示文の修正")
pending(sl, "【要準備】観点ごとの不適切な候補の例，指示文の修正内容，修正後の再確認の結果", 0.3, 2.0, 12.2, 4.2)

# ================================================================ 06 評価計画と今後の予定
mark("c6")
sl = new_slide(C6, "6.1 評価実験の全体像", "2つの評価実験による，得られる情報と回答する負担の評価",
               notes="公開ゼミナールで統制群についての指摘を受けました．比較の相手と条件のそろえ方を次のスライドから説明します．")
grid(sl, ["実験", "目的", "比較の相手"], [
    ["予備調査", "シナリオの候補を，筆者の考案に頼らずに収集", "－"],
    ["評価実験1（機能A・B）", "投稿済みのレビューでは得られない情報が得られるか，回答する負担はどの程度か", "同じ商品ページに掲載したレビューの集計"],
    ["評価実験2（機能C・D）", "質問の作成時間を短縮しつつ，必要な情報が得られた割合と回答する負担を許容幅内に保てるか", "自由記述（既存の商品Q&Aと同じ）"]],
     0.3, 1.95, [2.8, 5.6, 3.7], row_h=1.05, size=14)

sl = new_slide(C6, "6.2 評価実験1：機能A・B（1/2）", "機能Aの回答と投稿済みのレビューの集計の，同じ基準での比較")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：投稿済みのレビューでは得られない情報が得られるか．回答する負担はどの程度か",
    "実験参加者：対象の2商品をどちらも使用したことがある者（レビューを投稿したかも尋ねる）",
    "手順：機能Aの回答画面で，記述箇所ごとに自身の経験に当てはまる選択肢を選択",
    "比較の相手：同じ商品ページに掲載したレビューを，記述箇所ごとに同じ基準で判定した集計"], size=17, bullet=True)

sl = new_slide(C6, "6.2 評価実験1：機能A・B（2/2）", "評価指標と主な結果の示し方")
text_box(sl, 0.3, 1.95, 12.2, 0.35, "表6　経験の回答と集計の機能の評価指標（要約）", size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "示すこと", "主な結果の示し方"], [
    ["同じ経験をしたと回答した者の割合", "記述箇所の経験が，回答した実験参加者の間でどの程度共通するか", "反対の内容を表す文を選択した者が一人以上いた記述箇所の数"],
    ["投稿済みのレビューの集計との差", "投稿済みのレビューの集計と機能Aの回答の集計の差", "記述箇所ごとの差"],
    ["情報が得られた記述箇所の割合", "情報源ごとに，経験の情報が得られた記述箇所の割合", "投稿済みのレビューでは得られず，機能Aの回答で得られた記述箇所の数"],
    ["記述箇所1件あたりの回答時間", "回答する負担の大きさ", "中央値と四分位範囲"]], 0.3, 2.3, [3.3, 4.6, 4.2], row_h=0.85, size=14)

sl = new_slide(C6, "6.3 評価実験2：機能C・D（1/2）", "提案の方式と自由記述の，同じ条件での比較")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：必要な情報が得られた割合の低下と回答する負担の増加を許容幅以内に抑えながら，質問の作成時間を短縮できるか",
    "比較：提案の方式（機能C→機能D）と自由記述（既存の商品Q&Aと同じく自分で書く）",
    "2商品×2方式の参加者内計画．順序の影響を相殺するため，半数は提案の方式を先に，残りの半数は自由記述を先に行う（商品の順も同様）",
    "シナリオは予備調査から作成し，商品ページと回答を得る手順をそろえる",
    "採点は方式名を伏せて行う"], size=17, bullet=True)

mark("exp_end")
sl = new_slide(C6, "6.3 評価実験2：機能C・D（2/2）", "3つの条件による，方式全体として改善したかの判断")
text_box(sl, 0.3, 1.95, 12.2, 0.35, "表8　質問の作成と回答の機能の評価指標（要約）と改善と判断する条件", size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "定義", "改善と判断する条件"], [
    ["質問の作成時間", "商品ページを表示してから終了のボタンを押すまでの時間（候補の生成を待つ時間，確認を含む）", "(1) 提案の方式のほうが有意に短い"],
    ["必要な情報が得られた割合", "知りたい情報のうち，質問への回答から必須情報がすべて得られたものの割合", "(2) 差の95%信頼区間の下限が−10ポイントを上回る"],
    ["回答する負担", "知りたい情報1件あたりの回答時間", "(3) 差の95%信頼区間の上限が30秒を下回る"]], 0.3, 2.3, [2.8, 5.2, 4.1], row_h=0.9, size=14)
note(sl, "差は提案の方式−自由記述．3つの条件をすべて満たせば，方式全体として改善したと判断する．許容幅は事前に決定", 0.3, 5.75, 12.2, 0.4, 13)

sl = new_slide(C6, "6.4 今後の予定", "質問候補の精度確認，評価実験，修士論文の執筆")
grid(sl, ["時期", "予定"], [
    ["【要確認】", "機能Bの集計を商品ページに表示する部分の実装"],
    ["【要確認】", "質問の候補の精度確認と指示文の固定"],
    ["【要確認】", "予備調査，評価実験1・2の実施と分析"],
    ["2026年12月18日", "第130回CN研究会の原稿提出"],
    ["2027年1月21〜22日", "第130回CN研究会で発表"],
    ["【要確認】", "修士論文（第9・10章）の執筆と提出，本審査"]], 0.3, 1.95, [2.9, 9.2], row_h=0.46, size=14)
note(sl, "結果のまとめ方：評価実験1は得られた情報の範囲を示し，評価実験2は3つの条件で判断する．自発的な利用の程度とレビュアーへの提示の効果は限界として扱う",
     0.3, 5.55, 12.2, 0.7, 13)

# ================================================================ 公開ゼミナールの指摘・参考文献
mark("cz")
sl = new_slide(CZ, "指摘と修正点", "公開ゼミナールでの指摘と修正点")
grid(sl, ["指摘", "修正した点"], [
    ["ゴール（目的）が分かりづらい", "課題をレビューの偏りと一方向性の2つに整理し，課題と機能の対応を明示．目的を，閲覧者が何をできるようになるかで1文にした"],
    ["評価実験の統制群をもっと練るべき", "評価実験2の比較の相手を自由記述とし，商品ページ・シナリオ・回答を得る手順をそろえた．順序の影響を相殺し，方式名を伏せて採点．判断の条件と許容幅は事前に決定"],
    ["技術的背景が分かりづらい（必要か，新規性はないか）", "質問の候補を生成する理由と，既存の質問生成の研究との違いを明示．閲覧者が指定した起点を介して回答を得る仕組みとその評価が新しい点を整理"]],
     0.3, 1.95, [3.4, 8.7], row_h=1.1, size=14)
note(sl, "【要確認】指摘の正確な言い回しと，ゼミナール後に実際に変えた点", 0.3, 5.85, 10, 0.35, 12)

sl = new_slide("参考文献", "参考文献", "参考文献")
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in MAIN_REFS], size=9.5)


# ================================================================ 付録
mark("ca")
sl = new_slide(CA, "A1 用語の定義", "用語の定義")
grid(sl, ["用語", "定義"], [["レビュー", "商品を使用した者が投稿した使用経験に基づく情報（評価点と本文）"], ["評価点", "商品を段階で評価した点数"],
                          ["レビューシステム", "レビューを商品ページに表示する機能（商品Q&Aや要約なども含めて扱う）"], ["商品属性", "商品の性質"],
                          ["記述箇所", "レビューのうち1つの商品属性について述べた部分"], ["リアクション", "投稿されたレビューに閲覧者などが示す反応"],
                          ["回答者", "質問に回答する実験参加者（第8章）"]], 0.3, 1.95, [2.6, 9.5], row_h=0.5, size=14)

sl = new_slide(CA, "A2 既存の主な機能（表1）", "表1　既存のレビューシステムの主な機能", [11])
_, py, _, ph = picture(sl, D / "table1a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table1b.png", 6.5, 1.95, 6.0, 4.45, top=True)
note(sl, [f"Amazonは，利用が少ないことを理由に，レビューへのコメントの機能を終了することを告知した§{ref(11)}§",
          "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.7, 12)

sl = new_slide(CA, "A3 既存の問題点と課題（表2）", "表2　既存のレビューシステムの問題点と課題")
_, py, _, ph = picture(sl, D / "table2a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table2b.png", 6.5, 1.95, 6.0, 4.45, top=True)
note(sl, ["立場ごとに問題点を挙げ，似たものを2つの課題にまとめた．実験で計測できないものと，閲覧者が情報を得ることに直接関わらないものは対象外とした",
          "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.9, 12)

sl = new_slide(CA, "A4 書き込みを求める場面を限定する設計", "閲覧者に書き込みを求めず，レビュアーや潜在的レビュアーに回答を依頼する設計", [11, 40])
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    f"Amazonは，利用が少ないことを理由に，レビューへのコメントの機能を終了することを告知した§{ref(11)}§",
    f"オンラインコミュニティで投稿しない理由として最も多いのは「読むだけで十分」§{ref(40)}§",
    "閲覧者には書き込みを求めない．機能Bの集計は読むだけで利用できる",
    f"{LR}には回答を依頼することを想定（依頼の仕組みは実装しない）"], size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, "表3　提案システムで利用者が入力する情報", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table3.png", 6.8, 2.3, 5.7, 4.0)

sl = new_slide(CA, "A5 レビューを投稿する者の割合", "レビューを投稿するのは，商品を使用した者の一部にとどまる", [5])
text_box(sl, 0.3, 2.0, 12.2, 2.0, [f"映画の評価サイトで，推定鑑賞者100万人あたりの評価の投稿数は週平均79件§{ref(5)}§"], size=18, bullet=True)

sl = new_slide(CA, "A6 予備調査の方法（第6章）", "筆者の考案に頼らないシナリオの候補の収集")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    "手順：調査参加者が商品ページを見て知りたい情報を書き出し，筆者がインタビュー",
    "シナリオの候補の条件：(1) 関連する記述が足りないか，ない　(2) 使用経験がないと答えられない　(3) 購入の判断に影響する　(4) 回答に含まれるべき情報を書ける"],
         size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, "表5　書き出された知りたい情報について確認すること", size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table5.png", 6.8, 2.3, 5.7, 4.0)

sl = new_slide(CA, "A7 評価実験1の詳細", "回答してもらう記述箇所の選び方と，投稿済みのレビューの判定")
text_box(sl, 0.3, 2.0, 12.2, 4.3, [
    "回答してもらう記述箇所：掲載したレビューのすべての記述箇所から，4つの基準をすべて満たすものを選択",
    "選択肢：記述箇所の内容を表す文と反対の内容を表す文を筆者が作成",
    "投稿済みのレビューの判定：同じ点に触れた記述箇所ごとに，同じ経験か，異なる経験か，判断できないかを判定．2回判定し，異なったものは原文を再確認",
    "予備実験：対象の2商品をどちらも使用したことがある1名で，手順を確認"], size=16, bullet=True)

sl = new_slide(CA, "A8 評価実験2の詳細", "回答の取得と採点の方法")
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
    "依頼による回答であり，実際の運用で自発的に利用される程度は評価しない",
    "回答を依頼する仕組みと，レビュアーへの提示は実装しない",
    "機能Cと機能Dの効果は分けて評価しない",
    "評価実験1の比較の範囲は，商品ページに掲載したレビューに限られる"], size=17, bullet=True)

sl = new_slide(CA, "A11 質問の候補を生成する指示文", "指示文と入出力の例")
pending(sl, "【要準備】モデルに入力する指示文，入力の例（表4の項目），出力の例", 0.3, 2.0, 12.2, 4.2)

sl = new_slide(CA, "A12 学部の研究の概要", "文ごとの選択式リアクションから引き継いだ点と改めた点")
figure(sl, "fig_e01.png", "図10　学部の研究で提案したシステムの画面", 0.3, 1.95, 7.2, 4.3)
text_box(sl, 7.8, 2.1, 4.7, 4.0, [
    "文ごとに6種類の選択式リアクションを付与できる",
    "引き継いだ点：文章を書かずに選択式で反応する",
    "改めた点：リアクションの意味を，記述箇所の内容と自身の使用経験の関係に限定した"], size=15, bullet=True)

sl = new_slide(CA, "A13 付録の参考文献", "付録の参考文献")
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in APPX_REFS], size=11)

# ---------------- 目次（テンプレートの2枚目を書き換える）
s2 = tpl_slides[1]
INDEX = [("はじめに", PAGE["c1"]), ("既存のレビューシステムと課題", PAGE["c2"]), ("関連研究と本研究の位置づけ", PAGE["c3"]),
         ("提案システムと実装", PAGE["c4"]), ("生成した質問の候補の精度", PAGE["c5"]), ("評価計画と今後の予定", PAGE["c6"])]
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


prs.save(OUT)
print("wrote", OUT, len(prs.slides), "slides")
