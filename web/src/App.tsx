import { useEffect, useState } from "react";
import type { AnswerPayload, Citation, Company, Example } from "./types";

const ITEM_NAMES: Record<string, string> = {
  "1": "Business",
  "1A": "Risk Factors",
  "7": "MD&A",
};

function pages(citation: Citation) {
  if (citation.page_start === citation.page_end) return `p. ${citation.page_start}`;
  return `pp. ${citation.page_start}–${citation.page_end}`;
}

function Passage({ citation, active }: { citation: Citation; active: boolean }) {
  const { passage, span_start, span_end } = citation;
  return (
    <article
      className={active ? "passage active" : "passage"}
      id={`${citation.source_id}-${citation.span_start}`}
    >
      <header>
        <strong>
          {citation.ticker} FY{citation.fiscal_year}
        </strong>
        <span>
          Item {citation.item} · {ITEM_NAMES[citation.item] ?? "10-K"} · {pages(citation)}
        </span>
        <code>{citation.source_id}</code>
      </header>
      <p>
        {passage.slice(0, span_start)}
        <mark>{passage.slice(span_start, span_end)}</mark>
        {passage.slice(span_end)}
      </p>
    </article>
  );
}

export function App() {
  const [companies, setCompanies] = useState<Company[]>([]);
  const [examples, setExamples] = useState<Example[]>([]);
  const [question, setQuestion] = useState(
    "Compare the AI infrastructure spending and supply chain risks mentioned by Microsoft and Alphabet in 2026.",
  );
  const [result, setResult] = useState<AnswerPayload | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/corpus")
      .then((response) => response.json())
      .then((body) => setCompanies(body.companies))
      .catch(() => setError("The API is not running. Start it, then reload this page."));
    fetch("/api/examples")
      .then((response) => response.json())
      .then((body) => setExamples(body))
      .catch(() => undefined);
  }, []);

  async function submit(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 3) return;
    setQuestion(trimmed);
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: trimmed }),
      });
      if (!response.ok) {
        setError("The API rejected that question.");
        setResult(null);
        return;
      }
      const body = (await response.json()) as AnswerPayload;
      setResult(body);
      const first = body.citations[0];
      setActiveId(first ? first.source_id + first.span_start : null);
    } catch {
      setError("The API is not running. Start it, then try again.");
    } finally {
      setBusy(false);
    }
  }

  function focusCitation(citation: Citation) {
    setActiveId(citation.source_id + citation.span_start);
    document
      .getElementById(`${citation.source_id}-${citation.span_start}`)
      ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  return (
    <div className="page">
      <header className="mast">
        <p className="eyebrow">SEC Form 10-K · eight filings · cited answers only</p>
        <h1>10-K RAG Analyst</h1>
        <p className="lede">
          Ask about Microsoft, Alphabet, Amazon, or Caterpillar. The answer is a
          sentence copied from Item 1, Item 1A, or Item 7. The paragraph it came
          from sits beside it, with those words highlighted. If the filing does
          not say it, the page abstains.
        </p>
        <ul className="filings">
          {companies.map((company) => (
            <li key={company.ticker}>
              <strong>{company.ticker}</strong>
              <span>{company.name}</span>
              <span>FY {company.fiscal_years.join(" · ")}</span>
            </li>
          ))}
        </ul>
      </header>

      <main>
        <section className="ask">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit(question);
            }}
          >
            <label htmlFor="question">Question</label>
            <textarea
              id="question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={4}
            />
            <button type="submit" disabled={busy}>
              {busy ? "Reading the filings…" : "Ask the filings"}
            </button>
          </form>
          <div className="examples">
            {examples.map((example) => (
              <button
                key={example.id}
                type="button"
                className="chip"
                onClick={() => void submit(example.question)}
                disabled={busy}
              >
                {example.expected_behavior === "abstain" ? "Abstain · " : ""}
                {example.question}
              </button>
            ))}
          </div>
          {error && <p className="error">{error}</p>}
        </section>
        <div className="desk">
          <div className="answer" aria-live="polite">
            {!result && <p className="empty">The verified answer will appear here.</p>}
            {result?.status === "abstained" && (
              <div className="abstain">
                <p className="status">Abstained</p>
                <p>{result.answer}</p>
                {result.abstain_reason && <p className="reason">{result.abstain_reason}</p>}
              </div>
            )}
            {result?.status === "answered" && (
              <>
                <p className="status">Answered from the filings</p>
                {result.notes.map((note) => (
                  <p key={note} className="note">
                    {note}
                  </p>
                ))}
                {result.citations.map((citation) => (
                  <button
                    key={citation.source_id + citation.span_start}
                    type="button"
                    className={
                      citation.source_id + citation.span_start === activeId
                        ? "sentence active"
                        : "sentence"
                    }
                    onClick={() => focusCitation(citation)}
                  >
                    {citation.span}
                    <span>
                      {citation.ticker} FY{citation.fiscal_year} · Item {citation.item} · {pages(citation)}
                    </span>
                  </button>
                ))}
              </>
            )}
          </div>
          <section className="sources" aria-label="Cited paragraphs">
          <h2>Filing text</h2>
          {!result && <p className="empty">The cited paragraph will appear here, with the sentence marked.</p>}
          {result?.status === "abstained" && (
            <p className="empty">Nothing was cited. An abstention does not quote a filing.</p>
          )}
          {result?.citations.map((citation) => (
            <Passage
              key={citation.source_id + citation.span_start}
              citation={citation}
              active={citation.source_id + citation.span_start === activeId}
            />
          ))}
          </section>
        </div>
      </main>
    </div>
  );
}
