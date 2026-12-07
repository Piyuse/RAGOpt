import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "./api";
import ComparisonFields from "./ComparisonFields";
import { comparisonError, comparisonTrialCount, defaultComparison, embeddingLabel, money, percent, rerankerLabel, retrievalLabels } from "./experimentComparison";
import ExperimentInsights from "./ExperimentInsights";
import FinalistAnswers from "./FinalistAnswers";
import QuestionComparison from "./QuestionComparison";
import RecommendationPlayground from "./RecommendationPlayground";
import QueryDetails from "./QueryDetails";
import type { Experiment, ExperimentOptions, ExperimentSummary, TrialDetail, Workspace } from "./types";

const hosted = import.meta.env.VITE_RAGOPT_HOSTED === "1";
const trialLimit = hosted ? 8 : 100;

export default function Experiments({ workspace }: { workspace: Workspace }) {
  const [runs, setRuns] = useState<ExperimentSummary[]>([]);
  const [run, setRun] = useState<Experiment | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [selectedTrial, setSelectedTrial] = useState<{ runId: string; detail: TrialDetail } | null>(null);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [controlled, setControlled] = useState(false);
  const [comparison, setComparison] = useState(defaultComparison);
  const gridError = controlled ? comparisonError(comparison, trialLimit) : "";

  async function refreshRuns() {
    try { setRuns(await api<ExperimentSummary[]>("/api/experiments")); }
    catch (error) { setMessage(errorMessage(error)); }
  }

  useEffect(() => {
    const controller = new AbortController();
    api<ExperimentSummary[]>("/api/experiments", undefined, controller.signal)
      .then(setRuns).catch((error) => { if (!controller.signal.aborted) setMessage(errorMessage(error)); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    const controller = new AbortController();
    let timer: number | undefined;
    async function poll() {
      try {
        const current = await api<Experiment>(`/api/experiments/${selectedId}`, undefined, controller.signal);
        setRun(current);
        setRuns((items) => items.map((item) => item.id === current.id ? current : item));
        if (["queued", "running"].includes(current.status)) timer = window.setTimeout(poll, 1500);
      } catch (error) {
        if (!controller.signal.aborted) setMessage(errorMessage(error));
      }
    }
    void poll();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [selectedId]);

  function selectRun(id: string) {
    if (id === selectedId) return;
    setSelectedTrial(null);
    setRun(null);
    setMessage("");
    setSelectedId(id);
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (gridError) return;
    const form = new FormData(event.currentTarget);
    const optional = (key: string) => form.get(key) === "" ? undefined : Number(form.get(key));
    const options: ExperimentOptions = {
      dataset_version_id: String(form.get("version")),
      trial_budget: controlled ? comparisonTrialCount(comparison) : Number(form.get("budget")),
      comparison: controlled ? comparison : undefined, top_k: Number(form.get("top_k")),
      seed: Number(form.get("seed")), priority: String(form.get("priority")),
      max_latency_ms: optional("latency"), max_cost_usd: optional("cost"),
      compute_usd_per_hour: optional("hourly"),
      holdout_fraction: Number(form.get("holdout")) / 100,
    };
    setPending(true);
    setMessage("");
    try {
      const created = await api<ExperimentSummary>("/api/experiments", options);
      selectRun(created.id);
      await refreshRuns();
    } catch (error) {
      setMessage(errorMessage(error));
      await refreshRuns();
    } finally {
      setPending(false);
    }
  }

  async function openTrial(runId: string, number: number) {
    setMessage("");
    try {
      const detail = await api<TrialDetail>(`/api/experiments/${runId}/trials/${number}`);
      setSelectedTrial({ runId, detail });
    } catch (error) {
      setMessage(errorMessage(error));
    }
  }

  const best = run?.recommendation;
  const trial = selectedTrial && selectedTrial.runId === run?.id ? selectedTrial.detail : null;
  const labeled = workspace.versions.filter((version) => version.question_count > 0);
  const datasetNames = new Map(workspace.datasets.map((dataset) => [dataset.id, dataset.name]));
  const filenameById = new Map(workspace.documents.map((document) => [document.id, document.filename]));
  const versionById = new Map(workspace.versions.map((version) => [version.id, version]));

  return <>
    <header className="page-heading">
      <h1>Experiments</h1><p>Compare pipeline configurations on the same labeled benchmark.</p>
    </header>
    <div className="stats">
      <div><span>Recommended nDCG</span><strong>{best ? percent(best.metrics.mean_ndcg_at_k) : "—"}</strong></div>
      <div><span>Recall at K</span><strong>{best ? percent(best.metrics.mean_recall_at_k) : "—"}</strong></div>
      <div><span>p95 query latency</span><strong>{best ? `${best.metrics.p95_latency_ms.toFixed(1)} ms` : "—"}</strong></div>
      <div><span>Estimated run cost</span><strong>{best ? money(best.metrics.estimated_cost_usd) : "—"}</strong></div>
    </div>
    <div className="experiment-grid">
      <aside className="panel">
        <h2>New experiment</h2>
        <form className="grid gap-3" onSubmit={(event) => void create(event)}>
          <label>Dataset version<select name="version" required defaultValue="">
            <option value="" disabled>Select a labeled version</option>
            {labeled.map((version) => <option value={version.id} key={version.id}>
              {datasetNames.get(version.dataset_id) ?? "Dataset"} · {version.question_count} questions · {version.id.slice(0, 8)}
            </option>)}
          </select></label>
          {!labeled.length && <p className="muted">Publish a dataset version with questions to start.</p>}
          <label>Experiment mode<select value={controlled ? "controlled" : "automatic"}
            onChange={(event) => setControlled(event.target.value === "controlled")}>
            <option value="automatic">Automatic optimization</option>
            <option value="controlled">Controlled comparison</option>
          </select></label>
          {controlled && <ComparisonFields comparison={comparison} update={setComparison} limit={trialLimit} />}
          <div className="grid grid-cols-2 gap-3">
            {!controlled && <label>Trial budget<input type="number" name="budget" defaultValue={hosted ? 6 : 12}
              min={1} max={trialLimit} required /></label>}
            <label>Results per query<input type="number" name="top_k" defaultValue={3} min={1} max={20} required /></label>
          </div>
          <label>Priority<select name="priority" defaultValue="balanced">
            <option value="balanced">Balanced</option><option value="accuracy">Accuracy</option>
            <option value="latency">Lower latency</option><option value="cost">Lower cost</option>
          </select></label>
          <details>
            <summary>Budget limits and seed</summary>
            <div className="mt-3 grid gap-3">
              <label>Max p95 latency (ms)<input name="latency" type="number" min="0.1" step="any" /></label>
              <label>Max run cost (USD)<input name="cost" type="number" min="0" step="any" /></label>
              <label>Compute cost (USD per hour)<input name="hourly" type="number" min="0" step="any" /></label>
              <label>Holdout questions (%)<input name="holdout" type="number" min={0} max={50} defaultValue={0} required /></label>
              <label>Seed<input name="seed" type="number" min={0} max={4294967295} defaultValue={42} required /></label>
            </div>
          </details>
          <button disabled={!labeled.length || pending || Boolean(gridError)}>
            {pending ? "Submitting…" : controlled ? "Run comparison" : "Run optimization"}
          </button>
        </form>
        <p role="status" className="feedback">{message}</p>
        <h2 className="mt-6">Recent runs</h2>
        {!runs.length && <p className="muted">No experiments yet.</p>}
        <ul className="run-list">
          {runs.map((item) => {
            const version = versionById.get(item.dataset_version_id);
            return <li key={item.id}><button className="secondary" aria-pressed={item.id === selectedId} onClick={() => selectRun(item.id)}>
              <span>{(version && datasetNames.get(version.dataset_id)) ?? item.id.slice(0, 8)}</span>
              <span className={`status ${item.status}`}>{item.status}</span>
            </button></li>;
          })}
        </ul>
      </aside>

      <div className="grid content-start gap-5">
        <section className="panel">
          <div className="panel-heading"><h2>Trial comparison</h2>
            {run && <span className={`status ${run.status}`}>{run.status}</span>}
          </div>
          {!run && <div className="empty"><strong>Open a run to compare its trials.</strong><p>Run an experiment or select one from Recent runs.</p></div>}
          {run && <>
            <div className="progress-row"><progress max={run.options.trial_budget} value={run.trials.length} aria-label="Trials completed" />
              <span>{run.trials.length} / {run.options.trial_budget} trials</span></div>
            {run.error && <p role="status" className="feedback">{run.error}</p>}
            <ExperimentInsights run={run} onOpenTrial={(number) => void openTrial(run.id, number)} />
            {run.status === "completed" && run.recommendation && <FinalistAnswers key={run.id} run={run} />}
            {run.recommendation && <RecommendationPlayground key={run.id} experimentId={run.id} />}
            {!run.options.comparison && run.trials.length > 0 && <div className="table-scroll"><table>
              <thead><tr><th>Trial</th><th>Pipeline</th><th>nDCG</th><th>Recall</th><th>MRR</th><th>p95</th><th>Cost</th></tr></thead>
              <tbody>{run.trials.map((item) => <tr key={item.number}>
                <td><button className="text-button" onClick={() => void openTrial(run.id, item.number)}>
                  {item.number === 0 ? "Baseline" : `Trial ${item.number}`}
                </button></td>
                <td><strong>{retrievalLabels[item.config.retrieval]}</strong><small>{item.config.chunking} · {item.config.chunk_size} chars</small>
                  <small>{item.config.reranker === "cross_encoder" ? "Cross-encoder" : rerankerLabel(item.config)}</small></td>
                {item.metrics ? <>
                  <td><span className="metric-bar"><span style={{ width: percent(item.metrics.mean_ndcg_at_k) }} /></span>{percent(item.metrics.mean_ndcg_at_k)}</td>
                  <td>{percent(item.metrics.mean_recall_at_k)}</td><td>{percent(item.metrics.mrr_at_k)}</td>
                  <td>{item.metrics.p95_latency_ms.toFixed(1)} ms</td><td>{money(item.metrics.estimated_cost_usd)}</td>
                </> : <td colSpan={5}>{item.error ?? "No metrics"}</td>}
              </tr>)}</tbody>
            </table></div>}
          </>}
        </section>
        {run && run.trials.some((item) => item.metrics) && <QuestionComparison key={run.id} run={run} />}
        {run && trial && <section className="panel">
          <div className="panel-heading"><h2>Trial {trial.number} · query details</h2>
            <button className="secondary" onClick={() => setSelectedTrial(null)}>Close</button></div>
          <p className="muted">{embeddingLabel(trial.config)} · Reranker {rerankerLabel(trial.config)} · {trial.config.chunk_overlap} char overlap
            {trial.config.candidate_pool_size != null && ` · Candidate pool ${trial.config.candidate_pool_size}`}</p>
          {trial.error && <p className="feedback">{trial.error}</p>}
          {trial.result?.results.map((result) => <QueryDetails key={`${run.id}-${trial.number}-${result.question_id}`}
            result={result} names={filenameById} run={run} trial={trial} />)}
        </section>}
      </div>
    </div>
  </>;
}
