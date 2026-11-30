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
# 修士論文にまだない文献（スライドで追加したもの）
TREF[102] = ("Burtch, G., Hong, Y., Bapna, R. and Griskevicius, V.: Stimulating Online Reviews by Combining Financial Incentives and Social Norms, "
             "Management Science, Vol.64, No.5, pp.2065–2082（2018）．")
TREF[103] = ("Anderson, E.T. and Simester, D.I.: Reviews Without a Purchase: Low Ratings, Loyal Customers, and Deception, "
             "Journal of Marketing Research, Vol.51, No.3, pp.249–269（2014）．")
TREF[104] = "Smith, A. and Anderson, M.: Online Shopping and E-Commerce, Pew Research Center（2016年12月19日），https://www.pewresearch.org/internet/2016/12/19/online-reviews/．"
TREF[105] = ("Chakraborty, I., Kim, M. and Sudhir, K.: Attribute Sentiment Scoring with Online Text Reviews: Accounting for Language Structure and Missing Attributes, "
             "Journal of Marketing Research, Vol.59, No.3, pp.600–622（2022）．")
TREF[101] = ("Schoenmueller, V., Netzer, O. and Stahl, F.: The Polarity of Online Reviews: Prevalence, Drivers and Implications, "
             "Journal of Marketing Research, Vol.57, No.5, pp.853–877（2020）．")
OUT = D / "preliminary-exam.pptx"

prs = Presentation(TEMPLATE)
LAYOUT = next(l for l in prs.slide_layouts if l.name.startswith("3-a"))
tpl_slides = list(prs.slides)
OLD_COVER = [copy.deepcopy(e) for e in tpl_slides[0].shapes._spTree.iterchildren() if e.tag in (qn("p:sp"), qn("p:pic"), qn("p:grpSp"))]
# footer and slide number of a content slide in the template (the layout does not copy them)
FOOTER_ELMS = [copy.deepcopy(sh._element) for sh in tpl_slides[2].shapes
               if sh.is_placeholder and sh.placeholder_format.idx in (11, 12)]
# 「研究の流れ」のスライド（6枚目）の図形
FLOW_ELMS = [copy.deepcopy(sh._element) for sh in tpl_slides[5].shapes if not sh.is_placeholder]

# ---------------------------------------------------------------- references
# numbered in order of first appearance across the deck, written as footnotes "n)" like the template
REFNO = {}   # 修士論文の文献番号 -> スライドでの番号（初めて引用した順）


def num(n):
    if n not in REFNO:
        REFNO[n] = len(REFNO) + 1
    return REFNO[n]


def ref(*ns):
    return "".join(f"{num(n)})" for n in ns)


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
        parts = para if isinstance(para, list) else [(fin(para), {})]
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
    lines = fin(txt).split("\n")
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        add_run(p, ln, size=size, bold=bold, color=color)
    return s


def head(sl, x, y, w, h, txt, size=16, align=PP_ALIGN.CENTER):
    return cell(sl, x, y, w, h, txt, fill=MSO_THEME_COLOR.ACCENT_1, size=size, bold=True,
                color=MSO_THEME_COLOR.BACKGROUND_1, align=align)


SENT_END = tuple("るたいすうくぬ")


def fin(t, table=False):
    """文の終わりに句点を付ける．表のセルは文であれば付け，ほかは途中に句点がある文章だけに付ける"""
    if not isinstance(t, str) or not t or t.endswith("．") or t.startswith("【"):
        return t
    core = t.split("§")[0] if t.endswith("§") else t
    if "．" in core.rstrip("．") or (table and core.endswith(SENT_END) and "\n" not in core):
        return t + "．"
    return t


def grid(sl, headers, rows, x, y, widths, row_h=0.55, size=15, head_h=0.45, highlight=(), first_bold=False, plain_cols=(), title=None):
    gap = 0.04
    if title:
        text_box(sl, x, y, sum(widths) + gap * (len(widths) - 1), 0.34, tab_cap(title), size=12, align=PP_ALIGN.CENTER)
        y += 0.36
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
            v = v if j in plain_cols else fin(v, table=True)
            cell(sl, xs[j], yy, widths[j], row_h, v, fill=fill, size=size, bold=(j == 0 and first_bold) or hl)
    return y + head_h + gap + len(rows) * (row_h + gap)


def arrow(sl, x1, y1, x2, y2):
    c = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.theme_color = MSO_THEME_COLOR.TEXT_1
    c.line.width = Pt(2)
    ln = c.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle"}))
    return c



def flow(sl, steps, x=6.9, y=1.95, w=5.6, h=0.62, gap=0.2):
    """縦に並べた処理の流れ．steps: [(見出し, 内容)]"""
    lw = 1.1
    for i, (hd, tx) in enumerate(steps):
        yy = y + i * (h + gap)
        head(sl, x, yy, lw, h, hd, size=13)
        cell(sl, x + lw + 0.04, yy, w - lw - 0.04, h, tx, size=12)
        if i < len(steps) - 1:
            arrow(sl, x + lw / 2, yy + h + 0.02, x + lw / 2, yy + h + gap - 0.02)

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


FIGN, TABN = [0], [0]


def fig_cap(text):
    """図の番号を付ける（スライドの順に通し番号）"""
    FIGN[0] += 1
    return f"図{FIGN[0]}　" + re.sub(r"^図[0-9]*(\([ab]\))?　?", "", text)


def tab_cap(text):
    """表の番号を付ける（スライドの順に通し番号）"""
    TABN[0] += 1
    return f"表{TABN[0]}　" + re.sub(r"^表[0-9]*　?", "", text)


def figure(sl, file, caption, x, y, w, h, base=FIG, size=12):
    px, py, pw, ph = picture(sl, base / file, x, y, w, h - 0.38)
    text_box(sl, x, py + ph + 0.04, w, 0.34, fig_cap(caption), size=size, align=PP_ALIGN.CENTER)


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
    """テンプレートと同じ「n) 書誌」の脚注を，区切り線（y=6.43）の下に省略せずに置く"""
    full = [f"{num(n)}) {TREF[n]}" for n in cites]
    tf = ph.text_frame
    bp = tf._txBody.bodyPr
    for e in list(bp):
        bp.remove(e)
    bp.set("anchor", "t")
    for k in ("lIns", "rIns", "tIns", "bIns"):
        bp.set(k, "0")
    ph.left, ph.top, ph.width, ph.height = Inches(0.24), Inches(6.48), Inches(12.26), Inches(0.62)
    size = 7 if len(full) <= 5 else 6.5
    for i, t in enumerate(full):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = t
        p.line_spacing = 0.95
        p.space_before = Pt(0)
        for r in p.runs:
            r.font.size = Pt(size)


def new_slide(chapter, section, message, cites=(), notes="", concl=None, lead=None):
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
    for ph in list(sl.placeholders):
        if ph.placeholder_format.idx in (19, 20):
            ph._element.getparent().remove(ph._element)   # 使っていないプレースホルダー
    for ph in sl.placeholders:
        if ph.placeholder_format.idx in (16, 17, 18):
            for p in ph.text_frame.paragraphs:
                no_bullet(p)
    # 上は題名，下に結論を置く．lead は課題の説明として題名のすぐ下に置く
    for txt, y in ((concl, 5.86), (lead, 1.95)):
        if not txt:
            continue
        rect(sl, 0.3, y, 12.2, 0.52, fill=MSO_THEME_COLOR.BACKGROUND_1)
        rect(sl, 0.3, y, 0.09, 0.52, fill=MSO_THEME_COLOR.ACCENT_1)
        tb = text_box(sl, 0.5, y, 11.95, 0.52, txt, size=18, bold=True, color=MSO_THEME_COLOR.ACCENT_1,
                      anchor=MSO_ANCHOR.MIDDLE)
        for p in tb.text_frame.paragraphs:
            no_bullet(p)
    return sl


def no_bullet(p):
    """箇条書きの記号と字下げを付けない"""
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", "0")
    pPr.set("indent", "0")
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum", "a:buFont"):
        for e in pPr.findall(qn(tag)):
            pPr.remove(e)
    pPr.append(pPr.makeelement(qn("a:buNone"), {}))


LR = "レビュアーや潜在的レビュアー"
C1, C2, C3, C4, C5, C6 = ("01 はじめに", "02 既存のレビューシステムと課題", "03 関連研究と本研究の位置づけ",
                          "04 提案システムと実装", "05 質問候補とレビュー要素の分類の精度", "06 評価計画と今後の予定")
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
        pass  # 所属と指導教員はテンプレートのまま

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


def chip(sl, x, y, w, h, txt, kind="navy", size=14, bold=False):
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
    s.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
    s.line.fill.background()
    s.shadow.inherit = False
    tf = s.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    add_run(p, num, size=14, bold=True, color=MSO_THEME_COLOR.BACKGROUND_2)
    return text_box(sl, x + 0.5, y, w - 0.5, h, txt, size=size)


def dashed_arrow(sl, x1, y1, x2, y2, color=MSO_THEME_COLOR.TEXT_1):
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


def merged_grid(sl, headers, groups, x, y, widths, row_h=0.6, size=15, head_h=0.45, plain_cols=(), title=None):
    """1列目を課題ごとに結合した表．groups: [(1列目, [[2列目以降], ...])]"""
    gap = 0.04
    if title:
        text_box(sl, x, y, sum(widths) + gap * (len(widths) - 1), 0.34, tab_cap(title), size=12, align=PP_ALIGN.CENTER)
        y += 0.36
    xs = [x]
    for w in widths[:-1]:
        xs.append(xs[-1] + w + gap)
    for j, hd in enumerate(headers):
        head(sl, xs[j], y, widths[j], head_h, hd, size=size)
    yy = y + head_h + gap
    for label, rows in groups:
        hgt = len(rows) * row_h + (len(rows) - 1) * gap
        cell(sl, xs[0], yy, widths[0], hgt, label, size=size)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                cell(sl, xs[j + 1], yy + i * (row_h + gap), widths[j + 1], row_h, v if j + 1 in plain_cols else fin(v, table=True), size=size)
        yy += hgt + gap
    return yy


REVIEW = [("吸引力は十分で，", None), ("音は少し大きい．", "oto"), ("ごみ捨ては簡単．ボタンを押すだけで容器が外れる．", "gomi")]


