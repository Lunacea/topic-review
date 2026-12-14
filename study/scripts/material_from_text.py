"""手作業で記録した商品ページとレビューのテキストを，study import で取り込む素材のJSONにする.

評価実験3・4では，Amazon.co.jp の商品ページのレビューを研究目的で手作業で記録して使う（D99．
docs/management/review-source-terms.md）．記録したテキストも，できたJSONも study/data/collected/ に置き，
GitHubには置かない（.gitignore で除外している）．投稿者の名前は記録しない．

入力の形式（UTF-8のテキスト．「---」の行でレビューを区切る．本文は複数行でよい）:

    商品ID: amazon-jp-B0XXXXXXX
    商品名: ○○ コードレス掃除機 XX-100
    カテゴリ: 掃除機
    仕様: 重量1.5kg／連続使用時間40分
    説明: 商品ページの説明文
    出典: Amazon.co.jp の商品ページ（2026-12-14に手作業で記録）
    ---
    評価: 4
    投稿日: 2026-05-02
    吸引力は十分です．ごみ捨ては簡単です．
    ---
    評価: 2
    投稿日: 2026-06-10
    音が大きいです．

使い方:
    python study/scripts/material_from_text.py study/data/collected/cleaner.txt study/data/collected/cleaner.json
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HEAD = {
    "商品ID": "productId",
    "商品名": "name",
    "カテゴリ": "category",
    "仕様": "spec",
    "説明": "description",
    "出典": "source",
}
FIELD = re.compile(r"^\s*([^:：]+)[:：]\s*(.*)$")


def parse(text: str) -> dict:
    blocks = re.split(r"^\s*-{3,}\s*$", text.strip(), flags=re.M)
    material: dict = {"version": 1, "edited": False}
    for line in blocks[0].splitlines():
        m = FIELD.match(line)
        if m and m.group(1).strip() in HEAD:
            material[HEAD[m.group(1).strip()]] = m.group(2).strip()
    missing = [
        k
        for k, v in HEAD.items()
        if v in ("productId", "name", "source") and not material.get(v)
    ]
    if missing:
        raise SystemExit(f"見出しの欄が足りない: {'，'.join(missing)}")
    reviews = []
    for n, block in enumerate(blocks[1:], start=1):
        rating, posted, body = None, "", []
        for line in block.strip().splitlines():
            m = FIELD.match(line)
            key = m.group(1).strip() if m else ""
            if key == "評価" and not body:
                rating = int(m.group(2).strip())
            elif key == "投稿日" and not body:
                posted = m.group(2).strip()
            else:
                body.append(line.rstrip())
        text_ = "\n".join(body).strip()
        if not text_:
            raise SystemExit(f"{n}件目のレビューの本文が空である")
        if rating is not None and not 1 <= rating <= 5:
            raise SystemExit(f"{n}件目のレビューの評価は1〜5にする")
        review = {"id": f"r{n}", "text": text_}
        if rating is not None:
            review["rating"] = rating
        if posted:
            review["postedAt"] = posted
        reviews.append(review)
    if not reviews:
        raise SystemExit("レビューがない（「---」の行で区切る）")
    material["reviews"] = reviews
    return material


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    data = parse(src.read_text(encoding="utf-8"))
    out.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(f"{out}: レビュー {len(data['reviews'])} 件")


if __name__ == "__main__":
    main()
