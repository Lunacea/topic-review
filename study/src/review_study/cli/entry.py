"""CLIの設定とエラーの扱い．"""

from __future__ import annotations

import sys

from review_study.cli.common import connection_scope
from review_study.cli.parser import build_parser
from review_study.core import db
from review_study.core import errors as core_errors
from review_study.core.config import load_settings
from review_study.llm.adapters.base import AdapterError


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()
    if args.db:
        settings = settings.with_db(args.db)
    try:
        with connection_scope():
            return int(args.func(args, settings) or 0)
    except (core_errors.TrialError, db.SchemaMismatch, ValueError, AdapterError) as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 2