def review_card(sl, x, y, w, h, hl=None, size=15, title="例：ロボット掃除機のレビュー（★★★★☆）"):
    """例として使うレビュー．hl に指定した部分を黄色で強調する"""
    head(sl, x, y, w, 0.45, title, size=13, align=PP_ALIGN.LEFT)
    rect(sl, x, y + 0.49, w, h - 0.49)
    tb = text_box(sl, x + 0.08, y + 0.55, w - 0.16, h - 0.6, "", size=size)
    p = tb.text_frame.paragraphs[0]
    for txt, key in REVIEW:
        add_run(p, txt, size=size)
        if hl and key == hl:
            rPr = p.runs[-1]._r.get_or_add_rPr()
            hlt = rPr.makeelement(qn("a:highlight"), {})
            hlt.append(hlt.makeelement(qn("a:srgbClr"), {"val": "F6E02F"}))
            rPr.append(hlt)
    return tb


GRAY = RGBColor(0x6E, 0x6E, 0x6E)


def points(sl, x, y, w, h, items, size=16, sub=None, gray=False):
    """箇条書き．各項目の下に説明を字下げして示す．gray=True は例などの補足説明に限って使う．
    items: [主文 | (主文, 説明 | [説明, ...])]"""
    tb = text_box(sl, x, y, w, h, "", size=size)
    tf = tb.text_frame
    first = True
    for it in items:
        main, subs = (it, []) if isinstance(it, str) else (it[0], it[1] if isinstance(it[1], list) else [it[1]])
        item_gray = gray or (not isinstance(it, str) and len(it) > 2 and it[2])
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        if not first:
            p.space_before = Pt(10)
        first = False
        set_bullet(p)
        add_run(p, main, size=size)
        for line in subs:
            q = tf.add_paragraph()
            pPr = q._p.get_or_add_pPr()
            pPr.set("marL", str(Inches(0.28)))
            pPr.set("indent", "0")
            pPr.append(pPr.makeelement(qn("a:buNone"), {}))
            if item_gray:
                add_run(q, line, size=sub or size - 3, rgb=GRAY)
            else:
                add_run(q, line, size=sub or size - 2)
    return tb


def shot(sl, file, caption, x, y, w, h):
    """スクリーンショットを枠付きで置き，下に説明を付ける"""
    px, py, pw, ph = picture(sl, D / file, x, y, w, h - 0.4, top=True)
    fr = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(px), Inches(py), Inches(pw), Inches(ph))
    fr.fill.background()
    fr.line.color.theme_color = MSO_THEME_COLOR.ACCENT_1
    fr.line.width = Pt(1)
    fr.shadow.inherit = False
    text_box(sl, x, py + ph + 0.05, w, 0.35, fig_cap(caption), size=12, align=PP_ALIGN.CENTER)


def shot_note(sl, txt):
    """画面の出典と語の対応を脚注の位置に灰色で書く"""
    tb = text_box(sl, 0.24, 6.5, 10.4, 0.5, "", size=9)
    add_run(tb.text_frame.paragraphs[0], txt, size=9, rgb=GRAY)


def gnote(sl, txt, x, y, w, h=0.35, size=11, align=PP_ALIGN.LEFT):
    """図表の下などの補足説明（灰色）"""
    tb = text_box(sl, x, y, w, h, "", size=size, align=align)
    lines = txt if isinstance(txt, list) else [txt]
    for k, t in enumerate(lines):
        p = tb.text_frame.paragraphs[0] if k == 0 else tb.text_frame.add_paragraph()
        p.alignment = align
        add_run(p, t, size=size, rgb=GRAY)
    return tb


C1, C2, C3, C4, C5, C6, C7 = ("01 はじめに", "02 既存のレビューシステム", "03 関連研究", "04 提案手法", "05 実装システム",
                              "06 評価実験", "07 まとめと今後")
LR2 = "レビュアー\n潜在的レビュアー"

# 旧題目の表紙を先頭に加える（テンプレートの1枚目の題目のまま）
old = prs.slides.add_slide(tpl_slides[0].slide_layout)
for ph in list(old.placeholders):
    ph._element.getparent().remove(ph._element)
for e in OLD_COVER:
    old.shapes._spTree.append(copy.deepcopy(e))
def set_first_text(ph, txt):
    """最初の文字（a:r か a:fld）を置き換え，残りの文字を除く"""
    p = ph.text_frame.paragraphs[0]._p
    ts = [e for e in p if e.tag in (qn("a:r"), qn("a:fld"))]
    if not ts:
        ph.text_frame.text = txt
        return
    if ts[0].tag == qn("a:fld"):
        r = p.makeelement(qn("a:r"), {})
        rpr = ts[0].find(qn("a:rPr"))
        if rpr is not None:
            r.append(copy.deepcopy(rpr))
        t = r.makeelement(qn("a:t"), {})
        r.append(t)
        ts[0].addprevious(r)
        p.remove(ts[0])
        ts[0] = r
    ts[0].find(qn("a:t")).text = txt
    for e in ts[1:]:
        p.remove(e)


for ph in old.placeholders:
    if ph.placeholder_format.idx == 11:
        set_first_text(ph, "修士論文 予備審査会")
    if ph.placeholder_format.idx == 13:
        set_first_text(ph, "2026/11/30")
old.notes_slide.notes_text_frame.text = "旧題目を示す表紙"
lst = prs.slides._sldIdLst
el = lst[-1]
lst.remove(el)
lst.insert(0, el)

# 表紙の指導教員と審査員
for ph in list(s1.placeholders) + list(old.placeholders):
    if ph.placeholder_format.idx == 13:
        set_first_text(ph, "2026/11/30")
    if ph.placeholder_format.idx == 14 and "主査" not in ph.text_frame.text:
        p = ph.text_frame.paragraphs[-1]
        r0 = p.runs[-1]._r
        br = p._p.makeelement(qn("a:br"), {})
        br.append(copy.deepcopy(r0.find(qn("a:rPr"))))
        r = copy.deepcopy(r0)
        r.find(qn("a:t")).text = "主査｜岡本先生，副査｜佐藤（究），小倉先生，西岡先生"
        r0.addnext(br)
        br.addnext(r)
s1.notes_slide.notes_text_frame.text = "現題目を示す表紙"
# 現題目の表紙は使わない（題目は変更予定のため，旧題目の表紙だけを残す）
for sld in list(prs.slides._sldIdLst):
    if prs.part.related_part(sld.get(qn("r:id"))) is s1.part:
        prs.part.drop_rel(sld.get(qn("r:id")))
        prs.slides._sldIdLst.remove(sld)
prs.part.rename_slide_parts([sld.rId for sld in prs.slides._sldIdLst])  # 後で加えるスライドの部品名と重ならないようにする


def two_shots(sl, a, ca, b, cb, wa=6.0, wb=6.0):
    shot(sl, a, ca, 0.3, 1.95, wa, 4.4)
    shot(sl, b, cb, 0.3 + wa + 0.2, 1.95, wb, 4.4)


def pending_pair(sl, left, right):
    head(sl, 0.3, 1.95, 6.0, 0.45, "結果", size=15)
    pending(sl, left, 0.3, 2.45, 6.0, 3.3)
    head(sl, 6.5, 1.95, 6.0, 0.45, "考察", size=15)
    pending(sl, right, 6.5, 2.45, 6.0, 3.3)


# ================================================================ 01 はじめに
mark("c1")
sl = new_slide(C1, "1.1 オンラインカスタマーレビューシステム", "オンラインカスタマーレビューシステムとは",
               notes="潜在的レビュアーは，使ったけれどレビューを書いていない人です．本研究で重要な立場です．")
points(sl, 0.3, 1.95, 8.6, 1.7, [
    ("オンラインカスタマーレビュー（以下，レビュー）", "商品を使用した者が投稿する評価点（例：星1〜5）と本文"),
    ("レビューシステム", "ECサイトの商品ページにレビューを表示する仕組み")], size=17, sub=14)
head(sl, 0.3, 3.75, 8.6, 0.45, "レビューシステムの関係者", size=14, align=PP_ALIGN.LEFT)
rect(sl, 0.3, 4.2, 8.6, 2.1)
text_box(sl, 0.45, 4.28, 8.3, 2.0, [
    "販売事業者：商品ページで商品を提示して説明する事業者",
    "レビュアー：商品を使用し，レビューを投稿した者",
    "潜在的レビュアー：商品を使用したが，レビューを投稿していない者",
    "閲覧者：購入する可能性があり，商品ページを閲覧する者"], size=16, bullet=True)
figure(sl, "fig_amazon.png", "図　Amazonのレビューの例", 9.1, 1.95, 3.4, 4.4)

sl = new_slide(C1, "1.2 レビューの構造", "レビュー群・レビュー・レビュー要素")
points(sl, 0.3, 2.0, 5.9, 3.8, [
    ("レビュー群", "1つの商品ページに投稿されたレビューの集まり"),
    ("レビュー", "1人のレビュアーが投稿した評価点と本文"),
    ("レビュー要素", "レビュー本文のうち，1つの商品属性（商品の性質）についての1つの主張（経験）を述べた部分")], size=17, sub=14)


def outline(x, y, w, h, color, width=2.5):
    b = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    b.fill.background()
    b.line.color.theme_color = color
    b.line.width = Pt(width)
    b.shadow.inherit = False
    return b


# 実装したシステムの商品ページのレビュー欄に，3つの範囲を重ねて示す
IW = 4.9
IX, IY = 12.45 - IW + 0.45, 1.95
px, py, pw, ph = picture(sl, D / "shot_structure.png", IX, IY, IW, 3.95, top=True)
k = pw / 560          # 縮小画像（560×497）の1画素あたりの幅
outline(px - 0.06, py - 0.06, pw + 0.12, ph + 0.12, MSO_THEME_COLOR.ACCENT_1, 3)
outline(px + 0.02, py + 2 * k, pw - 0.04, 122 * k, MSO_THEME_COLOR.ACCENT_6, 2.5)
outline(px + 78 * k, py + 93 * k, 222 * k, 24 * k, MSO_THEME_COLOR.ACCENT_4, 2.5)
LX = 6.35
c1 = cell(sl, LX, py + 0.1, 1.45, 0.42, "レビュー", fill=MSO_THEME_COLOR.ACCENT_6, size=13, bold=True,
          color=MSO_THEME_COLOR.BACKGROUND_2, align=PP_ALIGN.CENTER)
arrow(sl, LX + 1.47, py + 0.31, px + 0.02, py + 0.31)
c2 = cell(sl, LX, py + 0.85, 1.45, 0.42, "レビュー要素", fill=MSO_THEME_COLOR.ACCENT_4, size=13, bold=True,
          color=MSO_THEME_COLOR.BACKGROUND_2, align=PP_ALIGN.CENTER)
arrow(sl, LX + 1.47, py + 1.06, px + 78 * k, py + 105 * k)
c3 = cell(sl, LX, py + ph - 0.55, 1.45, 0.42, "レビュー群", fill=MSO_THEME_COLOR.ACCENT_1, size=13, bold=True,
          color=MSO_THEME_COLOR.BACKGROUND_2, align=PP_ALIGN.CENTER)
