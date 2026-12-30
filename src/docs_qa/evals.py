"""Measures search and "I do not know" on labelled questions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .search import Index, Mode

MODES: tuple[Mode, ...] = ("words", "pieces", "both")
NAMES = {"words": "Exact words (BM25)", "pieces": "Pieces of words (TF-IDF)", "both": "Both"}


@dataclass(frozen=True)
class Case:
    question: str
    sources: frozenset[str]  # files that answer it; empty if the documentation does not


@dataclass(frozen=True)
class Result:
    first: dict[Mode, float]
    top5: dict[Mode, float]
    answered: float  # answerable questions that get a reply
    refused: float  # unanswerable questions that get "unknown"
    missed: list[str]
    invented: list[str]


def load(path: Path) -> list[Case]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [Case(r["question"], frozenset(r["sources"])) for r in rows]


def run(index: Index, cases: list[Case], min_score: float) -> Result:
    good = [c for c in cases if c.sources]
    bad = [c for c in cases if not c.sources]
    if not good or not bad:
        raise ValueError("the file needs questions with sources and questions without them")
    first, top5 = {}, {}
    for mode in MODES:
        found = [[h.passage.source for h in index.search(c.question, 5, mode)] for c in good]
        pairs = list(zip(found, good, strict=True))
        first[mode] = sum(bool(set(f[:1]) & c.sources) for f, c in pairs) / len(good)
        top5[mode] = sum(bool(set(f) & c.sources) for f, c in pairs) / len(good)

    def replies(case: Case) -> bool:
        return max((h.score for h in index.search(case.question)), default=0) >= min_score

    missed = [c.question for c in good if not replies(c)]
    invented = [c.question for c in bad if replies(c)]
    return Result(
        first, top5, 1 - len(missed) / len(good), 1 - len(invented) / len(bad), missed, invented
    )


def report(result: Result, cases: list[Case], min_score: float) -> str:
    good = sum(bool(c.sources) for c in cases)
    lines = [
        f"{good} questions that the documentation answers, {len(cases) - good} that it does not.",
        "",
        "| Search | Right page first | Right page in the first 5 |",
        "|---|---|---|",
        *(f"| {NAMES[m]} | {result.first[m]:.1%} | {result.top5[m]:.1%} |" for m in MODES),
        "",
        f"| With minimum score {min_score} | |",
        "|---|---|",
        f"| Answerable questions that get a reply | {result.answered:.1%} |",
        f'| Unanswerable questions that get "unknown" | {result.refused:.1%} |',
        "",
        "Answerable, but refused:",
        "",
        *([f"- {q}" for q in result.missed] or ["- none"]),
        "",
        "Unanswerable, but replied:",
        "",
        *([f"- {q}" for q in result.invented] or ["- none"]),
    ]
    return "\n".join(lines) + "\n"
