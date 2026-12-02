from __future__ import annotations

import time
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "corpus.yaml"
RAW = ROOT / "data" / "raw"
# EDGAR rejects undeclared clients. Include a name and a contact token
USER_AGENT = "10k-RAG-Analyst ahmadtahakhalili@desktop.local"


def main():
    """Download any corpus filing that is not already saved under data/raw"""
    corpus = yaml.safe_load(CORPUS.read_text())
    for company in corpus["companies"]:
        ticker = company["ticker"]
        for filing in company["filings"]:
            dest = RAW / ticker / str(filing["fiscal_year"]) / filing["primary_document"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.stat().st_size > 0:
                print(f"skip {dest.relative_to(ROOT)} ({dest.stat().st_size} bytes)")
                continue
            request = urllib.request.Request(
                filing["url"],
                headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            )
            print(f"get  {filing['url']}")
            with urllib.request.urlopen(request, timeout=120) as response:
                dest.write_bytes(response.read())
            print(f"saved {dest.relative_to(ROOT)} ({dest.stat().st_size} bytes)")
            time.sleep(0.3)


if __name__ == "__main__":
    main()
