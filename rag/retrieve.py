"""Retrieve chunks for one filing and item, then rank sentences inside them

The metadata filter runs before ranking. A query about Alphabet FY2025 Item 1A
never sees a Microsoft chunk. Sentences are slices of those chunks, so a
citation span is text the index actually stored.
"""

from __future__ import annotations

import re
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

ROOT_INDEX = Path(__file__).resolve().parents[1] / "data" / "index"
COLLECTION = "filings"
PARAGRAPH_SEP = "|"

_EMBED = DefaultEmbeddingFunction()
_COLLECTION = None


def collection():
    """Open the local filings collection, reusing it for the rest of the process"""
    global _COLLECTION
    if _COLLECTION is None:
        client = chromadb.PersistentClient(path=str(ROOT_INDEX))
        _COLLECTION = client.get_collection(COLLECTION, embedding_function=_EMBED)
    return _COLLECTION


def normalize(text: str):
    """Collapse whitespace the same way the citation check does"""
    return " ".join(text.split())


def sentences_of(text: str):
    """Split a chunk into sentences, keeping paragraph breaks from the chunker

    Item headings often have no period. Splitting on the chunk's paragraph gap
    first stops a heading from being glued to the sentence that follows it.
    """
    sentences = []
    for paragraph in re.split(r"\n\s*\n", text):
        parts = re.split(r"(?<=[.])\s+(?=[A-Z])", normalize(paragraph))
        for part in parts:
            part = part.strip(" •")
            # Headings have no final period. Cross-references point at another
            # section instead of stating the risk.
            if not part.endswith(".") or len(part.split()) < 8:
                continue
            if re.search(r"described elsewhere|refer to (?:Part|Item)", part, re.I):
                continue
            sentences.append(part)
    return sentences


def _row(chunk_id: str, document: str, meta: dict):
    """Build one chunk record from a Chroma row"""
    return {
        "chunk_id": chunk_id,
        "text": document,
        "ticker": meta["ticker"],
        "fiscal_year": int(meta["fiscal_year"]),
        "item": meta["item"],
        "page_start": int(meta["page_start"]),
        "page_end": int(meta["page_end"]),
        "paragraph_ids": meta["paragraph_ids"].split(PARAGRAPH_SEP),
        "accession": meta["accession"],
        "form": meta["form"],
    }


def all_chunks(ticker: str, fiscal_year: int, item: str):
    """Return every chunk in one ticker, year, and item"""
    where = {
        "$and": [
            {"ticker": ticker},
            {"fiscal_year": fiscal_year},
            {"item": item},
        ]
    }
    found = collection().get(where=where, include=["documents", "metadatas"])
    return [
        _row(chunk_id, document, meta)
        for chunk_id, document, meta in zip(found["ids"], found["documents"], found["metadatas"])
    ]


def ranked_sentences(chunks: list[dict], query: str, gate: str, limit: int = 1):
    """Rank gated sentences in these chunks by similarity to the query"""
    pool = []
    for chunk in chunks:
        for sentence in sentences_of(chunk["text"]):
            if re.search(gate, sentence, re.I):
                pool.append((chunk, sentence))
    if not pool:
        return []
    query_vector = _EMBED([query])[0]
    vectors = _EMBED([sentence for _chunk, sentence in pool])
    scored = [
        (_cosine(query_vector, vector), chunk, sentence)
        for (chunk, sentence), vector in zip(pool, vectors)
    ]
    scored.sort(key=lambda row: row[0], reverse=True)
    chosen = []
    seen = set()
    for score, chunk, sentence in scored:
        if sentence in seen:
            continue
        seen.add(sentence)
        chosen.append((chunk, sentence, score))
        if len(chosen) == limit:
            break
    return chosen


def chunks_for(ticker: str, fiscal_year: int, item: str, query: str, limit: int = 4):
    """Return the closest chunks inside one ticker, year, and item"""
    where = {
        "$and": [
            {"ticker": ticker},
            {"fiscal_year": fiscal_year},
            {"item": item},
        ]
    }
    store = collection()
    found = store.get(where=where, include=["documents", "metadatas"])
    count = len(found["ids"])
    if count == 0:
        return []
    ranked = store.query(
        query_texts=[query],
        n_results=min(limit, count),
        where=where,
        include=["documents", "metadatas"],
    )
    rows = []
    for chunk_id, document, meta in zip(ranked["ids"][0], ranked["documents"][0], ranked["metadatas"][0]):
        rows.append(_row(chunk_id, document, meta))
    return rows


def _cosine(left, right):
    """Cosine similarity of two embedding vectors"""
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    return dot / (left_norm * right_norm + 1e-9)


def best_sentence(chunks: list[dict], query: str):
    """Pick the sentence in these chunks closest to the query"""
    pool = []
    for chunk in chunks:
        for sentence in sentences_of(chunk["text"]):
            pool.append((chunk, sentence))
    if not pool:
        return None
    query_vector = _EMBED([query])[0]
    vectors = _EMBED([sentence for _chunk, sentence in pool])
    scored = [
        (_cosine(query_vector, vector), chunk, sentence)
        for (chunk, sentence), vector in zip(pool, vectors)
    ]
    scored.sort(key=lambda row: row[0], reverse=True)
    _score, chunk, sentence = scored[0]
    return chunk, sentence, scored[0][0]


def lexical_overlap(sentence: str, query: str):
    """Count query words of three letters or more that also appear in the sentence"""
    query_terms = set(re.findall(r"[a-z]{3,}", query.lower()))
    sentence_terms = set(re.findall(r"[a-z]{3,}", sentence.lower()))
    return len(query_terms & sentence_terms)


def best_lexical_sentence(chunks: list[dict], query: str):
    """Pick the sentence that shares the most query words, requiring at least two"""
    best = None
    for chunk in chunks:
        for sentence in sentences_of(chunk["text"]):
            score = lexical_overlap(sentence, query)
            if score >= 2 and (best is None or score > best[0]):
                best = (score, chunk, sentence)
    if best is None:
        return None
    return best[1], best[2], best[0]
