"""OpenAI互換の接続（研究室のvLLM）．APIキーを送るのは許可した先だけで，記録や表示には残さないこと.

試験はどれもネットワークに接続しない（httpx の接続を差し替える）．
"""

from __future__ import annotations

import json

import pytest

from review_study.core.config import Settings
from review_study.llm.adapters import openai_compat
from review_study.llm.adapters.base import AdapterError
from review_study.llm.adapters.openai_compat import OpenAICompatChat
from review_study.llm.client import StructuredCaller
from review_study.llm.endpoint import EndpointNotAllowed
from review_study.llm.factory import build_chat
from review_study.llm.requests import RequestCandidates

KEY = "sk-test-0123456789abcdef"
LAB = "https://gpu.lab.example.ac.jp/qwen/v1"
ALLOWED = ("gpu.lab.example.ac.jp",)


class _Res:
    def __init__(self, body: dict, status: int = 200) -> None:
        self._body = body
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import httpx

            req = httpx.Request("POST", "https://x")
            raise httpx.HTTPStatusError(
                "bad",
                request=req,
                response=httpx.Response(self.status_code, request=req),
            )

    def json(self) -> dict:
        return self._body


class _Client:
    sent: list[tuple[str, str, dict, dict]] = []
    status = 200

    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def post(self, url, json=None, headers=None):
        _Client.sent.append(("POST", url, json or {}, headers or {}))
        if _Client.status != 200:
            return _Res({}, _Client.status)
        return _Res(
            {
                "model": "qwen3.8-custom:latest",
                "choices": [
                    {
                        "message": {
                            "content": '{"candidates": [{"text": "寝室での音は気になりますか", "options": []}]}'
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                "system_fingerprint": "vllm-test",
            }
        )

    def get(self, url, headers=None):
        _Client.sent.append(("GET", url, {}, headers or {}))
        return _Res(
            {
                "data": [
                    {
                        "id": "qwen3.8-custom:latest",
                        "root": "/models/Qwen-test",
                        "max_model_len": 32768,
                    }
                ]
            }
        )


@pytest.fixture
def fake(monkeypatch):
    _Client.sent = []
    _Client.status = 200
    monkeypatch.setattr(openai_compat.httpx, "Client", _Client)
    return _Client


def _chat(**kw) -> OpenAICompatChat:
    return OpenAICompatChat(
        base_url=LAB,
        model="qwen3.8-custom:latest",
        api_key=KEY,
        allowed=ALLOWED,
        **kw,
    )


def test_sends_the_key_and_a_json_schema_to_the_v1_path(fake):
    res = _chat().chat(system="s", user="u", json_schema={"type": "object"})
    method, url, payload, headers = fake.sent[0]
    assert (method, url) == (
        "POST",
        "https://gpu.lab.example.ac.jp/qwen/v1/chat/completions",
    )
    assert headers == {"Authorization": f"Bearer {KEY}"}
    assert payload["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert (payload["temperature"], payload["seed"], payload["max_tokens"]) == (
        0.0,
        7,
        1600,
    )
    assert res.text.startswith('{"candidates"')
    assert (res.prompt_tokens, res.completion_tokens) == (10, 5)
    assert res.model_digest == "/models/Qwen-test"


def test_refuses_a_non_allowed_endpoint_without_sending_the_key(fake):
    chat = OpenAICompatChat(
        base_url="https://api.example.com/v1", model="m", api_key=KEY
    )
    with pytest.raises(EndpointNotAllowed):
        chat.chat(system="s", user="u", json_schema={})
    assert fake.sent == []


def test_the_key_is_not_shown_in_describe_repr_errors_or_settings(fake, monkeypatch):
    chat = _chat()
    shown = json.dumps(chat.describe(), ensure_ascii=False) + repr(chat)
    assert KEY not in shown and "設定あり" in shown
    fake.status = 401
    with pytest.raises(AdapterError) as exc:
        chat.chat(system="s", user="u", json_schema={})
    assert KEY not in str(exc.value) and "401" in str(exc.value)
    monkeypatch.setenv("STUDY_API_KEY", KEY)
    assert KEY not in repr(Settings())


def test_factory_builds_the_openai_adapter_from_the_environment(monkeypatch):
    monkeypatch.setenv("STUDY_PROVIDER", "openai")
    monkeypatch.setenv("STUDY_BASE_URL", LAB)
    monkeypatch.setenv("STUDY_API_KEY", KEY)
    chat = build_chat(Settings())
    assert isinstance(chat, OpenAICompatChat) and chat.provider == "openai"


def test_llm_run_does_not_record_the_key(conn, settings, fake):
    caller = StructuredCaller(conn, settings, _chat())
    _value, run_id, _cached = caller.call(
        kind="request_candidates",
        prompt_version="v",
        schema_version="1",
        model_cls=RequestCandidates,
        system="s",
        user="u",
    )
    row = conn.execute("SELECT * FROM llm_run WHERE id = ?", (run_id,)).fetchone()
    assert row["valid"] == 1 and row["endpoint"] == "https://gpu.lab.example.ac.jp"
    assert all(KEY not in str(v) for v in dict(row).values())
