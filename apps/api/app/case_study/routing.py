"""Calibrates the RAG router's threshold (T26) on held-out questions.

The router compares the cosine similarity between a question and its closest knowledge-base chunk
with a threshold. Similarities depend on the embedding model, so the threshold is measured, not
guessed: embed held-out questions known to be in or out of the knowledge base (never the
evaluation cases), then pick the cut that separates the two groups best.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from sqlalchemy.ext.asyncio import AsyncSession

from app.case_study.data import PROMPTS, ROUTER_CALIBRATION_GENERAL, ROUTER_CALIBRATION_KB
from app.models import RagCollection
from app.providers.base import Provider
from app.rag.store import check_embedder, embed_texts, top_similarity
from app.services.prompts import render


@dataclass(frozen=True)
class RouteScores:
    kb: list[float]
    general: list[float]

    @property
    def threshold(self) -> float:
        return suggest_threshold(self.kb, self.general)

    @property
    def accuracy(self) -> float:
        """Share of the calibration questions the suggested threshold routes correctly."""
        return route_accuracy(self.kb, self.general, self.threshold)


def route_accuracy(kb: Sequence[float], general: Sequence[float], threshold: float) -> float:
    correct = sum(s >= threshold for s in kb) + sum(s < threshold for s in general)
    return correct / (len(kb) + len(general))


def suggest_threshold(kb: Sequence[float], general: Sequence[float]) -> float:
    """The cut with the best routing accuracy, KB questions at or above it.

    When the groups separate, that is the midpoint of the gap (the widest margin on both sides).
    Otherwise every midpoint between neighbouring scores is a candidate; the first best one wins.
    """
    if not kb or not general:
        raise ValueError("need scores for both knowledge-base and general questions")
    if min(kb) > max(general):
        return (min(kb) + max(general)) / 2
    scores = sorted({*kb, *general})
    candidates = [(low + high) / 2 for low, high in pairwise(scores)]
    # max() keeps the first of equal keys, so ties go to the lowest threshold.
    return max(candidates or scores, key=lambda t: route_accuracy(kb, general, t))


async def score_questions(
    session: AsyncSession,
    collection: RagCollection,
    embedder: Provider,
    questions: Sequence[str],
) -> list[float]:
    """Top similarity of each question, rendered with the baseline prompt as RAG runs send it."""
    check_embedder(collection, embedder)
    texts = [render(PROMPTS["baseline"], {"question": q}) for q in questions]
    scores: list[float] = []
    for vector in await embed_texts(embedder, texts):
        similarity = await top_similarity(session, collection.id, vector)
        scores.append(-1.0 if similarity is None else similarity)
    return scores


async def calibrate(
    session: AsyncSession, collection: RagCollection, embedder: Provider
) -> RouteScores:
    return RouteScores(
        kb=await score_questions(session, collection, embedder, ROUTER_CALIBRATION_KB),
        general=await score_questions(session, collection, embedder, ROUTER_CALIBRATION_GENERAL),
    )
