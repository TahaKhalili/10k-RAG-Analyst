"""Turn each Form 10-K HTML file into paragraph records for Items 1, 1A, and 7

The chunker and the citation verifier both read these records. A record keeps
the printed page, the 10-K item, and the paragraph text so a later answer can
point at the exact place in the filing. Output is JSONL under data/parsed/,
which is gitignored and rebuilt from data/raw/.

Page breaks are the hr elements EDGAR's HTML uses between printed pages. The
footer number just before that break is the printed page. Item boundaries come
from the long body heading, not the short table-of-contents entry
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = ROOT / "data" / "corpus.yaml"
QUESTIONS_PATH = ROOT / "eval" / "questions.yaml"
PARSED = ROOT / "data" / "parsed"

# Items the demo questions cite. The parser keeps these and stops at the next item.
KEPT_ITEMS = ("1", "1A", "7")
ITEM_HEADING = re.compile(r"^item\s+(\d+[a-z]?)\b", re.I)
BARE_ITEM = re.compile(r"^item\s+\d+[a-z]?\.?$", re.I)
PAGE_NUMBER = re.compile(r"(\d{1,3})\.?")
RUNNING_HEADER = re.compile(r"^part\s+[ivxlcdm]+\b", re.I)


def normalize_text(text: str):
    """Collapse whitespace without inserting spaces between styled letters"""
    return " ".join(text.split())


def load_soup(path: Path):
    """Parse a filing and remove scripts, styles, and hidden XBRL blocks"""
    soup = BeautifulSoup(path.read_text(errors="replace"), "html.parser")
    for tag in list(soup.find_all(["script", "style"])):
        tag.decompose()
    hidden = [
        tag
        for tag in soup.find_all(True)
        if "display:none" in (tag.get("style") or "").lower().replace(" ", "")
    ]
    for tag in hidden:
        if tag.parent is not None:
            tag.decompose()
    return soup


def is_page_break(tag: Tag):
    """True when this element is the horizontal rule that ends a printed page"""
    if tag.name != "hr":
        return False
    return "page-break" in (tag.get("style") or "").lower()


def leaf_text(tag: Tag):
    """Return this element's text when no direct child is another block"""
    if tag.name == "p":
        blocked = {"p"}
    elif tag.name == "div":
        blocked = {"div", "p", "table"}
    elif tag.name == "td":
        blocked = {"td", "div", "p", "table"}
    else:
        return ""
    for child in tag.children:
        if isinstance(child, Tag) and child.name in blocked:
            return ""
    return normalize_text(tag.get_text("", strip=False))


def heading_item(text: str):
    """Return the item id when a short line is an Item heading, such as 1A or 7"""
    if len(text) > 240:
        return None
    match = ITEM_HEADING.match(text)
    if not match:
        return None
    return match.group(1).upper()


def is_chrome(text: str):
    """True for page numbers, running headers, and repeated table-of-contents links"""
    if text.lower() in {"table of contents", "index"}:
        return True
    if PAGE_NUMBER.fullmatch(text):
        return True
    if RUNNING_HEADER.match(text) and len(text) < 80:
        return True
    return False


def page_number_from(recent: list[str]):
    """Read the printed page number from the footer leaves just before a page break"""
    for text in reversed(recent[-8:]):
        match = PAGE_NUMBER.fullmatch(text)
        if match:
            return int(match.group(1))
    return None


def iter_pages(soup: BeautifulSoup) -> list[tuple[int | None, list[dict]]]:
    """Split the filing into printed pages of heading and prose blocks"""
    pages: list[tuple[int | None, list[dict]]] = []
    blocks: list[dict] = []
    recent: list[str] = []

    def flush():
        nonlocal blocks, recent
        pages.append((page_number_from(recent), blocks))
        blocks = []
        recent = []

    for element in soup.descendants:
        if not isinstance(element, Tag):
            continue
        if is_page_break(element):
            flush()
            continue
        if not any(isinstance(child, Tag) for child in element.children):
            text = normalize_text(element.get_text("", strip=False))
            if text:
                recent.append(text)
                if len(recent) > 12:
                    recent.pop(0)
        text = leaf_text(element)
        if not text:
            continue
        item = heading_item(text)
        if item:
            blocks.append({"kind": "heading", "item": item, "text": text})
            continue
        if element.name == "td" or is_chrome(text) or len(text) < 40:
            continue
        blocks.append({"kind": "prose", "item": None, "text": text})

    if blocks or recent:
        flush()
    return pages


