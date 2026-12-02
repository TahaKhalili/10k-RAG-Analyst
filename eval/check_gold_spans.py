"""Confirm every gold span is still a verbatim substring of its 10-K.

Whitespace in the filing text is collapsed to single spaces, which is the
same rule used when the spans were copied. Abstain questions are skipped.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpus.yaml"
QUESTIONS = ROOT / "eval" / "questions.yaml"


def filing_text(path: Path) -> str:
    """Return the filing's visible text with whitespace collapsed to single spaces."""
    soup = BeautifulSoup(path.read_text(errors="replace"), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def raw_path(corpus: dict, ticker: str, fiscal_year: int) -> Path:
    """Locate the downloaded HTML for one company and fiscal year."""
    for company in corpus["companies"]:
        if company["ticker"] != ticker:
            continue
        for filing in company["filings"]:
            if filing["fiscal_year"] == fiscal_year:
                return (
                    ROOT
                    / "data"
                    / "raw"
                    / ticker
                    / str(fiscal_year)
                    / filing["primary_document"]
                )
    raise KeyError(f"{ticker} FY{fiscal_year} is not in the corpus")


def main() -> int:
    """Check each gold span against its filing and return a process exit code."""
    corpus = yaml.safe_load(CORPUS.read_text())
    questions = yaml.safe_load(QUESTIONS.read_text())
    cache: dict[tuple[str, int], str] = {}
    failures = 0
    checked = 0
    for question in questions["questions"]:
        if question["gold_span_status"] == "not_applicable":
            continue
        if question["gold_span_status"] == "confirmed_absent":
            if question["gold_spans"]:
                print(f"FAIL {question['id']}: confirmed_absent still has spans")
                failures += 1
            continue
        if not question["gold_spans"]:
            print(f"FAIL {question['id']}: verified question has no gold spans")
            failures += 1
            continue
        for span in question["gold_spans"]:
            key = (span["ticker"], span["fiscal_year"])
            if key not in cache:
                cache[key] = filing_text(raw_path(corpus, *key))
            checked += 1
            if span["text"] not in cache[key]:
                print(f"FAIL {question['id']}: missing span in {key[0]} FY{key[1]}")
                print(f"     {span['text'][:120]}")
                failures += 1
    if failures:
        print(f"{failures} gold span check(s) failed")
        return 1
    print(f"{checked} gold spans match the downloaded filings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
