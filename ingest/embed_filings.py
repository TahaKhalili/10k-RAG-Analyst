"""Embed the chunked filings and store them in a local Chroma index.

The embedding model is the small ONNX MiniLM that ships with Chroma, so this
step does not call an API and does not need a key. Each chunk is stored with
ticker, fiscal year, and item metadata. A later query filters on those fields
before ranking, so a question about Alphabet FY2025 Item 1A cannot retrieve
a Microsoft paragraph. The index lives at data/index/ and is rebuilt from
data/chunks/ on every run.
"""

from __future__ import annotations

import json
from pathlib import Path

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

ROOT = Path(__file__).resolve().parents[1]
CHUNKS = ROOT / "data" / "chunks"
INDEX = ROOT / "data" / "index"
COLLECTION = "filings"

# Chroma metadata values must be scalars. Paragraph ids are joined for storage
# and split again when a citation needs the list.
PARAGRAPH_SEP = "|"


def load_chunks():
    """Read every chunk JSONL file produced by chunk_filings.py"""
    chunks = []
    for path in sorted(CHUNKS.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                chunks.append(json.loads(line))
    return chunks


def metadata_for(chunk: dict):
    """Copy the fields a filtered query is allowed to constrain"""
    return {
        "ticker": chunk["ticker"],
        "fiscal_year": int(chunk["fiscal_year"]),
        "accession": chunk["accession"],
        "form": chunk["form"],
        "item": chunk["item"],
        "page_start": int(chunk["page_start"]),
        "page_end": int(chunk["page_end"]),
        "paragraph_ids": PARAGRAPH_SEP.join(chunk["paragraph_ids"]),
    }


def rebuild_collection(chunks: list[dict]):
    """Replace the filings collection with embeddings of the current chunks"""
    INDEX.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(INDEX))
    existing = {collection.name for collection in client.list_collections()}
    if COLLECTION in existing:
        client.delete_collection(COLLECTION)
    collection = client.create_collection(
        name=COLLECTION,
        embedding_function=DefaultEmbeddingFunction(),
        metadata={"hnsw:space": "cosine"},
    )
    collection.add(
        ids=[chunk["chunk_id"] for chunk in chunks],
        documents=[chunk["text"] for chunk in chunks],
        metadatas=[metadata_for(chunk) for chunk in chunks],
    )
    return collection


def check_filter(collection):
    """Fail if a filtered query returns a chunk from another filing or item"""
    where = {
        "$and": [
            {"ticker": "GOOGL"},
            {"fiscal_year": 2025},
            {"item": "1A"},
        ]
    }
    stored = collection.get(where=where)
    if not stored["ids"]:
        print("FAIL filter: Alphabet FY2025 Item 1A returned nothing")
        return 1
    for meta in stored["metadatas"]:
        if meta["ticker"] != "GOOGL" or meta["fiscal_year"] != 2025 or meta["item"] != "1A":
            print(f"FAIL filter: stored row leaked {meta['ticker']} FY{meta['fiscal_year']} {meta['item']}")
            return 1
    ranked = collection.query(
        query_texts=["supply chain and capital expenditure risks"],
        n_results=5,
        where=where,
    )
    for meta in ranked["metadatas"][0]:
        if meta["ticker"] != "GOOGL" or meta["fiscal_year"] != 2025 or meta["item"] != "1A":
            print(f"FAIL query: ranked row leaked {meta['ticker']} FY{meta['fiscal_year']} {meta['item']}")
            return 1
    print(
        f"filter holds: {len(stored['ids'])} Alphabet FY2025 Item 1A chunks,"
        f" top hit {ranked['ids'][0][0]}"
    )
    return 0


def main():
    """Embed every chunk, store it, and check that metadata filters hold"""
    chunks = load_chunks()
    if not chunks:
        print(f"no chunks under {CHUNKS.relative_to(ROOT)}; run ingest/chunk_filings.py first")
        raise SystemExit(1)
    collection = rebuild_collection(chunks)
    print(f"{INDEX.relative_to(ROOT)}  collection {COLLECTION}  {collection.count()} chunks")
    if check_filter(collection):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