def demote_bare_labels(blocks: list[dict]):
    """Ignore bare item numbers when the filing also prints a full item title

    Microsoft repeats "Item 1" in the page header. That label is not a new
    section when "ITEM 1. BUSINESS" already marks the body
    """
    titled = {
        block["item"]
        for block in blocks
        if block["kind"] == "heading" and not BARE_ITEM.fullmatch(block["text"])
    }
    for block in blocks:
        if (
            block["kind"] == "heading"
            and block["item"] in titled
            and BARE_ITEM.fullmatch(block["text"])
        ):
            block["kind"] = "chrome"


def section_bounds(blocks: list[dict]) -> dict[str, tuple[int, int]]:
    """Pick the body span of each kept item, ignoring the table of contents"""
    headings = [
        (index, block["item"])
        for index, block in enumerate(blocks)
        if block["kind"] == "heading"
    ]
    bounds: dict[str, tuple[int, int]] = {}
    for item in KEPT_ITEMS:
        best: tuple[int, int, int] | None = None
        for position, (start, heading) in enumerate(headings):
            if heading != item:
                continue
            end = headings[position + 1][0] if position + 1 < len(headings) else len(blocks)
            weight = sum(len(blocks[index]["text"]) for index in range(start + 1, end))
            if best is None or weight > best[0]:
                best = (weight, start, end)
        if best and best[0] > 0:
            bounds[item] = (best[1], best[2])
    return bounds


def parse_filing(path: Path, filing: dict, ticker: str):
    """Build paragraph records for one downloaded 10-K"""
    pages = iter_pages(load_soup(path))
    blocks: list[dict] = []
    for page, page_blocks in pages:
        for block in page_blocks:
            blocks.append({**block, "page": page})
    demote_bare_labels(blocks)

    records: list[dict] = []
    for item, (start, end) in section_bounds(blocks).items():
        paragraph_number = 0
        for block in blocks[start + 1 : end]:
            if block["kind"] != "prose":
                continue
            paragraph_number += 1
            records.append(
                {
                    "ticker": ticker,
                    "fiscal_year": filing["fiscal_year"],
                    "accession": filing["accession"],
                    "form": filing["form"],
                    "item": item,
                    "page": block["page"],
                    "paragraph_id": (
                        f"{ticker}-{filing['fiscal_year']}-{item}-p{paragraph_number:04d}"
                    ),
                    "text": block["text"],
                }
            )
    return records


def write_records(records: list[dict], ticker: str, fiscal_year: int):
    """Write one filing's paragraphs as JSONL and return that path"""
    PARSED.mkdir(parents=True, exist_ok=True)
    dest = PARSED / f"{ticker}-{fiscal_year}.jsonl"
    with dest.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return dest


def raw_file(ticker: str, filing: dict):
    """Path of one filing's downloaded HTML"""
    return ROOT / "data" / "raw" / ticker / str(filing["fiscal_year"]) / filing["primary_document"]


def check_gold_spans(records_by_key: dict[tuple, list[dict]]):
    """Confirm every verified gold sentence survived inside its parsed item"""
    questions = yaml.safe_load(QUESTIONS_PATH.read_text())
    failures = 0
    checked = 0
    for question in questions["questions"]:
        if question["gold_span_status"] != "verified":
            continue
        for span in question["gold_spans"]:
            key = (span["ticker"], span["fiscal_year"], span["item"])
            checked += 1
            paragraphs = records_by_key.get(key, [])
            if not any(span["text"] in record["text"] for record in paragraphs):
                print(f"FAIL {question['id']}: parsed {key} is missing a gold span")
                failures += 1
    if failures:
        print(f"{failures} gold span(s) missing from parsed paragraphs")
        return failures
    print(f"{checked} gold spans sit inside the parsed items")
    return 0


def main():
    """Parse every corpus filing, write JSONL, and check the gold spans"""
    corpus = yaml.safe_load(CORPUS_PATH.read_text())
    records_by_key: dict[tuple, list[dict]] = {}
    for company in corpus["companies"]:
        ticker = company["ticker"]
        for filing in company["filings"]:
            path = raw_file(ticker, filing)
            records = parse_filing(path, filing, ticker)
            dest = write_records(records, ticker, filing["fiscal_year"])
            counts: dict[str, int] = {}
            pages: dict[str, set] = {}
            for record in records:
                counts[record["item"]] = counts.get(record["item"], 0) + 1
                pages.setdefault(record["item"], set()).add(record["page"])
                key = (record["ticker"], record["fiscal_year"], record["item"])
                records_by_key.setdefault(key, []).append(record)
            summary = ", ".join(
                f"Item {item}: {counts.get(item, 0)} paragraphs"
                for item in KEPT_ITEMS
            )
            print(f"{dest.relative_to(ROOT)}  {summary}")
    if check_gold_spans(records_by_key):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
