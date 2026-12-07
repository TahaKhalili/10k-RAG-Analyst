"""
Serve the verified answer payload and, when built, the showcase page
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from rag.ask import ask
from rag.resolve import ABSTAIN_MESSAGE, load_corpus
from rag.retrieve import normalize
from rag.verify import citation_holds

ROOT = Path(__file__).resolve().parents[1]
CHUNKS = ROOT / "data" / "chunks"
QUESTIONS = ROOT / "eval" / "questions.yaml"
DIST = ROOT / "web" / "dist"

app = FastAPI(title="10-K RAG Analyst", version="1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

_CHUNKS: dict[str, dict] | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class CitationOut(BaseModel):
    source_id: str
    span: str
    ticker: str
    fiscal_year: int
    item: str
    page_start: int
    page_end: int
    paragraph_ids: list[str]
    accession: str
    passage: str
    span_start: int
    span_end: int


class AnswerOut(BaseModel):
    status: str
    answer: str
    notes: list[str]
    abstain_reason: str | None
    citations: list[CitationOut]


def load_chunks():
    """Cache parsed chunk files so each citation can be re-checked on disk"""
    global _CHUNKS
    if _CHUNKS is None:
        records = {}
        for path in CHUNKS.glob("*.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    records[record["chunk_id"]] = record
        _CHUNKS = records
    return _CHUNKS


def passage_containing(chunk_text: str, span: str):
    """Return the paragraph that holds the cited sentence"""
    norm_span = normalize(span)
    paragraphs = [part for part in re.split(r"\n\s*\n", chunk_text) if part.strip()]
    matched = [part for part in paragraphs if norm_span in normalize(part)]
    if matched:
        return "\n\n".join(matched)
    return chunk_text


def locate_span(passage: str, span: str):
    """Find the cited words in the paragraph, allowing line-break differences"""
    tokens = span.split()
    if not tokens:
        return None
    pattern = r"\s+".join(re.escape(token) for token in tokens)
    match = re.search(pattern, passage)
    if match is None:
        return None
    return match.start(), match.end()


def render_answer(notes: list[str], citations: list[dict]):
    """Rebuild the answer from the citations that survived the disk check"""
    lines = list(notes)
    for citation in citations:
        lines.append(f"{citation['span']} [{citation['source_id']}]")
    return "\n\n".join(lines)


def verified_payload(question: str) -> dict:
    """Run ask() and return only citations that still match the chunk file"""
    result = ask(question)
    chunks = load_chunks()
    citations = []
    for citation in result["citations"]:
        record = chunks.get(citation["source_id"])
        if record is None or not citation_holds(citation["span"], record["text"]):
            continue
        passage = passage_containing(record["text"], citation["span"])
        located = locate_span(passage, citation["span"])
        if located is None:
            continue
        start, end = located
        if normalize(passage[start:end]) != normalize(citation["span"]):
            continue
        citations.append(
            {
                **citation,
                "passage": passage,
                "span_start": start,
                "span_end": end,
            }
        )
    if result["status"] == "answered" and not citations:
        return {
            "status": "abstained",
            "answer": ABSTAIN_MESSAGE,
            "notes": [],
            "abstain_reason": "The drafted citations did not match the stored paragraphs.",
            "citations": [],
        }
    notes = result["notes"] if citations else []
    answer = render_answer(notes, citations) if citations else result["answer"]
    return {
        "status": result["status"] if citations or result["status"] == "abstained" else "abstained",
        "answer": answer,
        "notes": notes,
        "abstain_reason": result["abstain_reason"],
        "citations": citations,
    }


@app.get("/api/health")
def health():
    """Report that the API process is up"""
    return {"status": "ok"}


@app.get("/api/corpus")
def corpus():
    """List the filings the showcase is allowed to cite"""
    data = load_corpus()
    companies = []
    for company in data["companies"]:
        companies.append(
            {
                "ticker": company["ticker"],
                "name": company["name"],
                "fiscal_years": [filing["fiscal_year"] for filing in company["filings"]],
            }
        )
    return {"companies": companies, "sections": data["sections"]}


@app.get("/api/examples")
def examples():
    """Return the contract questions without their gold answers"""
    document = yaml.safe_load(QUESTIONS.read_text())
    return [
        {
            "id": question["id"],
            "question": " ".join(question["question"].split()),
            "expected_behavior": question["expected_behavior"],
        }
        for question in document["questions"]
    ]


@app.post("/api/ask", response_model=AnswerOut)
def ask_question(body: AskRequest):
    """Return the verified payload for one question"""
    return verified_payload(body.question.strip())


if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="showcase")
