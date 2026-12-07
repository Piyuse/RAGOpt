export type DocumentItem = { id: string; filename: string };
export type Dataset = { id: string; name: string; document_ids: string[] };
export type Version = { id: string; dataset_id: string; fingerprint: string; question_count: number };
export type Workspace = { documents: DocumentItem[]; datasets: Dataset[]; versions: Version[] };
export type Pipeline = {
  chunking: string; chunk_size: number; chunk_overlap: number; embedding_model: string;
  retrieval: "dense" | "bm25" | "hybrid"; reranker: string;
  cross_encoder_model?: string; candidate_pool_size?: number | null;
};
export type Metrics = {
  mean_recall_at_k: number; mrr_at_k: number; mean_ndcg_at_k: number;
  p95_latency_ms: number; indexing_ms: number; estimated_cost_usd: number | null;
};
export type ComparisonRange = { minimum: number; maximum: number; step: number };
export type ControlledComparison = {
  embedding_models: [string, string]; chunk_size: ComparisonRange; chunk_overlap: ComparisonRange;
  chunking: "fixed" | "paragraph"; retrieval: "dense" | "hybrid";
  reranker: "none" | "term_coverage" | "cross_encoder"; candidate_pool_size: number | null;
};
export type ExperimentOptions = {
  dataset_version_id: string; trial_budget: number; top_k: number; seed: number;
  priority: string; max_latency_ms?: number; max_cost_usd?: number; compute_usd_per_hour?: number;
  holdout_fraction?: number;
  comparison?: ControlledComparison | null;
};
export type ExperimentSummary = {
  id: string; dataset_version_id: string; status: string; created_at: string; error: string | null;
  options: ExperimentOptions;
};
export type Trial = { number: number; config: Pipeline; metrics: Metrics | null; error: string | null };
export type Experiment = ExperimentSummary & {
  trials: Trial[];
  decision?: { factor: "accuracy" | "latency" | "cost" | "limits" | "tie" | "baseline_selected" | "baseline_unavailable" } | null;
  recommendation: {
    trial_number: number; config: Pipeline; metrics: Metrics; holdout_question_ids: string[];
    holdout_metrics: Metrics | null; holdout_baseline_metrics: Metrics | null;
    comparison_trial_number?: number | null;
  } | null;
};
export type Hit = { document_id: string; filename: string; text: string; start: number; end: number; score: number };
export type RecommendationResponse = {
  question: string; top_k: number; passage_limit: number; search_queries: string[];
  decomposition_error: string | null; indexing_ms: number; retrieval_ms: number; passages: Hit[];
  answer: { answer: string; citation_numbers: number[]; model: string; generation_latency_ms: number } | null;
  answer_error: string | null;
};
export type QueryResult = {
  question_id: string; question: string; recall_at_k: number; ndcg_at_k: number;
  reciprocal_rank: number; first_relevant_rank: number | null; latency_ms: number;
  evidence: { document_id: string; start_offset: number; end_offset: number; rank: number | null; status: string; text: string | null }[];
  hits: Hit[];
};
export type TrialDetail = Trial & { result: (Metrics & { results: QueryResult[] }) | null };
export type Generation = {
  answer: string; reference_answer: string | null; model: string; token_f1: number | null; ragas_factual_correctness: number | null;
  citation_accuracy: number | null; generation_latency_ms: number; estimated_generation_cost_usd: number | null;
  flags: string[];
  citations: { document_id: string; start_offset: number; end_offset: number }[];
};
