"""参加者の次の画面とリダイレクト．"""

from __future__ import annotations

import sqlite3
from urllib.parse import quote, urlencode

from fastapi.responses import RedirectResponse

from review_study.studies.study1 import service as owner
from review_study.studies.study2 import answers as answer


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def safe_next(target: str) -> str:
    return (
        target
        if target.startswith("/") and not target.startswith("//")
        else "/research"
    )


def back(
    url: str, *, error: str = "", done: str = "", anchor: str = ""
) -> RedirectResponse:
    query = urlencode({k: v for k, v in (("error", error), ("done", done)) if v})
    return redirect(
        url + (f"?{query}" if query else "") + (f"#{anchor}" if anchor else "")
    )


def fail(url: str, exc: Exception, anchor: str = "") -> RedirectResponse:
    return redirect(f"{url}?error={quote(str(exc))}" + (f"#{anchor}" if anchor else ""))


ANSWER_URLS = {
    "conditions": "/a/conditions",
    "task": "/a/task",
    "finish": "/a/task",
    "done": "/a/done",
}


def answer_goto(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
    return redirect(ANSWER_URLS[answer.answer_step(c, session_id)])


OWNER_URLS = {
    "conditions": "/o/conditions",
    "task": "/o/task",
    "reflection": "/o/reflection",
    "done": "/o/done",
}


def owner_goto(c: sqlite3.Connection, session_id: str) -> RedirectResponse:
    return redirect(OWNER_URLS[owner.owner_step(c, session_id)])


JUDGE_URLS = {"intro": "/j/intro", "task": "/j/task", "done": "/j/done"}
