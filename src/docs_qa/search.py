"""Two searches, merged: exact words (BM25) and pieces of words (TF-IDF)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
from scipy.sparse import csc_matrix
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

from .passages import Passage

Mode = Literal["words", "pieces", "both"]
Floats = npt.NDArray[np.float64]
K1, B, RRF_K = 1.5, 0.75, 60


@dataclass(frozen=True)
class Hit:
    passage: Passage
    score: float  # how much of the question the passage covers, from 0 to 1


class Index:
    """Lives in memory. It takes about a second to build, so there is no file to keep in sync."""

    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        # Titles count twice: they say what a passage is about.
        texts = [f"{p.title}\n{p.title}\n{p.text}" for p in passages]
        self._counter = CountVectorizer(token_pattern=r"(?u)\b\w+\b")  # noqa: S106
        counts = self._counter.fit_transform(texts).astype(np.float64).tocsc()
        self._counts: csc_matrix = counts
        length = np.asarray(counts.sum(axis=1)).ravel()
        self._length = K1 * (1 - B + B * length / length.mean())
        documents = np.diff(counts.indptr)
        self._idf: Floats = np.log(1 + (len(texts) - documents + 0.5) / (documents + 0.5))
        self._pieces = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)
        self._piece_matrix = self._pieces.fit_transform(texts)

    def search(self, question: str, limit: int = 5, mode: Mode = "both") -> list[Hit]:
        rankings = []
        if mode in ("words", "both"):
            rankings.append(self._words_score(question))
        if mode in ("pieces", "both"):
            query = self._pieces.transform([question])
            rankings.append(np.asarray((self._piece_matrix @ query.T).todense()).ravel())
        merged = np.zeros(len(self.passages))
        for scores in rankings:
            order = np.argsort(-scores, kind="stable")[:100]
            order = order[scores[order] > 0]
            merged[order] += 1 / (RRF_K + 1 + np.arange(len(order)))
        best = np.argsort(-merged, kind="stable")[:limit]
        best = best[merged[best] > 0]
        covered = self._coverage(question, best)
        return [Hit(self.passages[i], float(c)) for i, c in zip(best, covered, strict=True)]

    def _words_score(self, question: str) -> Floats:
        total = np.zeros(len(self.passages))
        for term in set(self._counter.build_analyzer()(question)):
            column = self._counter.vocabulary_.get(term)
            if column is not None:
                part = self._counts[:, [column]].tocoo()
                saturated = part.data * (K1 + 1) / (part.data + self._length[part.row])
                total[part.row] += self._idf[column] * saturated
        return total

    def _coverage(self, question: str, rows: npt.NDArray[np.int64]) -> Floats:
        """Share of the question found in each passage. Rare words weigh more than common ones."""
        unseen = float(np.log(1 + (len(self.passages) + 0.5) / 0.5))
        found, total = np.zeros(len(rows)), 0.0
        for term in set(self._counter.build_analyzer()(question)):
            column = self._counter.vocabulary_.get(term)
            weight = unseen if column is None else float(self._idf[column])
            total += weight
            if column is not None:
                present = np.asarray(self._counts[rows][:, [column]].todense()).ravel() > 0
                found += weight * present
        return found / total if total else found
