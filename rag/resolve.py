"""
Turn a question into the filings and items it is allowed to use.

"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = ROOT / "data" / "corpus.yaml"
ABSTAIN_MESSAGE = "The indexed 10-K filings do not support an answer to that question."

ALIASES = (
    ("microsoft", "MSFT"),
    ("alphabet", "GOOGL"),
    ("google", "GOOGL"),
    ("amazon", "AMZN"),
    ("caterpillar", "CAT"),
    ("msft", "MSFT"),
    ("googl", "GOOGL"),
    ("amzn", "AMZN"),
)
SHORT_NAME = {
    "MSFT": "Microsoft",
    "GOOGL": "Alphabet",
    "AMZN": "Amazon",
    "CAT": "Caterpillar",
}
NAME_STOP = {
    "What", "How", "Compare", "Item", "The", "This", "That", "Form", "Part",
    "During", "Cash", "Gross", "Does", "Did", "Its", "For", "And", "With",
    "From", "About", "Risk", "Risks", "Latest", "Management", "Discussion",
    "Analysis", "Which", "When", "Where", "Why",
}


def load_corpus():
    """Read the filing contract"""
    return yaml.safe_load(CORPUS_PATH.read_text())


def filings_for(corpus: dict):
    """Index each company's filings by fiscal year"""
    indexed = {}
    for company in corpus["companies"]:
        indexed[company["ticker"]] = {
            int(filing["fiscal_year"]): filing for filing in company["filings"]
        }
    return indexed


def mentioned_tickers(question: str):
    """Return corpus tickers named in the question, in the order written"""
    found = []
    for alias, ticker in sorted(ALIASES, key=lambda pair: len(pair[0]), reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", question, re.I) and ticker not in found:
            found.append(ticker)
    return found


def unknown_names(question: str):
    """Return capitalized names that are not one of the four indexed companies"""
    scrubbed = question
    for alias, _ticker in ALIASES:
        scrubbed = re.sub(rf"\b{re.escape(alias)}\b", " ", scrubbed, flags=re.I)
    names = re.findall(r"\b([A-Z][a-z]{2,})\b", scrubbed)
    return [name for name in names if name not in NAME_STOP]


def out_of_scope_source(question: str):
    """True when the question asks for a document this corpus does not contain"""
    return re.search(
        r"earnings call|conference call|transcript|\b10-Q\b|\b8-K\b|10-K/A",
        question,
        re.I,
    )


def items_for(question: str):
    """Choose Item 1A, Item 7, or both from the wording of the question"""
    items = []
    if re.search(r"item\s*1a|\brisks?\b", question, re.I):
        items.append("1A")
    if re.search(
        r"item\s*7|md&a|management's discussion|capital expenditure|capex|\binvest|spending|infrastructure",
        question,
        re.I,
    ):
        items.append("7")
    if re.search(r"item\s+1\b(?!\s*a)", question, re.I):
        items.append("1")
    return items or ["1A", "7"]


def asks_isolated_amount(question: str):
    """True when the question wants a dollar figure carved out of a larger total"""
    asks_amount = re.search(r"dollar amount|how much|what amount", question, re.I)
    isolated = re.search(r"\bonly\b|separate from|excluding|broken out", question, re.I)
    return bool(asks_amount and isolated)


def _choose_filings(question: str, by_year: dict):
    """Pick fiscal years for one company and note any substitution"""
    explicit = [int(year) for year in re.findall(r"FY\s*(20\d\d)", question, re.I)]
    masked = re.sub(r"FY\s*20\d\d", " ", question, flags=re.I)
    bare = [int(year) for year in re.findall(r"\b(20\d\d)\b", masked)]
    newest = max(by_year)
    chosen = []
    substituted = []
    missing = []

    def add(year: int):
        if year not in chosen:
            chosen.append(year)

    if explicit:
        for year in explicit:
            if year in by_year:
                add(year)
            else:
                missing.append(year)
    elif bare:
        for year in bare:
            if year in by_year:
                add(year)
            else:
                add(newest)
                substituted.append(year)
    else:
        add(newest)
    return chosen, substituted, missing


def resolve(question: str, corpus: dict | None = None):
    """Resolve one question into filings, items, and an abstain reason if any"""
    corpus = corpus or load_corpus()
    indexed = filings_for(corpus)
    if out_of_scope_source(question):
        return _empty("The question asks for a source that is outside the indexed 10-K filings.")
    tickers = mentioned_tickers(question)
    outsiders = unknown_names(question)
    if outsiders and not tickers:
        return _empty("The company is not one of the four indexed filers.")
    if not tickers:
        return _empty("The question does not name an indexed company.")

    filings = []
    notes = []
    for ticker in tickers:
        years, substituted, missing = _choose_filings(question, indexed[ticker])
        if missing and not years:
            notes.append(
                f"No {SHORT_NAME[ticker]} FY{missing[0]} 10-K is in the index."
            )
            continue
        for year in years:
            filing = indexed[ticker][year]
            filings.append(
                {
                    "ticker": ticker,
                    "fiscal_year": year,
                    "period_end": filing["period_end"],
                    "name": SHORT_NAME[ticker],
                }
            )
        for asked in substituted:
            used = indexed[ticker][max(indexed[ticker])]
            notes.append(
                f"No {SHORT_NAME[ticker]} FY{asked} 10-K is in the index. "
                f"{SHORT_NAME[ticker]}'s latest indexed annual report is the year ended {used['period_end']}."
            )
        if not substituted and re.search(r"\blatest\b", question, re.I):
            used = indexed[ticker][years[-1]]
            notes.append(
                f"{SHORT_NAME[ticker]}'s latest indexed annual report is the "
                f"FY{used['fiscal_year']} 10-K, year ended {used['period_end']}."
            )
    if not filings:
        return _empty(" ".join(notes) or ABSTAIN_MESSAGE)
    return {
        "filings": filings,
        "items": items_for(question),
        "notes": notes,
        "isolated_amount": asks_isolated_amount(question),
        "abstain_reason": None,
    }


def _empty(reason: str):
    """A resolution that must not retrieve or cite a filing"""
    return {
        "filings": [],
        "items": [],
        "notes": [],
        "isolated_amount": False,
        "abstain_reason": reason,
    }
