"""モデル接続の組み立て."""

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
        )
    raise AdapterError(f"未知の埋め込みの接続先: {settings.embed_provider}")
