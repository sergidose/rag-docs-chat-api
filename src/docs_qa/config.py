"""Settings, all from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .answer import LanguageModel, Writer


@dataclass(frozen=True)
class Settings:
    docs_dir: Path
    min_score: float
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str = "not-needed"

    @classmethod
    def from_env(cls) -> Settings:
        # `or` and not a default value: Compose and Kubernetes often pass empty strings.
        env = os.environ
        return cls(
            docs_dir=Path(env.get("DOCS_DIR") or "examples/fastapi-docs"),
            min_score=float(env.get("MIN_SCORE") or 0.4),
            llm_model=env.get("LLM_MODEL") or None,
            llm_base_url=env.get("LLM_BASE_URL") or None,
            llm_api_key=env.get("LLM_API_KEY") or "not-needed",
        )

    def writer(self) -> Writer | None:
        if self.llm_model is None:
            return None
        return LanguageModel(self.llm_model, self.llm_base_url, self.llm_api_key)
