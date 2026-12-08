"""Keyword tokenization and Okapi BM25 scoring.

On Postgres, full-text search runs in the database (tsvector + ts_rank_cd). BM25 here is the
portable fallback used on SQLite (tests) and the basis of the deterministic fake reranker.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

_WORD = re.compile(r"\w+")

# A tiny English stop-word list: enough to keep "the"/"is" from dominating keyword overlap.
STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    }
)


def tokenize(text: str) -> list[str]:
    """Lower-cased word tokens without stop words. Only [A-Za-z0-9_] and letters survive, so
    the tokens are also safe to join into a Postgres tsquery."""
    return [t for t in _WORD.findall(text.lower()) if t not in STOP_WORDS]


def bm25_scores(
    query: Sequence[str], documents: Sequence[Sequence[str]], *, k1: float = 1.5, b: float = 0.75
) -> list[float]:
    """BM25 score of every tokenized document for the tokenized query (OR semantics).

    idf rewards rare terms; k1 saturates repeated terms; b normalizes by document length.
    """
    n = len(documents)
    if n == 0:
        return []
    avg_len = sum(len(d) for d in documents) / n or 1.0
    doc_freq = Counter(term for doc in documents for term in set(doc))
    counts = [Counter(doc) for doc in documents]
    scores: list[float] = []
    for doc, tf in zip(documents, counts, strict=True):
        score = 0.0
        for term in set(query):
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            idf = math.log(1 + (n - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
            score += idf * freq * (k1 + 1) / (freq + k1 * (1 - b + b * len(doc) / avg_len))
        scores.append(score)
    return scores