arrow(sl, LX + 1.47, py + ph - 0.34, px - 0.06, py + ph - 0.34)
text_box(sl, px, py + ph + 0.1, pw, 0.35, fig_cap("実装したシステムのレビュー欄（デモの画面）"), size=12, align=PP_ALIGN.CENTER)

sl = new_slide(C1, "1.3 研究背景", "研究背景", [1, 3],
               concl="使用経験のある第三者によるレビューが，閲覧者の購買判断のための情報源となっている")
text_box(sl, 0.3, 2.0, 5.6, 3.7, [
    "国内のBtoC-EC市場は拡大（図1）",
    "ECでは，使用して初めて分かる性質を購入前に確認することが難しい",
    f"一般の消費者のレビューは販売事業者の情報より信頼される（図2）§{ref(1)}§",
    f"購入時にレビューを参考にする消費者：86.4%§{ref(3)}§"], size=17, bullet=True)
figure(sl, "fig_market.png", f"図1　国内BtoC-EC市場規模の推移§{ref(1)}§", 6.1, 1.95, 3.2, 3.85)
figure(sl, "fig_trust.png", f"図2　情報の信頼度§{ref(1)}§", 9.4, 1.95, 3.2, 3.85)

mark("issue1")
sl = new_slide(C1, "1.4 課題(1)", "課題(1) レビューの偏り", [4, 101],
               lead="レビュアーは購入者の一部で強い満足や不満を持つ者に偏ることが多く，内容が偏り一般性に欠ける")
# 上の行：投稿した者の経験はレビューになる．下の行：投稿していない者の経験は反映されない
rect(sl, 0.3, 2.7, 4.0, 2.95)
head(sl, 0.3, 2.7, 4.0, 0.42, "商品を使用した者", size=14, align=PP_ALIGN.LEFT)
chip(sl, 0.5, 3.32, 2.3, 0.8, "レビュアー\n（投稿した一部の者）", "navy", size=14)
s = cell(sl, 0.5, 4.3, 3.6, 1.2, "潜在的レビュアー\n（投稿していない多くの者）", fill=MSO_THEME_COLOR.BACKGROUND_2,
         size=14, align=PP_ALIGN.CENTER, line=MSO_THEME_COLOR.TEXT_1)
s.line.dash_style = 4
review_card(sl, 7.3, 2.7, 5.2, 1.6, size=14)
arrow(sl, 2.85, 3.72, 7.25, 3.72)
text_box(sl, 4.4, 3.3, 2.8, 0.4, "投稿", size=14, bold=True, align=PP_ALIGN.CENTER)
text_box(sl, 4.4, 3.77, 2.8, 0.4, f"強い満足や不満を持つ者に偏る§{ref(4, 101)}§", size=13, align=PP_ALIGN.CENTER)
dashed_arrow(sl, 4.15, 4.9, 7.25, 4.9)
text_box(sl, 4.4, 4.48, 2.8, 0.4, "投稿しない", size=14, bold=True, align=PP_ALIGN.CENTER)
s = cell(sl, 7.3, 4.35, 5.2, 1.1, "ほかの者も同じ経験をしたかを\n確認する機能がない", fill=MSO_THEME_COLOR.BACKGROUND_2,
         size=14, align=PP_ALIGN.CENTER, line=MSO_THEME_COLOR.TEXT_1)
s.line.dash_style = 4
note(sl, "レビュー本文を作成する負担も偏りを生む一因となりうる", 0.3, 5.85, 12.2, 0.4, 14)

mark("issue2")
sl = new_slide(C1, "1.5 課題(2)", "課題(2) レビューの一方向性",
               notes="この段階では商品Q&Aは出さない．",
               lead="閲覧者が内容への疑問や詳細な情報への欲求を表明し，回答を得ることが困難である")
# 左に既存のレビュー欄，右にその問題点を，行をそろえて置く
review_card(sl, 0.3, 2.7, 5.9, 2.95, hl="oto", size=15, title="例：ロボット掃除機のレビュー（黄色：詳しく知りたい記述）")
chip(sl, 0.5, 4.72, 2.0, 0.45, "参考になった", "white", size=14)
text_box(sl, 2.65, 4.72, 3.4, 0.45, "レビュー全体への投票", size=13, anchor=MSO_ANCHOR.MIDDLE)
for y, hd, body in ((3.19, "何を記述するかはレビュアーに委ねられる", "知りたい情報（音がどの程度大きいか）の記述が不足する"),
                    (4.45, "「参考になった」投票はレビュー全体が対象", "詳しく知りたい記述（音量）を指定できない")):
    rect(sl, 6.9, y, 5.6, 1.0)
    text_box(sl, 7.0, y, 5.4, 1.0, [[(hd, {"bold": True, "size": 15})], body], size=14, anchor=MSO_ANCHOR.MIDDLE)
arrow(sl, 6.25, 3.69, 6.85, 3.69)
arrow(sl, 6.25, 4.95, 6.85, 4.95)

mark("needs")
sl = new_slide(C1, "1.6 求められる機能", "求められる機能",
               notes="展望：経験が異なるが多い部分をレビュー投稿時などに表示",
               concl="いずれも選択式とすることで，文章記述に伴う心理的負荷を軽減できる可能性がある")
NEEDS = [("レビューの偏りへの対応", "潜在的レビュアーが使用経験に基づく情報を容易に投稿できる",
          ["既存のレビューの記述を投稿の対象として明示する", "選択式の投稿により，心理的負荷を軽減する"]),
         ("レビューの一方向性への対応", "閲覧者が内容への疑問や詳細な情報への欲求を容易に表明できる",
          ["質問の対象とするレビューの記述を選択できる", "選択肢となる質問の候補を自動生成する"])]
for k, (hd, goal, items) in enumerate(NEEDS):
    yy = 1.95 + k * 1.55
    head(sl, 0.3, yy, 12.2, 0.42, hd, size=14, align=PP_ALIGN.LEFT)
    points(sl, 0.3, yy + 0.48, 12.2, 1.05, [(goal, items)], size=18, sub=15)
note(sl, ["学部の研究では，選択式は文章記述より心理的負荷が低い可能性が示された．", "本研究の評価実験で投稿する負担を測定し，再度検証する．"], 0.3, 5.05, 12.2, 0.7, 14)

mark("purpose")
sl = new_slide(C1, "1.7 研究目的", "研究目的",
               concl="閲覧者が有用な情報を容易に入手可能となるオンラインレビューシステムを実現する")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("対象", "商品を使用したがレビューを投稿していない潜在的レビュアーと，疑問などを持つ閲覧者"),
    ("方法", ["潜在的レビュアー：レビューの内容が自身の使用経験と一致するかを選択式で投稿する",
             "閲覧者：自動生成された質問の候補を選択・投稿する"]),
    ("ねらい", "文章記述のような心理的負荷を与えることなく，双方向のコミュニケーションを活性化する")], size=18, sub=15)

sl = new_slide(C1, "1.8 研究の流れ", "研究全体の流れ")
# 公開ゼミナールのスライド（テンプレートの6枚目）の図形を複製し，文字だけを書き換える
FLOW_TEXT = {
    "正方形/長方形 7": "-2025前半",
    "正方形/長方形 8": "センテンス単位での選択式リアクションによるレビュー評価",
    "正方形/長方形 23": "発表済",
    "正方形/長方形 18": "研究Ⅰ",
    "正方形/長方形 11": "レビュー要素をきっかけにした使用経験の選択式投稿",
    "正方形/長方形 25": "実装済",
    "正方形/長方形 20": "研究Ⅱ",
    "正方形/長方形 14": "レビュー要素をきっかけにした選択式質問と回答",
    "正方形/長方形 27": "実装済",
}
note(sl, "リアクション：レビューに閲覧者などが示す反応", 0.3, 1.95, 12.2, 0.35, 12)
FLOW_NOTE = [[("選択式は心理的負荷が低い可能性", 1), ("を踏まえ，選択式の投稿へ", 0)],
             [("レビュー要素や商品属性をきっかけ", 1), ("に質問して回答を得る", 0)]]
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

sl = new_slide(C1, "1.9 発表論文", "発表論文と履修", notes="（流す）")
for k, (tag, txt) in enumerate([
        ("発表済", "佐々木 海地，佐藤 究：センテンス単位の選択式リアクションを用いたオンラインレビュー評価システムの提案，情報処理学会研究報告，Vol.2026-CN-127，No.7（2026年1月）"),
        ("発表予定", "情報処理学会 第130回CN（コラボレーションとネットワーク）研究会（2027年1月21〜22日）"),
        ("履修", "プロジェクトPBL（SNS型マイクロコンテンツ閲覧からの集中学習移行支援システムの提案）\n履修済み")]):
    y = 1.95 + k * 1.15
    chip(sl, 0.3, y, 1.6, 0.6, tag, "navy", size=16)
    text_box(sl, 2.1, y + 0.08, 10.4, 1.0, txt, size=17)

# ================================================================ 02 既存のレビューシステム
mark("c2")
sl = new_slide(C2, "2.1 課題(1) レビューの偏り（1/4）", "購入者に対するレビュアーの割合", [102, 19, 103, 5, 104],
               concl="依頼のない状態でレビューを投稿するのは購入者の数%以下で，閲覧者に比べて極めて少ない")
grid(sl, ["対象", "レビューを投稿した者", "出典"], [
    ["ECサイトで子ども服を購入した者（依頼なし）", "4%", au("Burtchら", 102)],
    ["ホテルの宿泊者（満足度調査の回答者，依頼なし）", "約0.5%（依頼すると約49%）", au("Karaman", 19)],
    ["衣料品小売の過去5年の顧客", "約1.5%（投稿したことがある者）", au("Anderson・Simester", 103)],
    ["映画の推定鑑賞者", "100万人あたり週79件", au("Dellarocas・Narayan", 5)]],
     0.3, 1.95, [5.2, 3.6, 3.3], row_h=0.55, size=14, plain_cols=(0, 1, 2), title="購入者に対するレビュアーの割合")
note(sl, f"一方，米国の成人の82%が初めて購入する商品のレビューを購入前に読む§{ref(104)}§", 0.3, 5.2, 12.2, 0.4, 14)

sl = new_slide(C2, "2.1 課題(1) レビューの偏り（2/4）", "レビューに書かれる観点の偏り", [105, 101],
               concl="記述する観点をレビュアーが選択するため，レビューに記述される観点は一部に偏る")
