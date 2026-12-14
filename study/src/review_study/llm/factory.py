"""モデル接続の組み立て.

組み立てるだけで，接続先の許可は確かめない（参加者の画面では，許可していない接続先への生成は失敗として
記録し，操作は止めない）．送る前の確認は接続の側（ollama.py）で毎回行う．コマンド行では組み立てる前に
endpoint.require で確かめ，はっきりした理由で止める．
"""

from __future__ import annotations

from review_study.core.config import Settings
from review_study.llm.adapters.base import (
    AdapterError,
    ChatAdapter,
    EmbedAdapter,
)
from review_study.llm.adapters.offline import HashEmbed
from review_study.llm.adapters.ollama import OllamaChat, OllamaEmbed
from review_study.llm.adapters.openai_compat import OpenAICompatChat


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
    if settings.provider == "openai":
        return OpenAICompatChat(
            base_url=settings.base_url,
            model=settings.chat_model,
            api_key=settings.api_key,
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
