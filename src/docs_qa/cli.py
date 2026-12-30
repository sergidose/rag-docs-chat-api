"""Command line: ask, evaluate, or serve the API."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

from . import evals
from .answer import answer
from .config import Settings
from .passages import read_folder
from .search import Index


def main() -> int:
    parser = argparse.ArgumentParser(prog="docs-qa")
    sub = parser.add_subparsers(dest="command", required=True)
    ask = sub.add_parser("ask", help="answer one question")
    ask.add_argument("question")
    check = sub.add_parser("eval", help="measure quality on labelled questions")
    check.add_argument("questions", type=Path)
    check.add_argument("--report", type=Path, help="write the result here, in Markdown")
    check.add_argument("--min-top5", type=float, default=0.0)
    check.add_argument("--min-refused", type=float, default=0.0)
    serve = sub.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "serve":
        uvicorn.run(
            "docs_qa.api:create_app", factory=True, host=args.host, port=args.port, access_log=False
        )
        return 0

    settings = Settings.from_env()
    try:
        index = Index(read_folder(settings.docs_dir))
        if args.command == "ask":
            result = answer(index, settings.writer(), args.question, 5, settings.min_score)
            print(result.text)
            for number, hit in enumerate(result.hits, start=1):
                print(f"[{number}] {hit.passage.source}: {hit.passage.title}")
            return 0
        cases = evals.load(args.questions)
        measured = evals.run(index, cases, settings.min_score)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    text = evals.report(measured, cases, settings.min_score)
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if measured.top5["both"] < args.min_top5 or measured.refused < args.min_refused:
        print("GATE FAILED: quality is below the limits", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
