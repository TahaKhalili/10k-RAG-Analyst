"""Drop any factual sentence whose citation is not in the retrieved chunks

A citation counts only when its source id was retrieved for this question and
the highlighted span is an exact substring of that chunk after whitespace is
collapsed. Pages and paragraph ids are copied from the retrieved row, so the
wording of the answer cannot relabel which filing a sentence came from.
"""

from __future__ import annotations

import re

from rag.retrieve import normalize

SOURCE_ID = re.compile(r"\[([A-Z]+-\d{4}-[0-9A-Z]+-c\d{4})\]")


def citation_holds(span: str, chunk_text: str):
    """True when the span is an exact substring of the chunk"""
    return bool(span) and normalize(span) in normalize(chunk_text)


def verify(statements: list[dict], retrieved: dict[str, dict]):
    """Split statements into those that hold and those that are dropped"""
    kept = []
    dropped = []
    for statement in statements:
        source_id = statement["source_id"]
        chunk = retrieved.get(source_id)
        span = statement["span"]
        if chunk is None:
            dropped.append({**statement, "reason": "not_retrieved"})
            continue
        if not citation_holds(span, chunk["text"]):
            dropped.append({**statement, "reason": "span_mismatch"})
            continue
        kept.append(
            {
                "source_id": source_id,
                "span": normalize(span),
                "ticker": chunk["ticker"],
                "fiscal_year": chunk["fiscal_year"],
                "item": chunk["item"],
                "page_start": chunk["page_start"],
                "page_end": chunk["page_end"],
                "paragraph_ids": list(chunk["paragraph_ids"]),
                "accession": chunk["accession"],
            }
        )
    return kept, dropped


def statements_from_answer(answer: str):
    """Read span and source id pairs back out of an answer"""
    statements = []
    for line in answer.splitlines():
        match = SOURCE_ID.search(line)
        if not match:
            continue
        span = normalize(line[: match.start()])
        statements.append({"span": span, "source_id": match.group(1)})
    return statements