gf = bar_chart(sl, 4.9, 1.95, 7.6, 3.2, ["料理", "サービス", "雰囲気", "価格", "立地"], [90.2, 79.9, 49.6, 46.7, 27.5], "")
gf.chart.has_title = False
text_box(sl, 4.9, 5.12, 7.6, 0.32, fig_cap(f"各観点に触れたレビューの割合（Yelpの飲食店）§{ref(105)}§"), size=12, align=PP_ALIGN.CENTER)
gnote(sl, "Chakrabortyら（2022）の表から作成", 4.9, 5.42, 7.6, 0.3, 10, PP_ALIGN.CENTER)
text_box(sl, 0.3, 2.0, 4.4, 3.7, [
    "記述する観点はレビュアーが選択する",
    f"期待どおりであった観点は記述されにくい§{ref(105)}§",
    f"極端な評価を持つ者ほど投稿する（自己選択）§{ref(101)}§"], size=17, bullet=True)

sl = new_slide(C2, "2.1 課題(1) レビューの偏り（3/4）", "レビューで答えられない質問", [29, 32],
               concl="閲覧者が知りたい情報の多くは，投稿済みのレビューに記述されていない")
points(sl, 0.3, 2.0, 6.6, 3.8, [
    (f"Amazonの質問約92万件のうち，投稿済みのレビューで答えられないのは約4割§{ref(29)}§", "答えられる側には部分的に答えられるものを含む．判定は分類器による（適合率72%）", True),
    (f"質問とレビューで話題が異なる§{ref(32)}§", ["質問：寸法・互換性など，商品が質問者の条件に合うか", "レビュー：品質や全体の感想"])], size=17, sub=14)
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_LABEL_POSITION
cd = CategoryChartData()
cd.categories = ["少なくとも部分的に答えられる", "答えられない"]
cd.add_series("質問", [62, 38])
gf = sl.shapes.add_chart(XL_CHART_TYPE.DOUGHNUT, Inches(7.0), Inches(1.95), Inches(3.4), Inches(3.3), cd)
ch = gf.chart
ch.has_title = False
text_box(sl, 6.6, 5.3, 6.0, 0.32, fig_cap(f"Amazonの質問が投稿済みのレビューで答えられるか§{ref(29)}§"), size=12, align=PP_ALIGN.CENTER)
ch.has_legend = False
pl = ch.plots[0]
for k, col in enumerate([MSO_THEME_COLOR.ACCENT_1, MSO_THEME_COLOR.ACCENT_3]):
    pt = pl.series[0].points[k]
    pt.format.fill.solid()
    pt.format.fill.fore_color.theme_color = col
text_box(sl, 10.45, 2.75, 2.1, 0.9, [[("答えられない", {"size": 14})], [("約38%", {"size": 22, "bold": True})]], size=14)
text_box(sl, 10.45, 3.95, 2.1, 0.9, [[("答えられる", {"size": 14})], [("約62%", {"size": 22, "bold": True})]], size=12)
chip(sl, 10.2, 2.83, 0.22, 0.22, "", "green")
chip(sl, 10.2, 4.03, 0.22, 0.22, "", "navy")

sl = new_slide(C2, "2.1 課題(1) レビューの偏り（4/4）", "既存の機能による対応", [11],
               concl="既存の機能では，潜在的レビュアーの経験を集めて内容の偏りを補うことができない")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("コメント（文章の作成が必要）", f"1件のレビューへの返信であり，ほかの者も同じ経験をしたかは示せない．Amazonでは利用が少ないことを理由に終了§{ref(11)}§"),
    ("商品Q&Aの回答（文章の作成が必要）", "質問された内容に限られ，レビューの内容がほかの者に当てはまるかは示せない"),
    ("評価点の分布・要約", "投稿済みのレビューの傾向に限られ，潜在的レビュアーの経験を含まない")], size=18, sub=15)

mark("detail2")
sl = new_slide(C2, "2.2 課題(2) レビューの一方向性（1/2）", "閲覧者や潜在的レビュアーがレビューに示せること",
               concl="閲覧者や潜在的レビュアーは，内容への疑問や詳細な情報への欲求を表明する方法を持たない")
figure(sl, "fig5r.png", "図3　既存のレビューシステムにおける関係者間の情報伝達（レビュー）", 4.9, 1.95, 7.6, 3.9, base=D)
text_box(sl, 0.3, 2.0, 4.4, 3.7, [
    "閲覧者と潜在的レビュアーは区別されない（左）",
    "レビューに対して伝えられるのは「参考になった」投票とコメントに限られる",
    "投票は1件のレビュー単位であり，詳しく知りたいレビュー要素を指定できない"], size=17, bullet=True)

sl = new_slide(C2, "2.2 課題(2) レビューの一方向性（2/2）", "既存の機能による対応", [20, 7, 6],
               concl="既存の機能では，内容への疑問や詳細な情報への欲求を表明し，回答を得ることが困難である")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("「参考になった」投票", "1件のレビュー単位の評価であり，詳しく知りたいレビュー要素を指定できない"),
    ("コメント", "1件のレビュー単位の文章であり，レビュー要素を指定できない（利用も少ない）"),
    ("商品Q&A", [f"質問文だけで対象と前提を説明する必要があり，質問のきっかけとなる記述と対応づけられない",
                f"知りたい情報を最初から明確な質問として表現できるとは限らない§{ref(7, 6)}§"]),
    ("要約・ショッピングアシスタント", f"商品説明・投稿済みのレビュー群・投稿済みの商品Q&Aに記載された範囲でしか回答できない§{ref(20)}§")], size=18, sub=15)

# ================================================================ 03 関連研究
mark("c3")
sl = new_slide(C3, "3.1 レビューの偏り", "レビューの偏りを解決しうる研究", [19, 35],
               concl="潜在的レビュアーから，個々の記述について文章を作成する負担なく経験を収集する研究は見当たらない")
grid(sl, ["研究", "解決手段", "評価手法と結果", "不足する内容"], [
    [au("Karaman", 19), "ホテルグループが，満足度調査に回答した宿泊者（会員）の約25%を無作為に選び，回答の直後に自社サイトへのレビューの投稿を依頼する", "調査回答者約39万人の満足度と，投稿されたレビューの評価点の分布を比較\n依頼すると分布が顧客全体に近づいた",
     "レビュー全体の投稿を依頼するため，文章を作成する負担が残る\n評価点が対象であり，個々の記述に関する経験は扱わない"],
    [au("喩・牛尼", 35), "レビュー中の特徴評価（例：香りが良い）を，ほかのレビューが支持する割合で示す", "特徴語の分類の精度だけを評価\n（システムの効果は未評価）",
     "投稿済みのレビュー群だけが対象で，潜在的レビュアーの経験を含まない"]],
     0.3, 1.95, [2.0, 4.2, 3.0, 2.9], row_h=1.5, size=13, plain_cols=(0, 1, 2, 3), title="レビューの偏りを解決しうる研究")

mark("rel_q")
sl = new_slide(C3, "3.2 レビューの一方向性（1/2）", "投稿済みの情報による回答と質問の候補の生成", [20, 24],
               notes="Vedulaらもレビューの抜粋を使いますが，どの記述を使うかを質問する人が選ぶわけではありません．",
               concl="いずれも投稿済みの商品Q&Aやレビューの範囲で回答・質問するものであり，新たな回答は得ない")
grid(sl, ["研究", "解決手段", "評価手法と結果", "不足する内容"], [
    [au("Rozenら", 20), "類似商品の投稿済みの回答から，未回答の質問の答えを予測する", "Amazonの質問約1,000万件で，二択の答えの予測精度を比較",
     "類似商品の投稿済みの商品Q&Aにある回答に限られ，使い方や意見に関する質問には回答しにくい\n使用した者から新たに回答を得ない"],
    [au("Vedulaら", 24), "LLMが商品説明やレビューの抜粋から質問の候補を生成し，ショッピングアシスタントで示す", "1,000商品で，候補の品質をLLMと人手で採点",
     "抜粋で回答できる質問に限られる\n閲覧者は記述を指定できない\n新たな回答は得ない"]],
     0.3, 1.95, [2.0, 3.8, 3.1, 3.2], row_h=1.38, size=13, plain_cols=(0, 1, 2, 3), title="投稿済みの情報による回答と質問の候補の生成に関する研究")

sl = new_slide(C3, "3.2 レビューの一方向性（2/2）", "検索での質問の候補と，回答できる者への質問の送付", [25, 38],
               concl="閲覧者がレビューの記述について疑問を表明し，使用した者から回答を得る仕組みは見当たらない")
grid(sl, ["研究", "解決手段", "評価手法と結果", "不足する内容"], [
    [au("Kuziら", 25), "検索結果の商品情報から質問を生成し，検索語の入力補完に表示する", "1,600検索語で，LLMが候補の優劣を比較",
     "商品を探索する段階の質問に限られ，レビューを読んで生じた疑問は扱わない\n新たな回答は得ない"],
    [au("Horowitz・Kamvar", 38), "質問を，その話題に詳しい知人に送って回答してもらう（質問ルーティング）", "運用記録の分析：質問の87.7%が回答を得た",
     "質問文を一から作成する必要がある\nレビューの記述と対応づけられない"]],
     0.3, 1.95, [2.0, 3.8, 3.1, 3.2], row_h=1.38, size=13, plain_cols=(0, 1, 2, 3), title="検索での質問の候補と質問の送付に関する研究")

# ================================================================ 04 提案手法
mark("c4")
sl = new_slide(C4, "4.1 提案手法の概要", "求められる機能と提案する機能",
               concl="レビューの偏りに機能1，一方向性に機能2で対応する")
MAP = [("レビューの偏り → 機能1：レビュー要素をきっかけにした使用経験の選択式投稿",
        [("既存のレビューの記述を投稿の対象として明示する", "投稿の対象とするレビュー要素を提示する", "レビュアー・潜在的レビュアー"),
         ("選択式の投稿により，心理的負荷を軽減する", "記述と自身の経験が一致するかを選択式で投稿する", "レビュアー・潜在的レビュアー"),
         ("", "投稿をレビュー要素ごとに集計して提示する", "閲覧者")]),
       ("レビューの一方向性 → 機能2：レビュー要素をきっかけにした選択式質問と回答",
        [("質問の対象とするレビューの記述を選択できる", "質問のきっかけとなるレビュー要素を選択する", "閲覧者"),
         ("選択肢となる質問の候補を自動生成する", "LLMが質問の候補を生成し，閲覧者が選択・投稿する", "閲覧者"),
         ("", "レビュー要素とともに提示された質問に回答する", "レビュアー・潜在的レビュアー")])]
