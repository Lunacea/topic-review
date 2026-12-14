"""exports のルート．"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response

from review_study.core import errors as core_errors
from review_study.studies.study2 import analysis as study2
from review_study.studies.study2 import answers as answer
from review_study.studies.study2 import regeneration, scoring
from review_study.web.context import WebContext
from review_study.web.research_support import csv_response


def register(app: FastAPI, ctx: WebContext) -> None:
    conn = ctx.connection
    guard = ctx.guard

    @app.get("/research/experiments/{experiment_id}/requests.csv")
    def research_requests_csv(request: Request, experiment_id: str):
        guard(request)
        rows = answer.request_rows(conn(), experiment_id)
        columns = [
            "request_id",
            "session_id",
            "method",
            "slot_ord",
            "record_kind",
            "reaction",
            "target",
            "lack_types",
            "cases",
            "forms",
            "origin",
            "inference",
            "candidates",
            "chosen",
            "text",
            "options",
        ]
        return csv_response(columns, rows, "requests.csv")

    def within_csv(request: Request, experiment_id: str, name: str) -> Response:
        guard(request)
        try:
            columns, rows = scoring.table(conn(), experiment_id, name)
        except core_errors.TrialError as exc:
            raise HTTPException(404, str(exc)) from exc
        return csv_response(columns, rows, f"{name}.csv")

    @app.get("/research/experiments/{experiment_id}/question-sheet.csv")
    def research_question_sheet(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "question-sheet")

    @app.get("/research/experiments/{experiment_id}/answer-sheet.csv")
    def research_answer_sheet(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "answer-sheet")

    @app.get("/research/experiments/{experiment_id}/mapping-sheet-1.csv")
    def research_mapping_sheet_1(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-sheet-1")

    @app.get("/research/experiments/{experiment_id}/mapping-sheet-2.csv")
    def research_mapping_sheet_2(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-sheet-2")

    @app.get("/research/experiments/{experiment_id}/mapping-final.csv")
    def research_mapping_final(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping-final")

    @app.get("/research/experiments/{experiment_id}/mapping.csv")
    def research_mapping_table(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "mapping")

    def within_csv_route(name: str):
        def route(request: Request, experiment_id: str) -> Response:
            return within_csv(request, experiment_id, name)

        return route

    for _name in (
        "rubric",
        "answer-sheet-1",
        "answer-sheet-2",
        "answer-final",
        "answer-scores",
        "adequacy-sheet",
        "adequacy",
        "feedback",
        *study2.TABLES,
        *regeneration.TABLES,
    ):
        app.get(f"/research/experiments/{{experiment_id}}/{_name}.csv")(
            within_csv_route(_name)
        )

    @app.get("/research/experiments/{experiment_id}/frames.csv")
    def research_frames(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "frames")

    @app.get("/research/experiments/{experiment_id}/phases.csv")
    def research_phases(request: Request, experiment_id: str):
        return within_csv(request, experiment_id, "phases")

    @app.get("/research/experiments/{experiment_id}/answers.csv")
    def research_answers_csv(request: Request, experiment_id: str):
        guard(request)
        return csv_response(
            answer.ANSWER_COLUMNS,
            answer.answer_rows(conn(), experiment_id),
            "answers.csv",
        )
