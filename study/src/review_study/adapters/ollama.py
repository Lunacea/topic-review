"""Ollama互換のサーバへの接続.

生成では構造化出力（JSON Schema）を指定する．ただしスキーマを渡しても
出力が妥当であるとは限らないため，受け取った側で必ず検証する．
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import numpy as np

from .base import AdapterError, ChatResult


class OllamaChat:
    provider = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        num_ctx: int = 8192,
        num_predict: int = 1600,
        temperature: float = 0.0,
        seed: int = 7,
        timeout: float = 300.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.temperature = temperature
        self.seed = seed
        self.timeout = timeout
        self._digest: str | None = None

    def _endpoint(self, path: str) -> str:
        # OpenAI互換のパスを設定された場合も，Ollama標準のパスへ寄せる．
        base = self.base_url
        for suffix in ("/v1", "/api"):
            base = base.removesuffix(suffix)
        return f"{base}{path}"

    def options(self) -> dict[str, Any]:
        return {
            "num_ctx": self.num_ctx,
            "num_predict": self.num_predict,
            "temperature": self.temperature,
            "seed": self.seed,
        }

    def chat(
        self,
        *,
        system: str,
        user: str,
        json_schema: dict[str, Any],
        options: dict[str, Any] | None = None,
    ) -> ChatResult:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": json_schema,
            "stream": False,
            "think": False,
            "options": {**self.options(), **(options or {})},
        }
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(self._endpoint("/api/chat"), json=payload)
                res.raise_for_status()
                body = res.json()
        except httpx.HTTPError as exc:
            raise AdapterError(f"生成の呼び出しに失敗した: {exc}") from exc
        elapsed = int((time.perf_counter() - started) * 1000)
        content = (body.get("message") or {}).get("content", "")
        if not content:
            raise AdapterError("生成の応答が空だった")
        return ChatResult(
            text=content,
            model=body.get("model", self.model),
            model_digest=self.digest(),
            prompt_tokens=body.get("prompt_eval_count"),
            completion_tokens=body.get("eval_count"),
            duration_ms=elapsed,
            raw={k: v for k, v in body.items() if k != "message"},
        )

    def digest(self) -> str:
        if self._digest is not None:
            return self._digest
        try:
            with httpx.Client(timeout=30.0) as client:
                res = client.post(self._endpoint("/api/show"), json={"model": self.model})
                res.raise_for_status()
                body = res.json()
            self._digest = str(
                body.get("digest") or (body.get("details") or {}).get("digest") or ""
            )
        except httpx.HTTPError:
            self._digest = ""
        return self._digest

    def describe(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "digest": self.digest(),
            "options": self.options(),
        }


class OllamaEmbed:
    provider = "ollama"

    def __init__(self, *, base_url: str, model: str, timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _endpoint(self, path: str) -> str:
        base = self.base_url
        for suffix in ("/v1", "/api"):
            base = base.removesuffix(suffix)
        return f"{base}{path}"

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    self._endpoint("/api/embed"),
                    json={"model": self.model, "input": texts},
                )
                res.raise_for_status()
                body = res.json()
        except httpx.HTTPError as exc:
            raise AdapterError(f"埋め込みの呼び出しに失敗した: {exc}") from exc
        vectors = body.get("embeddings")
        if not vectors or len(vectors) != len(texts):
            raise AdapterError("埋め込みの件数が入力と一致しない")
        return np.asarray(vectors, dtype=np.float32)

    def describe(self) -> dict[str, Any]:
        return {"provider": self.provider, "base_url": self.base_url, "model": self.model}
