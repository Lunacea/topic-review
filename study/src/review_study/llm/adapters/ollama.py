"""Ollama互換のサーバへの接続.

生成では構造化出力（JSON Schema）を指定する．ただしスキーマを渡しても
出力が妥当であるとは限らないため，受け取った側で必ず検証する．

送る前に，接続先が許可した先か（endpoint.py）を毎回確かめ，許可していない先には何も送らない．
allowed を省くと既定の範囲（同じ計算機と研究室の中のアドレス）だけを許可する．
"""

from __future__ import annotations

import time
from typing import Any

import httpx
import numpy as np

from review_study.llm.adapters.base import AdapterError, ChatResult
from review_study.llm.endpoint import host_of, require, sanitize


def _endpoint_url(base_url: str, path: str) -> str:
    # OpenAI互換のパスを設定された場合も，Ollama標準のパスへ寄せる．
    base = base_url
    for suffix in ("/v1", "/api"):
        base = base.removesuffix(suffix)
    return f"{base}{path}"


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
        allowed: tuple[str, ...] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.allowed = tuple(allowed or ())
        self.endpoint = host_of(self.base_url)
        self.model = model
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.temperature = temperature
        self.seed = seed
        self.timeout = timeout
        self._digest: str | None = None

    def check_endpoint(self) -> None:
        """接続先が許可した先でなければ EndpointNotAllowed を出す（何も送らない）."""
        require(self.base_url, self.allowed, what="生成")

    def _endpoint(self, path: str) -> str:
        self.check_endpoint()
        return _endpoint_url(self.base_url, path)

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
        url = self._endpoint("/api/chat")
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                res = client.post(url, json=payload)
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
        url = self._endpoint("/api/show")
        try:
            with httpx.Client(timeout=30.0, trust_env=False) as client:
                res = client.post(url, json={"model": self.model})
                res.raise_for_status()
                body = res.json()
            self._digest = str(
                body.get("digest") or (body.get("details") or {}).get("digest") or ""
            )
            if not self._digest:
                # /api/show は版によってダイジェストを返さない．一覧（/api/tags）の値で補う．
                with httpx.Client(timeout=30.0, trust_env=False) as client:
                    res = client.get(self._endpoint("/api/tags"))
                    res.raise_for_status()
                    tags = res.json().get("models") or []
                self._digest = next(
                    (
                        str(m.get("digest") or "")
                        for m in tags
                        if self.model in (m.get("name"), m.get("model"))
                    ),
                    "",
                )
        except (httpx.HTTPError, ValueError):
            self._digest = ""
        return self._digest

    def describe(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": sanitize(self.base_url),
            "model": self.model,
            "digest": self.digest(),
            "options": self.options(),
        }


class OllamaEmbed:
    provider = "ollama"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout: float = 300.0,
        allowed: tuple[str, ...] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.allowed = tuple(allowed or ())
        self.endpoint = host_of(self.base_url)
        self.model = model
        self.timeout = timeout

    def check_endpoint(self) -> None:
        """接続先が許可した先でなければ EndpointNotAllowed を出す（何も送らない）."""
        require(self.base_url, self.allowed, what="埋め込み")

    def _endpoint(self, path: str) -> str:
        self.check_endpoint()
        return _endpoint_url(self.base_url, path)

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        url = self._endpoint("/api/embed")
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                res = client.post(
                    url,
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
        return {
            "provider": self.provider,
            "base_url": sanitize(self.base_url),
            "model": self.model,
        }
