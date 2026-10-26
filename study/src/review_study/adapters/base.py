"""モデルへの接続の入口.

接続先はここでしか切り替えない．また，生成に使えるのは文字列を返すことだけで，
外部の道具を呼び出す機能は渡さない．レビュー本文や参加者の入力は資料として
与えるものであり，モデルへの指示として扱わない．
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np


@dataclass
class ChatResult:
    text: str
    model: str
    model_digest: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    duration_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class ChatAdapter(Protocol):
    provider: str
    model: str

    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> ChatResult: ...

    def describe(self) -> dict[str, Any]: ...


class EmbedAdapter(Protocol):
    provider: str
    model: str

    def embed(self, texts: list[str]) -> np.ndarray: ...

    def describe(self) -> dict[str, Any]: ...


class AdapterError(RuntimeError):
    """接続または応答の失敗．別のモデルへ自動で切り替えることはしない."""