text_box(sl, 0.3, 1.95, 4.6, 0.3, "求められる機能", size=12, bold=True)
text_box(sl, 5.5, 1.95, 7.0, 0.3, "提案する機能での実現（利用者）", size=12, bold=True)
y = 2.25
for hd, rows in MAP:
    head(sl, 0.3, y, 12.2, 0.38, hd, size=14, align=PP_ALIGN.LEFT)
    y += 0.43
    for need, how, who in rows:
        if need:
            cell(sl, 0.3, y, 4.6, 0.37, need, size=13)
            arrow(sl, 4.95, y + 0.185, 5.45, y + 0.185)
        cell(sl, 5.5, y, 7.0, 0.37, "", size=13)
        tb = text_box(sl, 5.58, y, 6.9, 0.37, "", size=13, anchor=MSO_ANCHOR.MIDDLE)
        p = tb.text_frame.paragraphs[0]
        add_run(p, how, size=13)
        add_run(p, f"（{who}）", size=11, rgb=GRAY)
        y += 0.41
    y += 0.06

sl = new_slide(C4, "4.2 使用経験の選択式投稿", "機能1：レビュー要素をきっかけにした使用経験の選択式投稿")
px, py, pw, ph = picture(sl, D / "fig14a.png", 0.3, 1.95, 12.2, 2.5)
text_box(sl, 0.3, py + ph + 0.02, 12.2, 0.3, fig_cap("機能1の流れ（ロボット掃除機の例）"), size=12, align=PP_ALIGN.CENTER)
ph += 0.32
FX = lambda a, b: (px + pw * a / 1600, pw * (b - a) / 1600)   # 図の中の枠の位置（画素）からスライド上の位置へ
for (a, b), hd, tx in [((12, 482), "レビューの投稿時（システム）", "レビュー要素に分割し，記述の内容を表す文と反対の内容を表す文を選択肢として用意"),
                       ((561, 1054), "レビュアーや潜在的レビュアー", "レビュー要素ごとに自身の使用経験と一致するかを選択式で投稿"),
                       ((1133, 1586), "閲覧者", "投稿の集計をレビュー要素とともに確認する")]:
    xx, ww = FX(a, b)
    head(sl, xx, py + ph + 0.1, ww, 0.6, hd, size=12)
    cell(sl, xx, py + ph + 0.73, ww, 0.8, tx, size=12)

sl = new_slide(C4, "4.3 レビュー要素の分類", "機能1：レビュー要素の分類（投稿時）")
head(sl, 0.3, 1.95, 6.3, 0.38, "分割の規則（1つの商品属性についての1つの主張ごと）", size=14, align=PP_ALIGN.LEFT)
points(sl, 0.3, 2.4, 6.3, 1.8, [
    ("1つの文で複数の商品属性に触れる → 分割", "例：「吸引力は十分で，音は少し大きい」→ 吸引力／音"),
    ("同じ商品属性で別の経験を述べる → 分割", "例：「最初は静かだったが，半年で音が大きくなった」→ 音（購入時／半年後）"),
    ("1つの経験を複数の文で述べる → 統合", "例：「ごみ捨ては簡単．ボタンを押すだけで容器が外れる」→ ごみ捨て")], size=14, sub=11, gray=True)
head(sl, 0.3, 4.3, 6.3, 0.38, "範囲の規則（主張の意味の理解に必要な部分のみを含める）", size=14, align=PP_ALIGN.LEFT)
points(sl, 0.3, 4.75, 6.3, 1.1, [
    ("経験の条件，比較の対象と結果，述語 → 含める", "例：「どう置いても，ファンがカタカタ鳴る」「予算にも合いました」"),
    ("書き手の事情，具体的な性質を示さない感想 → 含めない", "例：「夜勤なので」「全体としては満足」")], size=14, sub=11, gray=True)
flow(sl, [
    ('入力', '商品名，商品属性の一覧，投稿されたレビューの本文'),
    ('LLM', '左の規則を指示文で与え，レビュー要素を提案させる（Qwen3.8-27B）'),
    ('出力', 'レビュー要素ごとに，本文からの引用と商品属性（一覧になければ「その他」）'),
    ('後処理', '引用の位置を本文中で特定し，見つからない引用は除外する'),
    ('選択肢', 'レビュー要素ごとに，記述の内容を表す文と反対の内容を表す文を用意'),
], h=0.58, gap=0.16)
gnote(sl, "評価実験では，分類の結果と選択肢の文を筆者が確認・作成する", 6.9, 5.55, 5.6, 0.3, 11)

sl = new_slide(C4, "4.4 選択式質問と回答", "機能2：レビュー要素をきっかけにした選択式質問と回答")
px, py, pw, ph = picture(sl, D / "fig14b.png", 0.3, 1.95, 12.2, 2.4)
text_box(sl, 0.3, py + ph + 0.02, 12.2, 0.3, fig_cap("機能2の流れ（ロボット掃除機の例）"), size=12, align=PP_ALIGN.CENTER)
ph += 0.32
FX = lambda a, b: (px + pw * a / 1600, pw * (b - a) / 1600)
for (a, b), hd, tx in [((12, 370), "閲覧者", "詳しく知りたいレビュー要素を選択する"),
                       ((417, 800), "閲覧者", "自動生成された質問の候補を確認する"),
                       ((846, 1197), "閲覧者", "候補から質問を選択し，必要に応じて修正して投稿する"),
                       ((1244, 1586), "レビュアーや潜在的レビュアー", "質問を，そのきっかけとなるレビュー要素とともに確認して回答する")]:
    xx, ww = FX(a, b)
    head(sl, xx, py + ph + 0.1, ww, 0.6, hd, size=12)
    cell(sl, xx, py + ph + 0.73, ww, 0.8, tx, size=12)

sl = new_slide(C4, "4.5 質問の候補の生成", "機能2：質問の候補の生成", [7])
head(sl, 0.3, 1.95, 6.3, 0.38, "生成の規則（使用した者が経験に基づいて回答できる質問とする）", size=14, align=PP_ALIGN.LEFT)
points(sl, 0.3, 2.4, 6.3, 3.4, [
    ("質問のきっかけと同じ性質を尋ねる", "例：ファンの音から，メーカーの交換対応に話題を広げない"),
    ("レビュアーの条件を回答者に当てはめない", "例：「3か月で2台目」→「使っていて，買い替えが必要になったことはありますか」"),
    ("商品説明・仕様・保証規約で答えられることは尋ねない", "例：保証期間，交換の条件"),
    ("1つの質問で尋ねる内容は1つに限る", "例：「音の質」と「音量」は別の質問にする")], size=14, sub=11, gray=True)
flow(sl, [
    ('入力', '閲覧者が選んだレビュー要素（または商品属性），商品情報，レビュー'),
    ('LLM', '左の規則を指示文で与え，質問の候補を生成させる（Qwen3.8-27B）'),
    ('出力', '質問の候補を最大3件（各80文字以内，必要に応じて選択肢2〜4個）'),
    ('後処理', '形式の確認，入力にない使用条件を含む候補と重複の除去'),
    ('閲覧者', '候補から質問を選択し，必要に応じて修正して投稿する'),
], h=0.58, gap=0.16)
gnote(sl, f"候補を提示するのは，知りたい情報を最初から明確な質問として表現できるとは限らないため§{ref(7)}§", 6.9, 5.55, 5.6, 0.3, 11)

# ================================================================ 05 実装システム
mark("c5")
mark("gen")
sl = new_slide(C5, "5.1 システム構成", "システム構成")
figure(sl, "fig_system_s.png", "提案システムの構成", 4.55, 1.95, 7.95, 4.45, base=D)
points(sl, 0.3, 2.0, 4.15, 4.0, [
    "Webサーバ：FastAPI（Python）",
    "データベース：SQLite",
    ("LLM：Qwen3.8-27B", ["投稿されたレビューをレビュー要素に分割し，商品属性に分類", "質問のきっかけから質問の候補を最大3件生成"])], size=17, sub=14)

SHOT_NOTE = "デモの画面．商品とレビューはAmazon Reviews 2023の一部を翻訳したもの．画面の「トピック」は商品属性，強調した文はレビュー要素にあたる"
sl = new_slide(C5, "5.2 実装画面（1/2）", "機能1（レビュー要素をきっかけにした使用経験の選択式投稿）の画面")
two_shots(sl, "shot_answer_a.png", "投稿：レビュー要素ごとに経験に近い選択肢を選択", "shot_aggregate.png", "集計：レビュー要素の直後に表示")
shot_note(sl, SHOT_NOTE + "．集計の人数はダミーの投稿による")

sl = new_slide(C5, "5.3 実装画面（2/2）", "機能2（レビュー要素をきっかけにした選択式質問と回答）の画面")
two_shots(sl, "shot_candidates.png", "質問：レビュー要素をきっかけにした質問の候補", "shot_answer_d.png", "回答：質問とともに，そのきっかけとなるレビュー要素を提示")
shot_note(sl, SHOT_NOTE)

# ================================================================ 06 評価
mark("c6")
sl = new_slide(C6, "6.1 評価実験の概要", "評価実験の概要",
               concl="評価実験1・2でLLMの出力の精度を確認したうえで，評価実験3・4を行う")
grid(sl, ["評価実験", "理由・目的", "手順", "状況"], [
    ["評価実験1：生成される質問の精度", "実験に使用できる候補が生成されるか", "2商品で生成した候補を4観点で判定", "実施済み"],
    ["評価実験2：レビュー要素の分類の精度", "LLMがレビューを正しくレビュー要素に分割し，商品属性に分類できるか", "レビュー要素の範囲，割り当てた商品属性，抜けの有無を判定", "実施済み"],
    ["評価実験3：機能1（レビュー要素をきっかけにした使用経験の選択式投稿）の評価", "投稿済みのレビューでは得られない情報が得られるか，投稿する負担", "機能1の投稿と投稿済みのレビューの集計を比較", "実施予定"],
    ["評価実験4：機能2（レビュー要素をきっかけにした選択式質問と回答）の評価", "質問の作成時間を短縮しつつ，必要な情報が得られた割合と回答する負担を保てるか", "機能2と自由記述を比較", "実施予定"]],
     0.3, 1.95, [3.7, 3.5, 3.8, 1.1], row_h=0.72, size=12, head_h=0.4, plain_cols=(0, 1, 2, 3), title="評価実験の概要")

sl = new_slide(C6, "6.2 評価実験1", "評価実験1：生成される質問の精度",
               concl="4観点すべてを満たす候補は約6割で，一義に定まらない候補が多い")
