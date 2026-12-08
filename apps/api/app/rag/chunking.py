"""Chunking strategies: split a document into passages small enough to embed and retrieve.

Every chunk keeps its character offsets in the source document, so citations can point back to
the exact text later (T19).
"""

import enum
from dataclasses import dataclass


class ChunkingStrategy(enum.StrEnum):
    # Sliding window of `chunk_size` characters, consecutive windows sharing `chunk_overlap`.
    FIXED = "fixed"
    # Split on paragraphs, then lines, then sentences, then words, and pack the pieces back
    # together up to `chunk_size`: chunks follow the text's own structure.
    RECURSIVE = "recursive"


@dataclass(frozen=True, slots=True)
class Chunk:
    text: str
    start: int  # offset of the first character in the document
    end: int  # offset just past the last character (document[start:end] == text)


# Coarse to fine: a piece is only split on a finer separator if it is still too long.
SEPARATORS = ("\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ")


def _strip(document: str, start: int, end: int) -> Chunk | None:
    """Trim surrounding whitespace, moving the offsets with it. None if nothing is left."""
    while start < end and document[start].isspace():
        start += 1
    while end > start and document[end - 1].isspace():
        end -= 1
    return Chunk(document[start:end], start, end) if start < end else None


def fixed_chunks(document: str, chunk_size: int, chunk_overlap: int = 0) -> list[Chunk]:
    if chunk_size <= 0 or not 0 <= chunk_overlap < chunk_size:
        raise ValueError("need chunk_size > 0 and 0 <= chunk_overlap < chunk_size")
    chunks: list[Chunk] = []
    step = chunk_size - chunk_overlap
    for start in range(0, len(document), step):
        end = min(start + chunk_size, len(document))
        chunk = _strip(document, start, end)
        if chunk is not None:
            chunks.append(chunk)
        if end == len(document):
            break
    return chunks


def _split(document: str, start: int, end: int, size: int, seps: tuple[str, ...]) -> list[int]:
    """Cut points (exclusive ends) splitting document[start:end] into pieces of <= size chars."""
    if end - start <= size:
        return [end]
    for index, sep in enumerate(seps):
        cuts: list[int] = []
        position = start
        while (found := document.find(sep, position, end)) != -1:
            cut = found + len(sep)  # the separator stays with the piece before it
            if cut < end:
                cuts.append(cut)
            position = cut
        if not cuts:
            continue
        cuts.append(end)
        # Pieces still too long are split again with the finer separators only.
        result: list[int] = []
        piece_start = start
        for cut in cuts:
            result.extend(_split(document, piece_start, cut, size, seps[index + 1 :]))
            piece_start = cut
        return result
    # No separator left (e.g. one huge token): hard cut.
    return [min(cut, end) for cut in range(start + size, end + size, size)]


def recursive_chunks(document: str, chunk_size: int) -> list[Chunk]:
    if chunk_size <= 0:
        raise ValueError("need chunk_size > 0")
    cuts = _split(document, 0, len(document), chunk_size, SEPARATORS)
    # Greedily merge consecutive pieces while the merged span still fits.
    chunks: list[Chunk] = []
    span_start = previous = 0
    for cut in cuts:
        if cut - span_start > chunk_size and previous > span_start:
            if (chunk := _strip(document, span_start, previous)) is not None:
                chunks.append(chunk)
            span_start = previous
        previous = cut
    if (chunk := _strip(document, span_start, previous)) is not None:
        chunks.append(chunk)
    return chunks


def chunk_document(
    document: str, strategy: ChunkingStrategy, chunk_size: int, chunk_overlap: int = 0
) -> list[Chunk]:
    if strategy is ChunkingStrategy.FIXED:
        return fixed_chunks(document, chunk_size, chunk_overlap)
    return recursive_chunks(document, chunk_size)
