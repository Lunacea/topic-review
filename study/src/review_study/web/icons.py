"""画面で使うアイコン.

Lucide（ISC ライセンス，`static/icons/LICENSE`）の SVG をそのまま置き，中身の図形だけを
取り出して，文字の色に合わせて描く．記号の文字（✓ や ★）は環境によって字形が変わり，
読み上げでも意味が伝わりにくいので使わない．アイコンは飾りとして扱い（aria-hidden），
意味は必ず文字でも示す．
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from markupsafe import Markup

ICON_DIR = Path(__file__).parent / "static" / "icons"


@cache
def _shapes(name: str) -> str:
    text = (ICON_DIR / f"{name}.svg").read_text(encoding="utf-8")
    body = re.search(r"<svg[^>]*>(.*)</svg>", text, flags=re.DOTALL)
    if body is None:
        raise ValueError(f"アイコンの形が読めない: {name}")
    return re.sub(r"\s+", " ", body.group(1)).strip()


def icon(name: str, cls: str = "", *, filled: bool = False) -> Markup:
    """インラインの SVG．`filled` は星のように塗りつぶすときに使う."""
    fill = "currentColor" if filled else "none"
    return Markup(
        f'<svg class="icon {cls}" aria-hidden="true" focusable="false" viewBox="0 0 24 24" '
        f'fill="{fill}" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        f'stroke-linejoin="round">{_shapes(name)}</svg>'
    )