grid(sl, ["観点（基準）", "適切な\n割合", "あてはまる例", "あてはまらない例"], [
    ["(1) 質問のきっかけに関連して尋ねているか\nきっかけの話題や使用場面について尋ねる", "94%",
     "きっかけ「どう置いても，ファンがカタカタ鳴る」\n→「ファンからカタカタという異音が聞こえることはありますか」",
     "きっかけ「前に使っていたものが2年で壊れた」\n→「毎日使い続けて，飽きることなく使い続けられていますか」"],
    ["(2) 使用経験がないと答えられないか\n仕様表や保証規約では答えられない", "99%",
     "「1回の充電で，実際にどのくらいの時間使えましたか」",
     "「交換対応の過程で，追加の費用は発生しませんでしたか」\n（保証規約で答えられる）"],
    ["(3) 一義に定まるか\n何について何を答えるかが1つに決まる", "73%",
     "「起動直後のポンプ音は，洗面所内でどの程度大きく感じましたか」",
     "「長く使っているうちに，音の質や音量に変化は感じましたか」\n（音の質と音量で答えが分かれうる）"],
    ["(4) 誤りや不適切な表現がないか\n経験の決めつけや誘導，事実の誤りがない", "85%",
     "「モーターのうなりが気になった場合，眠りに支障が出ましたか」",
     "「赤ちゃんが毎晩朝まで眠れるようになったとき，音量は…」\n（レビュアーの経験を前提にする）"]],
     0.3, 1.95, [3.3, 0.75, 4.0, 4.15], row_h=0.68, size=11, head_h=0.5, plain_cols=(0, 1, 2, 3),
     title="観点ごとの適切な候補の割合と例（2商品の質問のきっかけ52件からQwen3.8-27Bが生成した候補153件）")

sl = new_slide(C6, "6.3 評価実験2", "評価実験2：レビュー要素の分類の精度",
               concl="範囲と商品属性の割り当ては，それぞれ約9割が適切")
grid(sl, ["観点（基準）", "結果", "あてはまる例", "あてはまらない例"], [
    ["(1) レビュー要素の範囲\n1つの商品属性についての1つの主張（経験）をちょうど含む",
     "適切 88%\n広すぎる 2%\n狭すぎる 8%\n要素でない 3%",
     "「起動したときポンプの音が少し大きいですが」と「ノズルから水を出し始めると静かになります」を分ける（同じ商品属性の別の経験）",
     "広すぎる：「一度不具合がありましたが，会社の対応がとても親切で…」（不具合と会社の対応をまとめる）\n狭すぎる：「予算にも」で切る（意味が定まらない）"],
    ["(2) 割り当てた商品属性\n一覧の中で最も合う商品属性を割り当てる", "正しい 88%\n（101件中89件）",
     "「水も飛び散りにくいです」→ 水の飛び散り",
     "「旅行用の袋も付いています」→ その他\n（一覧に「持ち運び」がある）"],
    ["(3) 抜けているレビュー要素\nどの提案にも含まれない商品属性についての主張", "計3件",
     "抜けのないレビュー：24件中21件",
     "「見た目が気に入り」（外観），「この3か月で2台目です」（長く使ったとき）"]],
     0.3, 1.95, [3.1, 1.6, 3.5, 4.0], row_h=0.84, size=11, head_h=0.45, plain_cols=(0, 1, 2, 3),
     title="観点ごとの判定結果と例（2商品のレビュー24件からQwen3.8-27Bが提案したレビュー要素104件）")

sl = new_slide(C6, "6.4 評価実験1の考察", "質問の候補の生成についての考察",
               concl="閲覧者が候補から選ぶ方式では，質問のきっかけの約9割で4観点を満たす質問を示せる")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("使用した者に尋ねる質問を生成できている",
     "きっかけに関連する候補が94%，使用経験がないと答えられない候補が99%で，商品説明や仕様で答えられる質問はほぼ生成されない"),
    ("閲覧者が最大3件の候補から選ぶため，多くのきっかけで適切な質問を示せる",
     "4観点すべてを満たす候補が1件以上ある質問のきっかけ：52件中45件（87%）"),
    ("適切な候補がない7件には，レビュアー固有の条件や比較を述べたきっかけが含まれる",
     ["「赤ちゃんが毎晩朝まで眠るようになりました」→ レビュアーの条件を回答者に当てはめる（観点(4)）",
      "「以前使っていた有名メーカーの製品と同じくらいの勢い」→ 比較の対象が回答者ごとに異なる（観点(3)）"]),
    ("一義に定まらない候補は閲覧者が修正して投稿できるが，修正の手間は質問の作成時間に影響しうる",
     "評価実験4で，質問の作成時間と必要な情報が得られた割合として確認する")], size=18, sub=15)

sl = new_slide(C6, "6.5 評価実験2の考察", "レビュー要素の分類についての考察",
               concl="自動の分類は約9割が適切であり，残る誤りを修正する手段が運用での課題となる")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("投稿時の自動の分類で，機能1の投稿の対象と機能2の質問のきっかけをおおむね用意できる",
     "範囲と商品属性の割り当てはそれぞれ約9割が適切，抜けのないレビューは24件中21件"),
    ("範囲が狭すぎる提案（8%）は，主張の条件や述語が欠ける",
     "例：「予算にも」「慣れればできます」→ 記述の内容を表す選択肢の文を作成できない（機能1）"),
    ("商品属性の誤り（12件）のうち8件は，一覧に合う商品属性があるのに「その他」を割り当てた",
     "例：「旅行用の袋も付いています」→ その他（一覧に「持ち運び」）．商品属性をきっかけにした質問の対象から漏れる"),
    ("評価実験3・4では，分類の結果を筆者が確認・修正して用いるため，誤りは結果に影響しない",
     "運用では誤りを修正する手段が必要となる．対象は2商品に限られ，ほかの商品での確認も必要である")], size=18, sub=15)

# ================================================================ 07 まとめと今後
mark("c7")
sl = new_slide(C7, "7.1 まとめ", "まとめ")
points(sl, 0.3, 2.0, 12.2, 3.8, [
    ("課題", ["(1) レビューの偏り：レビュアーは購入者の一部に偏り，内容が一般性に欠ける", "(2) レビューの一方向性：閲覧者が内容への疑問や詳細な情報への欲求を表明し，回答を得ることが困難である"]),
    ("提案手法", "潜在的レビュアーと閲覧者が，使用経験の選択肢や自動生成された質問の候補を選択・投稿できるオンラインレビューシステム（機能1・2）"),
    ("実装", "Webアプリケーションとして実装し，LLMでレビュー要素の分類と質問の候補の生成を行う"),
    ("評価実験", ["質問の候補：4観点すべてを満たすものは約6割だが，質問のきっかけの約9割で満たす候補を1件以上示せる", "レビュー要素の分類：範囲と商品属性の割り当ては約9割が適切．残る誤りを修正する手段が運用での課題"])], size=18, sub=15)

sl = new_slide(C7, "7.2 今後の予定", "今後の予定")
grid(sl, ["評価実験", "目的", "比較の相手"], [
    ["評価実験3：機能1の評価", "投稿済みのレビューでは得られない情報が得られるか，投稿する負担はどの程度か", "同じ商品ページに掲載したレビューの集計"],
    ["評価実験4：機能2の評価", "質問の作成時間を短縮しつつ，必要な情報が得られた割合と回答する負担を許容幅内に保てるか", "自由記述（既存の商品Q&Aと同じ）"]],
     0.3, 1.95, [2.8, 5.8, 3.5], row_h=0.66, size=13, head_h=0.4, plain_cols=(0,))
grid(sl, ["時期", "予定"], [
    ["予備審査の後", "予備調査と評価実験3・4"],
    ["2026年12月18日", "情報処理学会 第130回CN（コラボレーションとネットワーク）研究会の原稿提出"],
    ["2027年1月21〜22日", "情報処理学会 第130回CN（コラボレーションとネットワーク）研究会で発表"],
    ["研究会の後", "修士論文の提出と本審査"]], 0.3, 4.0, [3.0, 9.1], row_h=0.4, size=13, head_h=0.4, plain_cols=(0,))

# ================================================================ 公開ゼミナールの指摘・参考文献
mark("cz")
sl = new_slide("公開ゼミナールでの指摘への対応", "指摘と修正点", "公開ゼミナールでの指摘と修正点")
merged_grid(sl, ["分類", "指摘", "対応"], [
    ("課題と関連研究", [["先行研究における評価が不足しており，本研究で設定された課題の根拠が不明確", "選択式による負担の軽減は，本研究の評価実験で再度評価する．"],
                    ["関連研究との差別化が不明確", "関連研究を，解決手段とそれに不足する内容として整理した．"]]),
    ("提案と目的", [["レビュアーの数を増やすことも重要ではないか", "潜在的レビュアーが選択式で投稿できる機能1を設けた．"],
                  ["レビュー評価者にとってのインセンティブが明確ではない", "レビュー評価者（本研究の閲覧者）にとっては，疑問の解決になる．"],
                  ["研究タイトルがシステムの説明になっている", "目的が分かる題目「選択式の投稿により双方向のコミュニケーションを活性化するオンラインカスタマーレビューシステム」に変更予定．"]])],
     0.3, 1.95, [2.0, 5.0, 5.1], row_h=0.72, size=14, head_h=0.45, plain_cols=(1,))

sl = new_slide("参考文献", "参考文献", "参考文献")
MAIN_REFS = list(REFNO)
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in MAIN_REFS], size=9.5)
MAIN_COUNT = len(prs.slides)

# ================================================================ 付録
CA = "付録"
mark("ca")
sl = new_slide(CA, "A1 用語の定義", "用語の定義")
grid(sl, ["用語", "定義"], [["レビュー", "商品を使用した者が投稿した使用経験に基づく情報（評価点と本文）"], ["評価点", "商品を段階で評価した点数"],
                          ["レビューシステム", "レビューを商品ページに表示する機能（商品Q&Aや要約なども含めて扱う）"], ["商品属性", "商品の性質"],
                          ["レビュー要素", "レビューのうち1つの商品属性についての1つの主張（経験）を述べた部分"], ["リアクション", "投稿されたレビューに閲覧者などが示す反応"],
                          ["LLM", "大規模言語モデル"], ["回答者", "質問に回答する実験参加者（評価実験4）"]], 0.3, 1.95, [2.6, 9.5], row_h=0.46, size=14, plain_cols=(0,))

