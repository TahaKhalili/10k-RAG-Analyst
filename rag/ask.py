"""
Answer one question from the indexed filings and verify the citations
"""

from __future__ import annotations

import re

from rag.resolve import ABSTAIN_MESSAGE, resolve
from rag.retrieve import (
    all_chunks,
    best_lexical_sentence,
    best_sentence,
    chunks_for,
    normalize,
    ranked_sentences,
    sentences_of,
)
from rag.verify import verify

# Aspects are searched only when the question itself uses that language.
# The query is what gets embedded. It is not a sentence from a filing.
ASPECTS = (
    {
        "name": "supply",
        "triggers": (r"supply", r"supplier", r"raw material", r"fulfillment", r"inventory"),
        "query": "supply chain risks from suppliers, raw materials, fulfillment, inventory, and component shortages",
        "gate": r"supply|\bsupplier|raw material|fulfillment|inventory",
    },
    {
        "name": "spending",
        "triggers": (r"capital expenditure", r"capex", r"spending", r"infrastructure", r"\binvest"),
        "query": "capital expenditures and investment in cloud and AI infrastructure",
        "gate": r"capital expenditure|infrastructure|\binvest|cloud|\bAI\b|artificial intelligence",
    },
    {
        "name": "competition",
        "triggers": (r"competit",),
        "query": "risks related to competition",
        "gate": r"competit",
    },
)

# A comparison that names two filings and no topic still needs something to
# look up. These probes stay inside the resolved item.
COMPARE_PROBES = (
    "supply chain suppliers raw materials components shortages",
    "capital expenditures AI infrastructure investment costs",
)

MONEY = re.compile(r"\$\s?\d|\d+(?:\.\d+)?\s+billion", re.I)
EXCLUSIVE = re.compile(r"AI-only|only capital|exclusively|separate from", re.I)


def aspects_for(question: str):
    """Return the topic queries the question actually asks about"""
    found = []
    for aspect in ASPECTS:
        if any(re.search(trigger, question, re.I) for trigger in aspect["triggers"]):
            found.append(aspect)
    return found


def _abstain(reason: str):
    """The only response allowed when no cited sentence survives"""
    return {
        "status": "abstained",
        "answer": ABSTAIN_MESSAGE,
        "citations": [],
        "notes": [],
        "abstain_reason": reason,
    }


def _exclusive_sentence(resolution: dict):
    """Find a sentence that states the isolated dollar amount, if the filing has one"""
    for filing in resolution["filings"]:
        for item in resolution["items"]:
            for chunk in all_chunks(filing["ticker"], filing["fiscal_year"], item):
                for sentence in sentences_of(chunk["text"]):
                    if MONEY.search(sentence) and EXCLUSIVE.search(sentence):
                        return chunk, sentence
    return None


def _select(question: str, resolution: dict):
    """Choose cited sentences and the chunks they were taken from"""
    aspects = aspects_for(question)
    statements = []
    retrieved = {}
    seen = set()

    def add(chunk, sentence):
        key = normalize(sentence)
        if key in seen:
            return
        seen.add(key)
        retrieved[chunk["chunk_id"]] = chunk
        statements.append({"span": key, "source_id": chunk["chunk_id"]})

    if aspects:
        per_aspect = 2 if re.search(r"\bor\b", question, re.I) else 1
        for filing in resolution["filings"]:
            for aspect in aspects:
                pool = []
                for item in resolution["items"]:
                    pool.extend(all_chunks(filing["ticker"], filing["fiscal_year"], item))
                for chunk, sentence, _score in ranked_sentences(
                    pool, aspect["query"], aspect["gate"], per_aspect
                ):
                    add(chunk, sentence)
        return statements, retrieved

    years = {filing["fiscal_year"] for filing in resolution["filings"]}
    if len(years) < 2:
        for filing in resolution["filings"]:
            for item in resolution["items"]:
                chunks = chunks_for(filing["ticker"], filing["fiscal_year"], item, question)
                picked = best_sentence(chunks, question)
                if picked:
                    add(picked[0], picked[1])
        return statements, retrieved

    for filing in resolution["filings"]:
        for probe in COMPARE_PROBES:
            for item in resolution["items"]:
                chunks = chunks_for(filing["ticker"], filing["fiscal_year"], item, probe)
                picked = best_lexical_sentence(chunks, probe)
                if picked:
                    add(picked[0], picked[1])
    return statements, retrieved


def _render(notes: list[str], citations: list[dict]):
    """Join the scope notes and the cited sentences"""
    lines = list(notes)
    for citation in citations:
        lines.append(f"{citation['span']} [{citation['source_id']}]")
    return "\n\n".join(lines)


def ask(question: str):
    """Resolve, retrieve, quote, and verify one question"""
    resolution = resolve(question)
    if resolution["abstain_reason"]:
        return _abstain(resolution["abstain_reason"])
    if resolution["isolated_amount"]:
        found = _exclusive_sentence(resolution)
        if found is None:
            return _abstain(
                "No indexed sentence states that amount separately from the broader total."
            )
        chunk, sentence = found
        retrieved = {chunk["chunk_id"]: chunk}
        statements = [{"span": normalize(sentence), "source_id": chunk["chunk_id"]}]
    else:
        statements, retrieved = _select(question, resolution)
        if not statements:
            return _abstain("No retrieved sentence addressed the question.")
    kept, _dropped = verify(statements, retrieved)
    if not kept:
        return _abstain("Every drafted citation failed the substring check.")
    return {
        "status": "answered",
        "answer": _render(resolution["notes"], kept),
        "citations": kept,
        "notes": resolution["notes"],
        "abstain_reason": None,
    }


if __name__ == "__main__":
    import sys

    question = " ".join(sys.argv[1:]) or (
        "Compare the AI infrastructure spending and supply chain risks mentioned "
        "by Microsoft and Alphabet in 2026."
    )
    result = ask(question)
    print(result["status"])
    print(result["answer"])
