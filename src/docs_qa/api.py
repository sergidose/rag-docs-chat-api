"""HTTP API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from prometheus_client import Counter
from pydantic import BaseModel, Field, StringConstraints

from . import ops
from .answer import answer
from .config import Settings
from .passages import read_folder
from .search import Index

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]


class Question(BaseModel):
    question: Text
    passages: int = Field(default=5, ge=1, le=20, description="How many passages to use")


class Citation(BaseModel):
    number: int = Field(description="The [n] used in the answer")
    source: str
    title: str
    text: str
    score: float = Field(description="Share of the question that the passage covers, 0 to 1")


class Reply(BaseModel):
    outcome: Literal["answered", "passages", "unknown"] = Field(
        description="answered: written by the model, with valid citations. passages: the best "
        "passages, without a written answer. unknown: the documentation does not cover it"
    )
    answer: str
    citations: list[Citation]


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if config.llm_model and not app.state.api_keys:
            raise RuntimeError("set API_KEYS: without it, anyone could spend your LLM budget")
        app.state.index = Index(read_folder(config.docs_dir))
        app.state.writer = config.writer()
        yield

    app = FastAPI(title="Docs QA", version="2.0.0", lifespan=lifespan)
    registry = ops.install(app)
    # Many "unknown" replies show what is missing in the documentation.
    replies = Counter("replies_total", "Replies by outcome", ["outcome"], registry=registry)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/ask", dependencies=[Depends(ops.require_api_key)])
    def ask(body: Question) -> Reply:
        result = answer(
            app.state.index, app.state.writer, body.question, body.passages, config.min_score
        )
        replies.labels(result.outcome).inc()
        return Reply(
            outcome=result.outcome,
            answer=result.text,
            citations=[
                Citation(
                    number=n,
                    source=h.passage.source,
                    title=h.passage.title,
                    text=h.passage.text,
                    score=round(h.score, 3),
                )
                for n, h in enumerate(result.hits, start=1)
            ],
        )

    return app