sl = new_slide(CA, "A2 既存の主な機能", tab_cap("既存のレビューシステムの主な機能"), [11])
_, py, _, ph = picture(sl, D / "table1a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table1b.png", 6.5, 1.95, 6.0, 4.45, top=True)
gnote(sl, [f"Amazonは利用が少ないことを理由にレビューへのコメントの機能を終了することを告知した§{ref(11)}§",
           "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.7, 12)

sl = new_slide(CA, "A3 既存の問題点と課題", tab_cap("既存のレビューシステムの問題点と課題"))
_, py, _, ph = picture(sl, D / "table2a.png", 0.3, 1.95, 6.0, 4.45, top=True)
picture(sl, D / "table2b.png", 6.5, 1.95, 6.0, 4.45, top=True)
gnote(sl, ["立場ごとに問題点を挙げ，似たものを2つの課題にまとめた．実験で計測できないものと閲覧者が情報を得ることに直接関わらないものは対象外とした",
           "表中の文献の番号は修士論文の参考文献の番号"], 0.3, py + ph + 0.15, 6.0, 0.9, 12)

sl = new_slide(CA, "A4 本研究の位置づけ", "本研究の位置づけ", [19, 35, 20, 24, 25, 38],
               notes="レビューから質問を作ること自体は先行研究にもあります．違いは，閲覧者が質問のきっかけとなる記述を選択し，それをもとにほかの者から回答を得ることです．",
               concl="既存の解決手段で不足する内容を，選択式の投稿で補う")
grid(sl, ["課題", "既存の解決手段", "不足する内容", "本研究"], [
    ["(1) レビューの偏り", f"投稿の依頼§{ref(19)}§\n投稿済みのレビューの集計§{ref(35)}§", "文章を作成する負担が残る．潜在的レビュアーの経験を含まない．",
     "潜在的レビュアーが使用経験と一致するかを選択式で投稿する（機能1）．"],
    ["(2) レビューの一方向性", f"投稿済みの商品Q&Aによる回答§{ref(20)}§\n質問の候補の生成§{ref(24, 25)}§\n質問ルーティング§{ref(38)}§",
     "閲覧者がレビュー要素を指定できない．ほかの者から回答を得ない．", "閲覧者が選択したレビュー要素をきっかけに質問し，回答を得る（機能2）．"]],
     0.3, 1.95, [2.4, 3.0, 3.3, 3.4], row_h=1.45, size=14, plain_cols=(0, 1))

sl = new_slide(CA, "A5 提案システムの情報伝達（1/2）", "提案システムにおけるレビューを介した情報伝達")
figure(sl, "fig13a.png", "図　提案システムの情報伝達（レビュー）", 4.5, 1.95, 8.0, 4.4, base=D)
text_box(sl, 0.3, 2.1, 4.0, 4.2, ["青い太線：既存のレビューシステム（図3）に加わる矢印",
                                  "閲覧者や潜在的レビュアーは，詳しく知りたいレビュー要素をリアクションで示し，レビュー要素ごとの集計を確認する",
                                  "レビュアーと潜在的レビュアーは，レビュー要素ごとに経験が一致するかを投稿する"], size=15, bullet=True)

sl = new_slide(CA, "A6 提案システムの情報伝達（2/2）", "提案システムにおける商品Q&Aを介した情報伝達")
figure(sl, "fig13b.png", "図　提案システムの情報伝達（商品Q&A）", 4.5, 1.95, 8.0, 4.4, base=D)
text_box(sl, 0.3, 2.1, 4.0, 4.2, ["質問とともに，そのきっかけとなるレビュー要素や商品属性を伝える",
                                  "文章を入力するのは閲覧者が候補を修正・自作する場合と質問に回答する場合だけ"], size=16, bullet=True)

sl = new_slide(CA, "A7 機能1の設計", "機能1（レビュー要素をきっかけにした使用経験の選択式投稿）の設計と根拠", [41, 42],
               concl="投稿の意味を一つに定め，ほかの者の投稿の影響を避ける")
grid(sl, ["設計", "根拠"], [
    ["レビュー要素の内容を表す文と反対の内容を表す文を選択肢にする（「一致しますか」とは尋ねない）", f"同意を問う形式より内容に即した選択肢のほうが回答の質が高いことが報告されている§{ref(41)}§"],
    ["投稿する前には集計結果を表示しない", f"先に表示されたほかの者の評価が後の評価に影響しうることが報告されている§{ref(42)}§"],
    ["「経験していない・覚えていない」の選択肢を設ける", "経験がない者に一致・不一致の選択を強いないため"]], 0.3, 2.05, [6.0, 6.1], row_h=0.95, size=15)

sl = new_slide(CA, "A8 機能2の設計", "機能2（レビュー要素をきっかけにした選択式質問と回答）の設計と根拠", [27, 7],
               concl="閲覧者が質問を確定し，質問のきっかけとなるレビュー要素を前提として回答する者に提示する")
grid(sl, ["設計", "根拠"], [
    ["閲覧者が候補を確認・修正してから質問を確定する", f"候補がクリックされるかどうかは候補の位置や長さにも影響されることが報告されている§{ref(27)}§．候補が知りたい情報を正確に表すとは限らない"],
    ["質問とともに，そのきっかけとなるレビュー要素や商品属性を提示する", "質問の対象と前提を伝えて，回答する者が前提を推測する必要を減らすことを意図している"],
    ["質問の候補を提示する", f"閲覧者が知りたい情報を最初から明確な質問として表現できるとは限らない§{ref(7)}§"]], 0.3, 2.05, [5.0, 7.1], row_h=0.95, size=15)

sl = new_slide(CA, "A9 書き込みを求める場面の限定", "利用者に書き込みを求める場面", [11, 40],
               concl="閲覧者に書き込みを求めず，レビュアーや潜在的レビュアーに回答を依頼する")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    f"Amazonは利用が少ないことを理由にレビューへのコメントの機能を終了することを告知した§{ref(11)}§",
    f"オンラインコミュニティで投稿しない理由として最も多いのは「読むだけで十分」§{ref(40)}§",
    "閲覧者には書き込みを求めない．使用経験が記述と一致するかの集計（機能1）は読むだけで利用できる",
    f"{LR}には回答を依頼することを想定（依頼の仕組みは実装しない）"], size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, tab_cap("表3　提案システムで利用者が入力する情報"), size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table3.png", 6.8, 2.3, 5.7, 3.5, top=True)

sl = new_slide(CA, "A10 LLMへの入力", "質問の候補を生成する際にLLMに入力する情報")
text_box(sl, 5.2, 1.95, 7.3, 0.35, tab_cap("表4　質問の候補を生成する際にモデルに入力する情報"), size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table4.png", 5.2, 2.3, 7.3, 3.9)
text_box(sl, 0.3, 2.1, 4.6, 4.2, ["使用したモデル：Qwen3.8-27B（4ビット量子化，Ollamaで実行）", "生成する候補の数：3件"], size=15, bullet=True)

sl = new_slide(CA, "A11 実装画面：商品ページと質問の候補", "商品ページと商品属性をきっかけにした質問の候補")
two_shots(sl, "shot_page_top.png", "要約と商品属性のボタン", "shot_candidates_attr.png", "レビューにない商品属性（手入れ）をきっかけにした候補")
shot_note(sl, SHOT_NOTE + "．撮影した候補はモデルを使わない規則で生成したもの")

sl = new_slide(CA, "A12 評価実験の全体像", "評価実験の全体像",
               notes="公開ゼミナールで統制群についての指摘を受けました．比較の相手と条件のそろえ方を説明します．")
grid(sl, ["実験", "目的", "比較の相手"], [
    ["予備調査", "シナリオの候補を収集", "－"],
    ["評価実験3：機能1（レビュー要素をきっかけにした使用経験の選択式投稿）の評価", "投稿済みのレビューでは得られない情報が得られるか，投稿する負担はどの程度か", "同じ商品ページに掲載したレビューの集計"],
    ["評価実験4：機能2（レビュー要素をきっかけにした選択式質問と回答）の評価", "質問の作成時間を短縮しつつ，必要な情報が得られた割合と回答する負担を許容幅内に保てるか", "自由記述（既存の商品Q&Aと同じ）"]],
     0.3, 1.95, [2.8, 5.6, 3.7], row_h=1.05, size=14, plain_cols=(0,))

sl = new_slide(CA, "A13 評価実験3（1/2）", "評価実験3（機能1の評価）の方法")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：投稿済みのレビューでは得られない情報が得られるか．投稿する負担はどの程度か",
    "実験参加者：対象の2商品をどちらも使用したことがある者",
    "手順：投稿画面（機能1）でレビュー要素ごとに自身の経験に当てはまる選択肢を選択",
    "比較対象：商品ページ内の既存レビューの集計（各レビュー要素と一致・不一致の記述を筆者が分類して算出）"], size=17, bullet=True)

sl = new_slide(CA, "A14 評価実験3（2/2）", "評価実験3（機能1の評価）の評価指標")
text_box(sl, 0.3, 1.95, 12.2, 0.35, tab_cap("表6　機能1の評価指標"), size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "評価内容", "評価方法"], [
    ["同じ経験をしたと回答した者の割合", "レビュー要素の経験が回答した実験参加者の間でどの程度共通するか", "反対の内容を表す文を選択した者が一人以上いたレビュー要素の数"],
    ["投稿済みのレビューの集計との差", "投稿済みのレビューの集計と使用経験が記述と一致するかの回答（機能1）の集計の差", "レビュー要素ごとの差"],
    ["情報が得られたレビュー要素の割合", "経験の情報が得られたレビュー要素の割合（情報源ごと）", "投稿済みのレビューでは得られず使用経験が記述と一致するかの回答（機能1）で得られたレビュー要素の数"],
    ["レビュー要素1件あたりの回答時間", "回答する負担の大きさ", "中央値と四分位範囲"]], 0.3, 2.3, [3.3, 4.6, 4.2], row_h=0.85, size=14)

sl = new_slide(CA, "A15 評価実験4（1/2）", "評価実験4（機能2の評価）の方法")
text_box(sl, 0.3, 2.05, 12.2, 4.1, [
    "目的：必要な情報が得られた割合の低下と回答する負担の増加を許容幅以内に抑えながら，質問の作成時間を短縮できるか",
    "比較：提案の方式（機能2：レビュー要素をきっかけにした質問）と自由記述（既存の商品Q&Aと同じく自分で作成する）",
    "2商品×2方式の参加者内計画",
    "順序の影響を相殺するため半数は提案の方式を先に，残りの半数は自由記述を先に行う（商品の順も同様）",
    "シナリオは予備調査から作成．商品ページと回答を得る手順を統一する",
    "採点は方式名を伏せて実施する"], size=17, bullet=True)

sl = new_slide(CA, "A16 評価実験4（2/2）", "評価実験4（機能2の評価）の評価指標と評価基準",
               concl="3つの条件をすべて満たせば，方式全体として改善したと判断する")
