export type Citation = {
  source_id: string;
  span: string;
  ticker: string;
  fiscal_year: number;
  item: string;
  page_start: number;
  page_end: number;
  paragraph_ids: string[];
  accession: string;
  passage: string;
  span_start: number;
  span_end: number;
};

export type AnswerPayload = {
  status: "answered" | "abstained";
  answer: string;
  notes: string[];
  abstain_reason: string | null;
  citations: Citation[];
};

export type Example = {
  id: string;
  question: string;
  expected_behavior: "answer" | "abstain";
};

export type Company = {
  ticker: string;
  name: string;
  fiscal_years: number[];
};
