"""Split parsed 10-K paragraphs into retrieval chunks

Each chunk stays inside one filing and one item, so Item 1A is never mixed
with Item 7. Chunks break on paragraph boundaries, aim for 800 to 1,200
tokens, and repeat one paragraph at the seam so a sentence on the boundary
is still retrieved with its neighbors. Output is JSONL under data/chunks/.
"""

from __future__ import annotations

import json
from pathlib import Path

import tiktoken
import yaml

ROOT = Path(__file__).resolve().parents[1]
PARSED = ROOT / "data" / "parsed"
CHUNKS = ROOT / "data" / "chunks"
QUESTIONS_PATH = ROOT / "eval" / "questions.yaml"

TARGET_MIN = 800
TARGET_MAX = 1200

_ENCODER = tiktoken.get_encoding("cl100k_base")


def token_count(text: str):
    """Count tokens with the cl100k tokenizer used by the chunk size window"""
    return len(_ENCODER.encode(text))


def load_paragraphs(path: Path):
    """Read one parsed JSONL file into paragraph records, in filing order"""
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def group_by_item(records: list[dict]):
    """Group paragraphs by item without changing their order inside the item"""
    grouped: dict[str, list[dict]] = {}
    for record in records:
        grouped.setdefault(record["item"], []).append(record)
    return grouped


def joined_tokens(paragraphs: list[dict], start: int, end: int):
    """Count tokens in the text a window would actually store"""
    text = "\n\n".join(paragraph["text"] for paragraph in paragraphs[start:end])
    return token_count(text)


def take_window(paragraphs: list[dict], start: int):
    """Take the next window of paragraphs that lands inside the token range

    Returns the exclusive end index. The last paragraph is the overlap the
    following window will repeat, unless this window is a single paragraph
    or it already reaches the end of the item.
    """
    end = start
    total = 0
    while end < len(paragraphs):
        nxt = end + 1
        total = joined_tokens(paragraphs, start, nxt)
        if nxt == start + 1 and total > TARGET_MAX:
            return nxt
        if nxt > start + 1 and total > TARGET_MAX:
            break
        end = nxt
        if total >= TARGET_MAX:
            break
    if end == start:
        return start + 1
    return end


def chunk_item(paragraphs: list[dict]):
    """Pack one item's paragraphs into overlapping windows"""
    spans: list[tuple[int, int]] = []
    start = 0
    while start < len(paragraphs):
        end = take_window(paragraphs, start)
        spans.append((start, end))
        if end >= len(paragraphs):
            break
        # Repeat the last paragraph. A one-paragraph window must advance,
        # or the same paragraph would be emitted forever.
        start = end - 1 if end - start > 1 else end
    if len(spans) >= 2:
        prev_start, _prev_end = spans[-2]
        last_start, last_end = spans[-1]
        tail = joined_tokens(paragraphs, last_start, last_end)
        merged = joined_tokens(paragraphs, prev_start, last_end)
        if tail < TARGET_MIN and merged <= TARGET_MAX:
            spans[-2] = (prev_start, last_end)
            spans.pop()
    return [paragraphs[start:end] for start, end in spans]


def build_chunk(window: list[dict], number: int):
    """Turn one window into a chunk record with page range and paragraph ids"""
    first = window[0]
    pages = [paragraph["page"] for paragraph in window if paragraph["page"] is not None]
    return {
        "chunk_id": f"{first['ticker']}-{first['fiscal_year']}-{first['item']}-c{number:04d}",
        "ticker": first["ticker"],
        "fiscal_year": first["fiscal_year"],
        "accession": first["accession"],
        "form": first["form"],
        "item": first["item"],
        "page_start": min(pages) if pages else None,
        "page_end": max(pages) if pages else None,
        "paragraph_ids": [paragraph["paragraph_id"] for paragraph in window],
        "text": "\n\n".join(paragraph["text"] for paragraph in window),
    }


def write_chunks(chunks: list[dict], ticker: str, fiscal_year: int):
    """Write one filing's chunks as JSONL and return that path"""
    CHUNKS.mkdir(parents=True, exist_ok=True)
    dest = CHUNKS / f"{ticker}-{fiscal_year}.jsonl"
    with dest.open("w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    return dest


def check_gold_spans(chunks_by_key: dict[tuple, list[dict]]):
    """Confirm every verified gold sentence survived inside some chunk"""
    questions = yaml.safe_load(QUESTIONS_PATH.read_text())
    failures = 0
    checked = 0
    for question in questions["questions"]:
        if question["gold_span_status"] != "verified":
            continue
        for span in question["gold_spans"]:
            key = (span["ticker"], span["fiscal_year"], span["item"])
            checked += 1
            chunks = chunks_by_key.get(key, [])
            if not any(span["text"] in chunk["text"] for chunk in chunks):
                print(f"FAIL {question['id']}: chunked {key} is missing a gold span")
                failures += 1
    if failures:
        print(f"{failures} gold span(s) missing from chunks")
        return failures
    print(f"{checked} gold spans sit inside a chunk")
    return 0


def main():
    """Chunk every parsed filing and check the gold spans"""
    chunks_by_key: dict[tuple, list[dict]] = {}
    for path in sorted(PARSED.glob("*.jsonl")):
        records = load_paragraphs(path)
        if not records:
            continue
        filing_chunks: list[dict] = []
        for item, paragraphs in group_by_item(records).items():
            for number, window in enumerate(chunk_item(paragraphs), start=1):
                chunk = build_chunk(window, number)
                filing_chunks.append(chunk)
                key = (chunk["ticker"], chunk["fiscal_year"], item)
                chunks_by_key.setdefault(key, []).append(chunk)
                count = token_count(chunk["text"])
                if count > TARGET_MAX:
                    print(f"NOTE {chunk['chunk_id']} is {count} tokens, above {TARGET_MAX}")
        ticker = records[0]["ticker"]
        fiscal_year = records[0]["fiscal_year"]
        dest = write_chunks(filing_chunks, ticker, fiscal_year)
        sizes = [token_count(chunk["text"]) for chunk in filing_chunks]
        print(
            f"{dest.relative_to(ROOT)}  {len(filing_chunks)} chunks"
            f"  tokens {min(sizes)}-{max(sizes)}"
        )
    if check_gold_spans(chunks_by_key):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
