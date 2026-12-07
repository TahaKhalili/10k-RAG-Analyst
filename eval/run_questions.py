"""
Run the ten-question contract through the answerer and the citation check
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rag.ask import ask
from rag.resolve import ABSTAIN_MESSAGE
from rag.verify import citation_holds, verify

QUESTIONS = ROOT / "eval" / "questions.yaml"
CHUNKS = ROOT / "data" / "chunks"


def load_chunks():
    """Index chunk records by id so the eval can re-check spans on disk"""
    records = {}
    for path in CHUNKS.glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                records[record["chunk_id"]] = record
    return records


def gold_hit(question: dict, citations: list[dict]):
    """Return whether the cited spans cover the contract's gold_match rule"""
    spans = question.get("gold_spans") or []
    if not spans:
        return True
    def covered(span):
        return any(
            span["text"] in citation["span"]
            and citation["ticker"] == span["ticker"]
            and citation["fiscal_year"] == span["fiscal_year"]
            and citation["item"] == span["item"]
            for citation in citations
        )
    mode = question.get("gold_match")
    if mode == "any":
        return any(covered(span) for span in spans)
    if mode == "every_role":
        roles = {}
        for span in spans:
            roles.setdefault(span["role"], []).append(covered(span))
        return all(any(hits) for hits in roles.values())
    if mode == "every_filing":
        filings = {}
        for span in spans:
            filings.setdefault((span["ticker"], span["fiscal_year"]), []).append(covered(span))
        return all(any(hits) for hits in filings.values())
    return False


def check_answered(question: dict, result: dict, chunks: dict):
    """Fail if an answer cites the wrong filing or a span the chunk does not contain"""
    failures = []
    allowed = {(company["ticker"], company["fiscal_year"]) for company in question["companies"]}
    allowed_items = set(question["items"])
    seen_companies = set()
    seen_years = set()
    if not result["citations"]:
        failures.append("answered with no citations")
    for citation in result["citations"]:
        key = (citation["ticker"], citation["fiscal_year"])
        seen_companies.add(citation["ticker"])
        seen_years.add((citation["ticker"], citation["fiscal_year"]))
        if key not in allowed:
            failures.append(f"cited {key}, outside the contract filings")
        if citation["item"] not in allowed_items:
            failures.append(f"cited item {citation['item']}, outside {sorted(allowed_items)}")
        record = chunks.get(citation["source_id"])
        if record is None:
            failures.append(f"unknown chunk {citation['source_id']}")
            continue
        if not citation_holds(citation["span"], record["text"]):
            failures.append(f"span is not in {citation['source_id']}")
        if record["ticker"] != citation["ticker"] or record["fiscal_year"] != citation["fiscal_year"]:
            failures.append(f"{citation['source_id']} was relabeled")
        if f"[{citation['source_id']}]" not in result["answer"]:
            failures.append(f"answer text omits {citation['source_id']}")
    if question.get("requires_citation_from_each_company"):
        for company in question["companies"]:
            if company["ticker"] not in seen_companies:
                failures.append(f"missing a citation from {company['ticker']}")
    if question.get("requires_each_fiscal_year"):
        for company in question["companies"]:
            key = (company["ticker"], company["fiscal_year"])
            if key not in seen_years:
                failures.append(f"missing a citation from {key}")
    for note in question.get("must_state") or []:
        if note.startswith("Alphabet's latest indexed"):
            if note not in result["answer"]:
                failures.append("missing the Alphabet year disclosure")
    return failures


def check_abstained(result: dict):
    """Fail if an abstention still carries a citation or a filing fact"""
    failures = []
    if result["answer"] != ABSTAIN_MESSAGE:
        failures.append("abstain text was rewritten")
    if result["citations"]:
        failures.append("abstain still has citations")
    if "$" in result["answer"]:
        failures.append("abstain contains a dollar amount")
    return failures


def check_verifier_rejects_a_fake_span(chunks: dict):
    """The verifier must drop a sentence that is not in the retrieved chunk"""
    chunk_id, record = next(iter(chunks.items()))
    retrieved = {
        chunk_id: {
            "chunk_id": chunk_id,
            "text": record["text"],
            "ticker": record["ticker"],
            "fiscal_year": record["fiscal_year"],
            "item": record["item"],
            "page_start": record["page_start"],
            "page_end": record["page_end"],
            "paragraph_ids": record["paragraph_ids"],
            "accession": record["accession"],
            "form": record["form"],
        }
    }
    real = " ".join(record["text"].split())
    real_sentence = real.split(". ")[0] + "."
    if real_sentence not in real:
        real_sentence = real[:80]
    statements = [
        {"span": real_sentence, "source_id": chunk_id},
        {"span": "Microsoft spent $999 billion on AI-only capital expenditure.", "source_id": chunk_id},
        {"span": real_sentence, "source_id": "TSLA-2025-7-c0001"},
    ]
    kept, dropped = verify(statements, retrieved)
    reasons = sorted(item["reason"] for item in dropped)
    if len(kept) != 1 or kept[0]["source_id"] != chunk_id:
        return ["verifier kept a sentence it should have dropped"]
    if reasons != ["not_retrieved", "span_mismatch"]:
        return [f"verifier reasons were {reasons}"]
    return []


def main():
    """Score every contract question and the verifier's rejection check"""
    questions = yaml.safe_load(QUESTIONS.read_text())["questions"]
    chunks = load_chunks()
    failures = 0
    gold_hits = 0
    gold_total = 0
    verifier_failures = check_verifier_rejects_a_fake_span(chunks)
    if verifier_failures:
        failures += 1
        print("FAIL verifier self-check")
        for reason in verifier_failures:
            print(f"     {reason}")
    else:
        print("PASS verifier drops a fake dollar sentence and an unknown source id")

    for question in questions:
        result = ask(question["question"])
        problems = []
        expected = "answered" if question["expected_behavior"] == "answer" else "abstained"
        if result["status"] != expected:
            problems.append(f"status {result['status']}, contract wants {expected}")
        gold_label = ""
        if expected == "abstained":
            problems.extend(check_abstained(result))
        else:
            problems.extend(check_answered(question, result, chunks))
            gold_total += 1
            hit = gold_hit(question, result["citations"])
            gold_hits += int(hit)
            gold_label = "  gold=hit" if hit else "  gold=miss"
        label = "PASS" if not problems else "FAIL"
        if problems:
            failures += 1
        print(
            f"{label} {question['id']}  {result['status']}"
            f"  citations={len(result['citations'])}{gold_label}"
        )
        for reason in problems:
            print(f"     {reason}")
        for citation in result["citations"]:
            preview = citation["span"][:110]
            print(f"     {citation['ticker']} FY{citation['fiscal_year']} {citation['item']} {citation['source_id']}")
            print(f"       {preview}")

    print(f"{gold_hits}/{gold_total} answered questions covered their gold rule")
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print(f"{len(questions)} questions matched the contract")
    return 0


if __name__ == "__main__":
    sys.exit(main())