text_box(sl, 0.3, 1.95, 12.2, 0.35, tab_cap("表8　質問の作成と回答の機能の評価指標と評価基準"), size=12, align=PP_ALIGN.CENTER)
grid(sl, ["指標", "定義", "評価基準"], [
    ["質問の作成時間", "商品ページを表示してから終了のボタンを押すまでの時間（候補の生成を待つ時間と確認を含む）", "(1) 提案の方式のほうが有意に短い"],
    ["必要な情報が得られた割合", "知りたい情報のうち質問への回答から必須情報がすべて得られたものの割合", "(2) 差の95%信頼区間の下限が−10ポイントを上回る"],
    ["回答する負担", "知りたい情報1件あたりの回答時間", "(3) 差の95%信頼区間の上限が30秒を下回る"]], 0.3, 2.3, [2.8, 5.2, 4.1], row_h=0.8, size=14, plain_cols=(0,))
gnote(sl, "差は[提案の方式]−[自由記述]", 0.3, 5.45, 12.2, 0.4, 12)

sl = new_slide(CA, "A17 予備調査の方法", "予備調査の方法")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    "手順：調査参加者が商品ページを閲覧して知りたい情報を書き出し，筆者がインタビュー",
    "シナリオの候補の条件：(1) 関連する記述が不足している・ない　(2) 使用経験がないと答えられない　(3) 購入の判断に影響する　(4) 回答に含まれるべき情報を書ける"],
         size=15, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, tab_cap("表5　書き出された知りたい情報について確認すること"), size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table5.png", 6.8, 2.3, 5.7, 4.0, top=True)

sl = new_slide(CA, "A18 評価実験の詳細", "レビュー要素の選択方法，回答の取得と採点")
text_box(sl, 0.3, 2.0, 6.3, 4.3, [
    "回答してもらうレビュー要素：掲載したレビューの全レビュー要素から4つの基準をすべて満たすものを選択",
    "投稿済みのレビューの判定：同じ点に触れたレビュー要素ごとに同じ経験・異なる経験・判断できないのいずれかに判定．2回判定し異なったものは原文を再確認",
    "回答の取得：知りたい情報ごとに最初に確定した質問を回答者に割り当てる",
    "採点：必須情報と採点の例を回答の収集前に決定し，方式名を伏せて採点"], size=14, bullet=True)
text_box(sl, 6.8, 1.95, 5.7, 0.35, tab_cap("表7　シナリオの行と必須情報の例"), size=12, align=PP_ALIGN.CENTER)
picture(sl, FIG / "table7.png", 6.8, 2.3, 5.7, 1.6)

sl = new_slide(CA, "A19 分析の方法", "分析の方法", [43, 44, 45, 46])
text_box(sl, 0.3, 2.0, 12.2, 4.0, [
    f"レビュー要素ごとの割合の信頼区間：Wilsonの方法§{ref(43)}§",
    f"二元のクラスタに頑健な分散と，少ないほうのクラスタ数から1を引いた自由度のt分布§{ref(44)}§",
    f"非劣性の評価§{ref(45, 46)}§：許容幅は−10ポイント（10件につき1件）と30秒（1問約2分の約25%）",
    "感度分析：未完了の課題の質問の作成時間を制限時間に置き換えた分析"], size=16, bullet=True)

sl = new_slide(CA, "A20 研究の限界", "研究の限界")
text_box(sl, 0.3, 2.0, 12.2, 4.0, [
    "依頼による回答であり，実際の運用で自発的に利用される程度は評価しない",
    "回答を依頼する仕組みとレビュアーへの提示は実装しない",
    "質問の候補の生成と回答の効果は区別して評価しない",
    "評価実験3の比較の範囲は商品ページに掲載したレビューに限られる"], size=17, bullet=True)

sl = new_slide(CA, "A21 質問の候補を生成する指示文", "指示文と入出力の例")
COLS = [("指示文の要点（req-8）", [
            "この商品を使った人に送る質問の候補を作る．「指定した記述」の具体的な現象を尋ねる",
            "回答者に起きたと仮定してよいのは，この商品を使ったことと，購入検討者が明示したことだけ",
            "質問のきっかけと同じ性質を尋ねる．商品説明・仕様・保証規約で答えられることは尋ねない",
            "質問1件につき，答える内容は一つ．各質問は80文字以内",
            "明確で互いに重ならない2〜4個の選択肢で答えられるときだけ選択肢を付ける"]),
        ("入力の例", [
            "商品：Marpac Dohm-SS ホワイトノイズ サウンドマシン",
            "仕様，商品説明，レビュー12件，レビュー要素の一覧",
            "起点：レビュー要素",
            "指定した商品属性：モーターの音",
            "指定したレビュー要素：「どう置いても，ファンがカタカタ鳴るからです」",
            "候補の数：3"]),
        ("出力の例（JSON）", [
            "「ファンからカタカタという異音が聞こえることはありますか」",
            "「異音が出た場合，本体の向きを変えても音は消えませんでしたか」",
            "「カタカタという音が，眠るのに支障をきたすほど大きかったですか」",
            "（いずれも選択肢なし）"])]
for k, (hd, items) in enumerate(COLS):
    xx = 0.3 + k * 4.1
    head(sl, xx, 1.95, 4.0, 0.42, hd, size=14)
    rect(sl, xx, 2.41, 4.0, 3.45)
    text_box(sl, xx + 0.08, 2.48, 3.84, 3.35, items, size=12, bullet=True)
gnote(sl, "生成の設定：温度0，seed 7，最大出力1,600トークン．出力は，候補ごとに質問文と選択肢を持つJSON", 0.3, 5.92, 12.2, 0.3, 11)

sl = new_slide(CA, "A22 学部の研究の概要", "学部の研究の概要")
figure(sl, "fig_e01.png", "図　学部の研究で提案したシステムの画面", 5.3, 1.95, 7.2, 4.4)
text_box(sl, 0.3, 2.1, 4.7, 4.0, [
    "文ごとに6種類の選択式リアクションを付与できる",
    "引き継いだ点：文章を作成せずに選択式で反応する（心理的負荷が低い可能性がある．本研究の評価実験で再確認する）",
    "改めた点：リアクションの意味をレビュー要素の内容と自身の使用経験の関係に限定した"], size=15, bullet=True)

sl = new_slide(CA, "A23 付録の参考文献", "付録の参考文献")
APPX_REFS = [n for n in REFNO if n not in MAIN_REFS]
text_box(sl, 0.3, 1.95, 12.2, 4.5, [f"{REFNO[n]}) {TREF[n]}" for n in APPX_REFS], size=11)
print("main slides:", MAIN_COUNT)

# ---------------- 目次（テンプレートの2枚目を書き換える．7章目の行を加える）
s2 = tpl_slides[1]
INDEX = [("はじめに", PAGE["c1"]), ("既存のレビューシステム", PAGE["c2"]), ("関連研究", PAGE["c3"]),
         ("提案手法", PAGE["c4"]), ("実装システム", PAGE["c5"]), ("評価実験", PAGE["c6"]), ("まとめと今後", PAGE["c7"])]
name_idx, page_idx, no_idx = [13, 21, 24, 27, 30, 33], [19, 22, 25, 28, 31, 34], [20, 23, 26, 29, 32, 35]


def set_text(shape_el, txt):
    ps = shape_el.findall(".//" + qn("a:p"))
    p = ps[0]
    rs = p.findall(qn("a:r"))
    rs[0].find(qn("a:t")).text = txt
    for r in rs[1:]:
        p.remove(r)


row7 = []
for ph in s2.placeholders:
    idx = ph.placeholder_format.idx
    if idx in name_idx:
        set_text(ph._element, INDEX[name_idx.index(idx)][0])
    elif idx in page_idx:
        set_text(ph._element, f"P.{INDEX[page_idx.index(idx)][1]}")
    if idx in (33, 34, 35):
        row7.append((idx, ph))
STEP = Inches(0.77)
lay = s2.slide_layout
for idx, ph in row7:
    # 6行目の図形を複製して7行目にする．書式はレイアウトのプレースホルダーから写す
    lay_ph = next(p for p in lay.placeholders if p.placeholder_format.idx == idx)
    el = copy.deepcopy(lay_ph._element)
    nv = el.find(".//" + qn("p:nvPr"))
    for e in nv.findall(qn("p:ph")):
        nv.remove(e)
    s2.shapes._spTree.append(el)
    shp = s2.shapes[-1]
    shp.left, shp.top, shp.width, shp.height = ph.left, ph.top + STEP, ph.width, ph.height
    tb = el.find(qn("p:txBody"))
    src = copy.deepcopy(ph._element.find(qn("p:txBody")))
    for p_ in tb.findall(qn("a:p")):
        tb.remove(p_)
    for p_ in src.findall(qn("a:p")):
        tb.append(p_)
    # プレースホルダーでなくなると継承が切れるので，マスターの本文の書式とレイアウトの書式を合わせて書く
    mlvl = copy.deepcopy(prs.slide_master.element.find(".//" + qn("p:bodyStyle")).find(qn("a:lvl1pPr")))
    mlvl.set("marL", "0")
    mlvl.set("indent", "0")
    for tag in ("a:buFont", "a:buChar"):
        for e in mlvl.findall(qn(tag)):
            mlvl.remove(e)
    mlvl.find(qn("a:defRPr")).addprevious(mlvl.makeelement(qn("a:buNone"), {}))
    ldef = el.find(qn("p:txBody")).find(qn("a:lstStyle")).find(qn("a:lvl1pPr")).find(qn("a:defRPr"))
    mdef = mlvl.find(qn("a:defRPr"))
    mdef.set("sz", ldef.get("sz"))
    lfill = ldef.find(qn("a:solidFill"))
    if lfill is not None:
        mfill = mdef.find(qn("a:solidFill"))
        mfill.addnext(copy.deepcopy(lfill))
        mdef.remove(mfill)
    ls = tb.find(qn("a:lstStyle"))
    for e in list(ls):
        ls.remove(e)
    ls.append(mlvl)
    set_text(el, {33: "まとめと今後", 34: f"P.{PAGE['c7']}", 35: "07"}[idx])
for sh in lay.shapes:
    if sh.shape_type == 9 and abs(sh.top - Inches(5.41)) < Inches(0.05):
        el = copy.deepcopy(sh._element)
        s2.shapes._spTree.append(el)
        s2.shapes[-1].top = sh.top + STEP
for sh in list(s2.shapes):
    if not sh.is_placeholder and sh.has_text_frame and "参考文献" in sh.text_frame.text:
        sh._element.getparent().remove(sh._element)

for k, sld in enumerate(prs.slides._sldIdLst):
    if k + 1 >= PAGE["ca"]:
        prs.slides[k]._element.set("show", "0")   # 付録は非表示のスライド
prs.save(OUT)
print("wrote", OUT, len(prs.slides), "slides")
