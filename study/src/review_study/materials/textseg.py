"""日本語の原文を短い区間に分ける.

位置はUnicodeコードポイント単位で数え，終了位置は含まない．区間の本文は
必ず `text[start:end]` と一致する．引用を組み立てるときは保存した原文から
取り出すため，この一致が崩れると根拠の表示が壊れる．

形態素解析器は使わない．括弧の対応と文末記号だけで切る規則にしてある．
外部の解析器に依存すると，版が変わったときに区間の境界が動き，過去の
判定結果との参照が合わなくなるためである．長い文は読点で分ける．
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

SENTENCE_END = "。．！？!?"
CLAUSE_END = "、，,；;"
OPEN_CLOSE = {
    "（": "）",
    "(": ")",
    "「": "」",
    "『": "』",
    "【": "】",
    "〔": "〕",
    "［": "］",
    "[": "]",
    "{": "}",
    "《": "》",
    "〈": "〉",
}
CLOSERS = set(OPEN_CLOSE.values())
TRAILING = CLOSERS | {"”", "’", '"', "'", "…", "‥"}

_WS = re.compile(r"\s")


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    text: str

    @property
    def length(self) -> int:
        return self.end - self.start


def normalize_for_storage(text: str) -> str:
    """保存する前の正規化.

    NFKCは使わない．全角の記号や数字が半角に変わると，参加者が画面で見る
    文字列が投稿された原文と変わってしまう．ここでは改行コードの統一と，
    表示を壊す制御文字の除去だけを行う．
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C"
    )


def _cut_points(text: str) -> list[int]:
    """区切る位置（その位置の直前までを一区間とする）を返す."""
    stack: list[str] = []
    cuts: list[int] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in OPEN_CLOSE:
            stack.append(OPEN_CLOSE[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
        elif ch == "\n":
            cuts.append(i + 1)
        elif ch in SENTENCE_END and not stack:
            j = i + 1
            while j < n and (text[j] in SENTENCE_END or text[j] in TRAILING):
                j += 1
            cuts.append(j)
            i = j
            continue
        i += 1
    if not cuts or cuts[-1] != n:
        cuts.append(n)
    return cuts


def _split_long(text: str, start: int, max_chars: int) -> list[Segment]:
    """長い区間を読点で分ける.

    読点がない場合は，そのまま一つの区間とする．文字数だけを理由に
    語の途中で切ることはしない．
    """
    if len(text) <= max_chars:
        return [Segment(start, start + len(text), text)]

    stack: list[str] = []
    breaks: list[int] = []
    for i, ch in enumerate(text):
        if ch in OPEN_CLOSE:
            stack.append(OPEN_CLOSE[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
        elif ch in CLAUSE_END and not stack:
            breaks.append(i + 1)
    if not breaks:
        return [Segment(start, start + len(text), text)]

    out: list[Segment] = []
    prev = 0
    for pos in breaks:
        if pos - prev >= max_chars:
            out.append(Segment(start + prev, start + pos, text[prev:pos]))
            prev = pos
    if prev < len(text):
        out.append(Segment(start + prev, start + len(text), text[prev:]))
    return out


def segment(text: str, *, max_chars: int = 120) -> list[Segment]:
    """原文を区間に分ける．空白だけの部分は区間にしない."""
    segments: list[Segment] = []
    prev = 0
    for cut in _cut_points(text):
        if cut <= prev:
            continue
        raw = text[prev:cut]
        if raw.strip():
            lead = len(raw) - len(raw.lstrip())
            trail = len(raw) - len(raw.rstrip())
            body = raw[lead : len(raw) - trail]
            segments.extend(_split_long(body, prev + lead, max_chars))
        prev = cut
    return segments


def check_coverage(text: str, segments: list[Segment]) -> None:
    """区間が原文と食い違っていないことを確かめる.

    落とした部分が空白だけであること，区間が重ならないこと，本文が
    原文の該当位置と一致することを確認する．いずれかが崩れていれば，
    引用の位置がずれるため処理を止める．
    """
    pos = 0
    for seg in segments:
        if seg.start < pos:
            raise ValueError(f"区間が重なっている: {seg}")
        gap = text[pos : seg.start]
        if gap.strip():
            raise ValueError(f"区間から漏れた本文がある: {gap!r}")
        if text[seg.start : seg.end] != seg.text:
            raise ValueError(f"区間の本文が原文と一致しない: {seg}")
        pos = seg.end
    if text[pos:].strip():
        raise ValueError(f"末尾に区間化されていない本文がある: {text[pos:]!r}")


def char_bigrams(text: str) -> set[str]:
    """文字bigram．表記が揺れる語の一致を，埋め込みとは別の手掛かりで見る."""
    body = _WS.sub("", text)
    if len(body) < 2:
        return {body} if body else set()
    return {body[i : i + 2] for i in range(len(body) - 1)}


def bigram_overlap(a: str, b: str) -> float:
    """0〜1．共通するbigramの割合（小さいほうの集合を分母にする）."""
    ga, gb = char_bigrams(a), char_bigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / min(len(ga), len(gb))
