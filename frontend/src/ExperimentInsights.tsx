import { embeddingLabel, findRerankerPair, money, percent, rerankerLabel, retrievalLabels, trialLabel } from "./experimentComparison";
import type { Experiment, Metrics, Pipeline, Trial } from "./types";

const p95 = (metrics: Metrics) => `${metrics.p95_latency_ms.toFixed(1)} ms`;

function decisionText(run: Experiment, baseline: Trial | undefined) {
  const factor = run.decision?.factor;
  const label = run.recommendation ? trialLabel(run.recommendation.trial_number) : "The winner";
  switch (factor) {
    case "accuracy": return `${label} gained the most over the baseline from higher nDCG.`;
    case "latency": return `${label} gained the most over the baseline from lower measured p95 latency.`;
    case "cost": return `${label} gained the most over the baseline from lower estimated compute cost.`;
    case "limits": return `${label} met your limits. The baseline exceeded at least one limit.`;
    case "tie": return `${label} and the baseline had practically equal objective scores.`;
    case "baseline_selected": return "The baseline had the highest eligible score or tied for it.";
    case "baseline_unavailable": return `${label} won among eligible trials. Baseline metrics are unavailable.`;
    default: return baseline?.metrics ? `${label} had the highest eligible score for your selected priority.` : `${label} was selected for this run.`;
  }
}

function qualityTied(baseline: Metrics, candidate: Metrics) {
  return Math.abs(baseline.mean_ndcg_at_k - candidate.mean_ndcg_at_k) <= 1e-9
    && Math.abs(baseline.mean_recall_at_k - candidate.mean_recall_at_k) <= 1e-9
    && Math.abs(baseline.mrr_at_k - candidate.mrr_at_k) <= 1e-9;
}

function settings(config: Pipeline) {
  return [
    retrievalLabels[config.retrieval], embeddingLabel(config),
    `${config.chunking} · ${config.chunk_size} chars · ${config.chunk_overlap} overlap`,
    rerankerLabel(config), config.candidate_pool_size == null ? "Automatic" : String(config.candidate_pool_size),
  ];
}

function Recommendation({ run, baseline }: { run: Experiment; baseline: Trial | undefined }) {
  const best = run.recommendation;
  if (!best) return null;

  const fields = ["Search strategy", "Embedding model", "Chunking", "Reranker", "Candidate pool", "nDCG", "Recall", "MRR", "p95 latency", "Estimated compute cost"];
  const recommended = [...settings(best.config), percent(best.metrics.mean_ndcg_at_k), percent(best.metrics.mean_recall_at_k), percent(best.metrics.mrr_at_k), p95(best.metrics), money(best.metrics.estimated_cost_usd)];
  const baselineSettings = baseline ? settings(baseline.config) : [];
  const baselineMetrics = baseline?.metrics;
  if (baselineMetrics) baselineSettings.push(percent(baselineMetrics.mean_ndcg_at_k), percent(baselineMetrics.mean_recall_at_k), percent(baselineMetrics.mrr_at_k), p95(baselineMetrics), money(baselineMetrics.estimated_cost_usd));

  return <div className="recommendation decision-card">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div><p className="kicker">Recommended configuration</p><strong>{trialLabel(best.trial_number)}</strong></div>
      <a className="button-link secondary" href={`/api/experiments/${run.id}/export`}>Export JSON</a>
    </div>
    <p>{baselineMetrics && best.trial_number !== 0 && qualityTied(baselineMetrics, best.metrics) && "Retrieval quality tied. "}{decisionText(run, baseline)}</p>
    <div className="table-scroll"><table className="decision-table">
      <thead><tr><th scope="col">Setting or metric</th><th scope="col">Baseline</th><th scope="col">Recommended</th></tr></thead>
      <tbody>{fields.map((label, index) => <tr key={label}>
        <th scope="row">{label}</th><td>{baselineSettings[index] ?? "Unavailable"}</td><td>{recommended[index]}</td>
      </tr>)}</tbody>
    </table></div>
    <p className="muted">{best.holdout_question_ids?.length ? <>
      Holdout · {best.holdout_question_ids.length} questions. {best.holdout_metrics
        ? `Recommended nDCG ${percent(best.holdout_metrics.mean_ndcg_at_k)}${best.holdout_baseline_metrics ? ` · Baseline nDCG ${percent(best.holdout_baseline_metrics.mean_ndcg_at_k)}` : ""}.`
        : "Holdout metrics are unavailable."}
    </> : "No holdout was used. These scores come from the tuning questions."}</p>
  </div>;
}

function RerankerCoverage({ run }: { run: Experiment }) {
  const crossEncoder = run.trials.filter((trial) => trial.config.reranker === "cross_encoder");
  const pair = findRerankerPair(run.trials);
  const active = run.status === "queued" || run.status === "running";
  const attempted = crossEncoder.some((trial) => trial.metrics);

  return <section className="reranker-coverage my-4 rounded-lg border p-3">
    <h3 className="!mt-0">Cross-encoder comparison</h3>
    {pair && pair.original.metrics && pair.reranked.metrics ? <>
      <p className="muted">Hybrid search with a shared pool of up to {pair.reranked.config.candidate_pool_size} candidates.</p>
      <div className="table-scroll"><table>
        <thead><tr><th>Trial</th><th>Reranker</th><th>nDCG</th><th>Recall</th><th>p95</th></tr></thead>
        <tbody>{[pair.original, pair.reranked].map((item) => item.metrics && <tr key={item.number}>
          <th scope="row">{trialLabel(item.number)}</th><td>{rerankerLabel(item.config)}</td>
          <td>{percent(item.metrics.mean_ndcg_at_k)}</td><td>{percent(item.metrics.mean_recall_at_k)}</td><td>{p95(item.metrics)}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="muted mt-2">Select these two trials below to see which evidence moved up or down.</p>
    </> : <p className="muted">{attempted
      ? "The cross-encoder ran. This run has no completed hybrid trial with matching settings for comparison."
      : crossEncoder.length
        ? "Cross-encoder trials failed. Open a failed trial to see its error."
        : active
          ? "The cross-encoder has no results yet."
          : "Not tested in this run. Start a new run with a budget of at least 6 using the updated worker."}</p>}
  </section>;
}

export default function ExperimentInsights({ run }: { run: Experiment }) {
  const baseline = run.trials.find((trial) => trial.number === 0);
  return <>
    <Recommendation run={run} baseline={baseline} />
    <RerankerCoverage run={run} />
    {run.options.compute_usd_per_hour == null && <p className="muted mb-2">Compute cost is unestimated. Enter an hourly compute rate in Budget limits and seed for your next run.</p>}
  </>;
}
