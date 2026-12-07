import type { ComparisonRange, ControlledComparison, Pipeline, QueryResult, Trial } from "./types";

export const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
export const money = (value: number | null) => value === null ? "Unestimated" : `$${value.toFixed(6)}`;
export const trialLabel = (number: number, controlled = false) => number === 0 && !controlled ? "Baseline" : `Trial ${number}`;
export const pairedTrial = (number: number) => number + (number % 2 ? -1 : 1);

export const embeddingChoices = [
  { id: "BAAI/bge-small-en-v1.5", label: "BGE Small" },
  { id: "sentence-transformers/all-MiniLM-L6-v2", label: "MiniLM" },
] as const;

export const defaultComparison: ControlledComparison = {
  embedding_models: [embeddingChoices[0].id, embeddingChoices[1].id],
  chunk_size: { minimum: 350, maximum: 500, step: 150 },
  chunk_overlap: { minimum: 25, maximum: 50, step: 25 },
  chunking: "fixed", retrieval: "dense", reranker: "none", candidate_pool_size: null,
};

const rangeCount = ({ minimum, maximum, step }: ComparisonRange) => Math.floor((maximum - minimum) / step) + 1;

export function comparisonTrialCount(comparison: ControlledComparison) {
  return 2 * rangeCount(comparison.chunk_size) * rangeCount(comparison.chunk_overlap);
}

export function comparisonError(comparison: ControlledComparison, limit: number) {
  if (comparison.embedding_models[0] === comparison.embedding_models[1]) return "Select two different embedding models.";
  const { chunk_size: size, chunk_overlap: overlap, candidate_pool_size: pool } = comparison;
  for (const [range, minimum] of [[size, 100], [overlap, 0]] as const) {
    if (![range.minimum, range.maximum, range.step].every(Number.isInteger) || range.minimum < minimum
      || range.maximum < range.minimum || range.maximum > 2000 || range.step < 1 || range.step > 2000) {
      return "Enter valid minimums, maximums, and steps.";
    }
  }
  if (overlap.minimum + (rangeCount(overlap) - 1) * overlap.step >= Math.floor(size.minimum / 2)) {
    return "Every tested overlap must be less than half the smallest chunk size.";
  }
  if (pool !== null && (!Number.isInteger(pool) || pool < 1 || pool > 200)) return "Enter a candidate pool from 1 to 200.";
  if (comparisonTrialCount(comparison) > limit) return `Narrow the ranges to ${limit} trials or fewer.`;
  return "";
}

export const retrievalLabels: Record<Pipeline["retrieval"], string> = {
  dense: "Dense vector search",
  bm25: "BM25+ keyword search",
  hybrid: "Hybrid search (dense + BM25+)",
};

export function embeddingLabel(config: Pipeline) {
  return config.retrieval === "bm25" ? "None needed for BM25+" : config.embedding_model;
}

export function rerankerLabel(config: Pick<Pipeline, "reranker" | "cross_encoder_model">) {
  if (config.reranker === "cross_encoder") return config.cross_encoder_model ?? "Cross-encoder";
  return config.reranker === "term_coverage" ? "Term coverage" : "None";
}

export function findRerankerPair(trials: Trial[]) {
  for (const reranked of trials) {
    const candidate = reranked.config;
    if (!reranked.metrics || candidate.retrieval !== "hybrid" || candidate.reranker !== "cross_encoder" || candidate.candidate_pool_size == null) continue;

    const original = trials.find(({ config, metrics }) => metrics && config.reranker === "none"
      && config.retrieval === candidate.retrieval && config.chunking === candidate.chunking
      && config.chunk_size === candidate.chunk_size && config.chunk_overlap === candidate.chunk_overlap
      && config.embedding_model === candidate.embedding_model
      && config.candidate_pool_size === candidate.candidate_pool_size);
    if (original?.metrics) return { original, reranked };
  }
  return null;
}

type Evidence = QueryResult["evidence"][number];
const evidenceKey = (span: Evidence) => `${span.document_id}:${span.start_offset}:${span.end_offset}`;

export function compareQuestions(reference: QueryResult[], candidate: QueryResult[]) {
  const byQuestion = new Map(candidate.map((result) => [result.question_id, result]));

  return reference.flatMap((before) => {
    const after = byQuestion.get(before.question_id);
    if (!after) return [];

    const byEvidence = new Map(after.evidence.map((span) => [evidenceKey(span), span]));
    const evidence = before.evidence.flatMap((span) => {
      const match = byEvidence.get(evidenceKey(span));
      return match ? [{ before: span, after: match }] : [];
    });
    const gained = evidence.some(({ before, after }) => (after.rank ?? Infinity) < (before.rank ?? Infinity));
    const lost = evidence.some(({ before, after }) => (after.rank ?? Infinity) > (before.rank ?? Infinity));
    const otherChange = before.evidence.length !== evidence.length || after.evidence.length !== evidence.length
      || evidence.some(({ before, after }) => before.status !== after.status);
    const outcome = gained && lost ? "Mixed" : gained ? "Improved" : lost ? "Regressed" : otherChange ? "Changed" : "Tied";
    return [{ before, after, evidence, outcome }];
  });
}
