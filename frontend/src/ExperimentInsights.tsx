import { embeddingLabel, findRerankerPair, money, percent, rerankerLabel, retrievalLabels, trialLabel } from "./experimentComparison";
import type { Experiment, Metrics, Pipeline, Trial } from "./types";

const p95 = (metrics: Metrics) => `${metrics.p95_latency_ms.toFixed(1)} ms`;

function decisionText(run: Experiment, baseline: Trial | undefined) {
  const factor = run.decision?.factor;
  const controlled = Boolean(run.options.comparison);
  const reference = controlled ? "the paired model" : "the baseline";
  const label = run.recommendation ? trialLabel(run.recommendation.trial_number, controlled) : "The winner";
  switch (factor) {
    case "accuracy": return `${label} gained the most over ${reference} from higher nDCG.`;
    case "latency": return `${label} gained the most over ${reference} from lower measured p95 latency.`;
    case "cost": return `${label} gained the most over ${reference} from lower estimated compute cost.`;
    case "limits": return `${label} was eligible. Its comparison trial exceeded at least one of your limits.`;
    case "tie": return `${label} and ${reference} had practically equal objective scores.`;
    case "baseline_selected": return "The baseline had the highest eligible score or tied for it.";
    case "baseline_unavailable": return `${label} won among eligible trials. Metrics for ${reference} are unavailable.`;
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
  const controlled = Boolean(run.options.comparison);
  const referenceLabel = controlled ? "Paired model" : "Baseline";

  const fields = ["Search strategy", "Embedding model", "Chunking", "Reranker", "Candidate pool", "nDCG", "Recall", "MRR", "p95 latency", "Estimated compute cost"];
  const recommended = [...settings(best.config), percent(best.metrics.mean_ndcg_at_k), percent(best.metrics.mean_recall_at_k), percent(best.metrics.mrr_at_k), p95(best.metrics), money(best.metrics.estimated_cost_usd)];
  const baselineSettings = baseline ? settings(baseline.config) : [];
  const baselineMetrics = baseline?.metrics;
  if (baselineMetrics) baselineSettings.push(percent(baselineMetrics.mean_ndcg_at_k), percent(baselineMetrics.mean_recall_at_k), percent(baselineMetrics.mrr_at_k), p95(baselineMetrics), money(baselineMetrics.estimated_cost_usd));

  return <div className="recommendation decision-card">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div><p className="kicker">Recommended configuration</p><strong>{trialLabel(best.trial_number, controlled)}</strong></div>
      <a className="button-link secondary" href={`/api/experiments/${run.id}/export`}>Export JSON</a>
    </div>
    <p>{baselineMetrics && (controlled || best.trial_number !== 0) && qualityTied(baselineMetrics, best.metrics) && "Retrieval quality tied. "}{decisionText(run, baseline)}</p>
    <div className="table-scroll"><table className="decision-table">
      <thead><tr><th scope="col">Setting or metric</th><th scope="col">{referenceLabel}</th><th scope="col">Recommended</th></tr></thead>
      <tbody>{fields.map((label, index) => <tr key={label}>
        <th scope="row">{label}</th><td>{baselineSettings[index] ?? "Unavailable"}</td><td>{recommended[index]}</td>
      </tr>)}</tbody>
    </table></div>
    <p className="muted">{best.holdout_question_ids?.length ? <>
      Holdout · {best.holdout_question_ids.length} questions. {best.holdout_metrics
        ? `Recommended nDCG ${percent(best.holdout_metrics.mean_ndcg_at_k)}${best.holdout_baseline_metrics ? ` · ${referenceLabel} nDCG ${percent(best.holdout_baseline_metrics.mean_ndcg_at_k)}` : ""}.`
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

function ComparisonTrialCell({ trial, onOpenTrial }: { trial?: Trial; onOpenTrial: (number: number) => void }) {
  if (!trial) return <td>Pending</td>;
  const metrics = trial.metrics;
  return <td>
    <button type="button" className="text-button" onClick={() => onOpenTrial(trial.number)}>{trialLabel(trial.number, true)}</button>
    {metrics ? <dl>
      <div><dt className="inline">nDCG </dt><dd className="inline">{percent(metrics.mean_ndcg_at_k)}</dd></div>
      <div><dt className="inline">Recall </dt><dd className="inline">{percent(metrics.mean_recall_at_k)}</dd></div>
      <div><dt className="inline">MRR </dt><dd className="inline">{percent(metrics.mrr_at_k)}</dd></div>
      <div><dt className="inline">p95 </dt><dd className="inline">{p95(metrics)}</dd></div>
      <div><dt className="inline">Cost </dt><dd className="inline">{money(metrics.estimated_cost_usd)}</dd></div>
    </dl> : <p>{trial.error ?? "No metrics"}</p>}
  </td>;
}

function MatchedTrials({ run, onOpenTrial }: { run: Experiment; onOpenTrial: (number: number) => void }) {
  const comparison = run.options.comparison;
  if (!comparison) return null;
  const byNumber = new Map(run.trials.map((trial) => [trial.number, trial]));
  const pairStarts = Array.from({ length: Math.ceil(run.trials.length / 2) }, (_, index) => 2 * index);
  return <section className="my-4">
    <h3>Matched embedding comparisons</h3>
    <p className="muted">{retrievalLabels[comparison.retrieval]} · {comparison.chunking} chunking · {
      rerankerLabel(comparison)} · Candidate pool {comparison.candidate_pool_size ?? "automatic"}</p>
    {!pairStarts.length ? <p role="status" className="muted">Waiting for the first trial.</p> :
      <div className="table-scroll"><table>
        <thead><tr><th scope="col">Chunk settings</th>{comparison.embedding_models.map((model) =>
          <th scope="col" key={model}>{model}</th>)}</tr></thead>
        <tbody>{pairStarts.map((first) => {
          const left = byNumber.get(first);
          const right = byNumber.get(first + 1);
          const config = (left ?? right)?.config;
          if (!config) return null;
          return <tr key={first}>
            <th scope="row">{config.chunk_size} chars · {config.chunk_overlap} overlap
              {(!left?.metrics || !right?.metrics) && <small>Incomplete pair</small>}</th>
            <ComparisonTrialCell trial={left} onOpenTrial={onOpenTrial} />
            <ComparisonTrialCell trial={right} onOpenTrial={onOpenTrial} />
          </tr>;
        })}</tbody>
      </table></div>}
  </section>;
}

export default function ExperimentInsights({ run, onOpenTrial }: { run: Experiment; onOpenTrial: (number: number) => void }) {
  const referenceNumber = run.recommendation?.comparison_trial_number ?? 0;
  const baseline = run.trials.find((trial) => trial.number === referenceNumber);
  return <>
    <Recommendation run={run} baseline={baseline} />
    {run.options.comparison ? <MatchedTrials run={run} onOpenTrial={onOpenTrial} /> : <RerankerCoverage run={run} />}
    {run.options.compute_usd_per_hour == null && <p className="muted mb-2">Compute cost is unestimated. Enter an hourly compute rate in Budget limits and seed for your next run.</p>}
  </>;
}
