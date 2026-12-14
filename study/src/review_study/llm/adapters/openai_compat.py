"""OpenAI互換のサーバ（vLLMなど）への接続.

研究室のサーバは2026-12にOllamaからvLLMへ替わり，`/v1/chat/completions` をAPIキー付きで呼ぶ形になった．
生成では構造化出力（JSON Schema）を指定するが，受け取った側で必ず検証する．

送る前に，接続先が許可した先か（endpoint.py）を毎回確かめ，許可していない先には何も送らない．
APIキーは環境変数（STUDY_API_KEY）からだけ受け取り，記録（describe，llm_run）には残さない．
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from review_study.llm.adapters.base import AdapterError, ChatResult
from review_study.llm.endpoint import host_of, require, sanitize


def _v1_url(base_url: str, path: str) -> str:
    base = base_url.rstrip("/")
    for suffix in ("/api", "/v1"):
        base = base.removesuffix(suffix)
    return f"{base}/v1{path}"


class OpenAICompatChat:
    provider = "openai"

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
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
        self._api_key = api_key
        self.num_predict = num_predict
        self.temperature = temperature
        self.seed = seed
        self.timeout = timeout
        self._info: dict[str, Any] | None = None

    def __repr__(self) -> str:  # APIキーを表示しない
        return f"OpenAICompatChat(base_url={sanitize(self.base_url)!r}, model={self.model!r})"

    def check_endpoint(self) -> None:
        """接続先が許可した先でなければ EndpointNotAllowed を出す（何も送らない）."""
        require(self.base_url, self.allowed, what="生成")

    def _url(self, path: str) -> str:
        self.check_endpoint()
        return _v1_url(self.base_url, path)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def options(self) -> dict[str, Any]:
        return {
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
        opts = {**self.options(), **(options or {})}
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": json_schema},
            },
            "max_tokens": opts["num_predict"],
            "temperature": opts["temperature"],
            "seed": opts["seed"],
            "stream": False,
            # Qwen3系の思考を切る（Ollamaの think: false に当たる）．
            "chat_template_kwargs": {"enable_thinking": False},
        }
        url = self._url("/chat/completions")
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                res = client.post(url, json=payload, headers=self._headers())
                res.raise_for_status()
                body = res.json()
        except httpx.HTTPStatusError as exc:
            # 応答の本文やヘッダは載せない（キーが入るおそれを避ける）．
            raise AdapterError(
                f"生成の呼び出しに失敗した: HTTP {exc.response.status_code}"
            ) from None
        except httpx.HTTPError as exc:
            raise AdapterError(
                f"生成の呼び出しに失敗した: {type(exc).__name__}"
            ) from None
        elapsed = int((time.perf_counter() - started) * 1000)
        choices = body.get("choices") or []
        message = (choices[0].get("message") if choices else None) or {}
        content = message.get("content") or ""
        if not content:
            raise AdapterError("生成の応答が空だった")
        usage = body.get("usage") or {}
        return ChatResult(
            text=content,
            model=body.get("model", self.model),
            model_digest=self.digest(),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            duration_ms=elapsed,
            raw={
                "finish_reason": choices[0].get("finish_reason") if choices else None,
                "system_fingerprint": body.get("system_fingerprint"),
                "usage": usage,
            },
        )

    def info(self) -> dict[str, Any]:
        """モデル一覧（/v1/models）のうち設定したモデルの項目．重みの場所（root）と文脈長を含む."""
        if self._info is not None:
            return self._info
        try:
            with httpx.Client(timeout=30.0, trust_env=False) as client:
                res = client.get(self._url("/models"), headers=self._headers())
                res.raise_for_status()
                data = res.json().get("data") or []
        except (httpx.HTTPError, ValueError):
            data = []
        hit = next((m for m in data if m.get("id") == self.model), {})
        self._info = {
            "root": str(hit.get("root") or ""),
            "max_model_len": hit.get("max_model_len"),
        }
        return self._info

    def digest(self) -> str:
        """どの重みで生成したかの記録．vLLMはダイジェストを返さないので，重みの場所（root）で代える."""
        return self.info()["root"]

    def describe(self) -> dict[str, Any]:
        info = self.info()
        return {
            "provider": self.provider,
            "base_url": sanitize(self.base_url),
            "model": self.model,
            "digest": info["root"],
            "max_model_len": info["max_model_len"],
            "api_key": "設定あり" if self._api_key else "なし",
            "options": self.options(),
        }
