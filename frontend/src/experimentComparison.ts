import type { Pipeline, QueryResult, Trial } from "./types";

export const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
export const money = (value: number | null) => value === null ? "Unestimated" : `$${value.toFixed(6)}`;
export const trialLabel = (number: number) => number === 0 ? "Baseline" : `Trial ${number}`;

export const retrievalLabels: Record<Pipeline["retrieval"], string> = {
  dense: "Dense vector search",
  bm25: "BM25+ keyword search",
  hybrid: "Hybrid search (dense + BM25+)",
};

export function embeddingLabel(config: Pipeline) {
  return config.retrieval === "bm25" ? "None needed for BM25+" : config.embedding_model;
}

export function rerankerLabel(config: Pipeline) {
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
