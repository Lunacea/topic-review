"""モデル接続の組み立て.

組み立てるだけで，接続先の許可は確かめない（参加者の画面では，許可していない接続先への生成は失敗として
記録し，操作は止めない）．送る前の確認は接続の側（ollama.py）で毎回行う．コマンド行では組み立てる前に
endpoint.require で確かめ，はっきりした理由で止める．
"""

from __future__ import annotations

from ..config import Settings
from .base import AdapterError, ChatAdapter, ChatResult, EmbedAdapter
from .offline import HashEmbed, ScriptedChat
from .ollama import OllamaChat, OllamaEmbed

__all__ = [
    "AdapterError",
    "ChatAdapter",
    "ChatResult",
    "EmbedAdapter",
    "HashEmbed",
    "OllamaChat",
    "OllamaEmbed",
    "ScriptedChat",
    "build_chat",
    "build_embed",
]


def build_chat(settings: Settings) -> ChatAdapter:
    if settings.provider == "ollama":
        return OllamaChat(
            base_url=settings.base_url,
            model=settings.chat_model,
            num_ctx=settings.num_ctx,
            num_predict=settings.num_predict,
            temperature=settings.temperature,
            seed=settings.seed,
            timeout=settings.request_timeout,
            allowed=settings.llm_allowed,
        )
    raise AdapterError(f"未知の接続先: {settings.provider}")


def build_embed(settings: Settings) -> EmbedAdapter:
    if settings.embed_provider == "hash":
        return HashEmbed()
    if settings.embed_provider == "ollama":
        return OllamaEmbed(
            base_url=settings.embed_base_url,
            model=settings.embed_model,
            timeout=settings.request_timeout,
            allowed=settings.llm_allowed,
        )
    raise AdapterError(f"未知の埋め込みの接続先: {settings.embed_provider}")
