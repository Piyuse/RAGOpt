import { useEffect, useState, type FormEvent } from "react";
import { api, errorMessage } from "./api";
import { embeddingLabel, money, percent, rerankerLabel, retrievalLabels, trialLabel } from "./experimentComparison";
import type { Experiment, Generation, Hit, Trial } from "./types";

type BatchPlan = {
  candidates: Trial[]; default_trials: number[]; holdout_count: number; model: string; answer_limit: number | null;
};

type BatchSummary = {
  id: string; model: string; trial_numbers: number[]; question_ids: string[]; status: string;
  error: string | null; created_at: string;
};

type AnswerResult = {
  score: Generation; passages: Hit[]; retrieval_ms: number; indexing_ms: number; unsupported: boolean;
};

type BatchItem = {
  trial_number: number; question_id: string; question: string; reference_answer: string | null;
  result: AnswerResult | null; error: string | null;
};

type BatchDetail = BatchSummary & { items: BatchItem[] };

const active = (status?: string) => status === "queued" || status === "running";
const milliseconds = (value: number) => `${value.toFixed(1)} ms`;
const p95 = (values: number[]) => values.sort((a, b) => a - b)[Math.ceil(values.length * 0.95) - 1];

function metrics(items: BatchItem[]) {
  const results = items.flatMap((item) => item.result ? [item.result] : []);
  const count = results.length;
  const failed = items.filter((item) => item.error).length;
  const coverage = `${count}/${items.length} graded${failed ? ` · ${failed} failed` : ""}`;
  if (!count) return [coverage, ...Array<string>(6).fill("—")];
  const mean = (getValue: (result: AnswerResult) => number) => results.reduce((sum, item) => sum + getValue(item), 0) / count;
  const estimates = results.map(({ score }) => score.estimated_generation_cost_usd);
  const priced = estimates.every((value) => value !== null);
  return [
    coverage,
    percent(mean(({ score }) => score.token_f1 ?? 0)),
    percent(mean(({ score }) => score.citation_accuracy ?? 0)),
    `${results.filter((result) => result.unsupported).length}/${count}`,
    milliseconds(p95(results.map(({ retrieval_ms }) => retrieval_ms))),
    milliseconds(p95(results.map(({ score }) => score.generation_latency_ms))),
    priced ? money(estimates.reduce<number>((sum, value) => sum + (value ?? 0), 0)) : "Unestimated",
  ];
}

function AnswerDetail({ item }: { item: BatchItem }) {
  const { result, error } = item;
  if (!result) return <p className="muted">{error ?? "Pending"}</p>;
  const { score } = result;
  return <>
    <p className="whitespace-pre-wrap break-words">{score.answer}</p>
    <p className="muted">
      Token F1 {percent(score.token_f1 ?? 0)} · Citation accuracy {percent(score.citation_accuracy ?? 0)}
      {result.unsupported && " · Unsupported"}
    </p>
    <p className="muted">
      Retrieval {milliseconds(result.retrieval_ms)} · Generation {milliseconds(score.generation_latency_ms)}
      {" · "}Index build {milliseconds(result.indexing_ms)} · Generation cost {money(score.estimated_generation_cost_usd)}
    </p>
    {score.flags.length > 0 && <p className="muted">{score.flags.map((flag) => flag.replaceAll("_", " ")).join(" · ")}</p>}
    {result.passages.length > 0 && <details className="mt-2">
      <summary className="cursor-pointer">Retrieved passages and citations</summary>
      <ol className="hit-list">
        {result.passages.map((passage) => {
          const cited = score.citations.some((citation) => citation.document_id === passage.document_id &&
            citation.start_offset === passage.start && citation.end_offset === passage.end);
          return <li key={`${passage.document_id}-${passage.start}-${passage.end}`}>
            <strong>{passage.filename}{cited && " · Cited"}</strong>
            <p className="whitespace-pre-wrap break-words">{passage.text}</p>
            <small className="muted">Characters {passage.start}–{passage.end}</small>
          </li>;
        })}
      </ol>
    </details>}
  </>;
}

function BatchResults({ batch, controlled }: { batch: BatchDetail; controlled: boolean }) {
  const completed = batch.items.filter((item) => item.result || item.error).length;
  const label = (number: number) => trialLabel(number, controlled);
  const metricLabels = ["Coverage", "Mean token F1", "Mean citation accuracy", "Unsupported", "Retrieval p95", "Generation p95", "Estimated generation cost"];
  const columns = batch.trial_numbers.map((number) => ({
    number, values: metrics(batch.items.filter((item) => item.trial_number === number)),
  }));
  return <div className="mt-3 grid gap-3">
    <p role="status">{batch.status} · {completed}/{batch.items.length} processed · {batch.model}</p>
    {batch.error && <p className="feedback" role="alert">{batch.error}</p>}
    <div className="overflow-x-auto">
      <table aria-label="Finalist answer comparison">
        <thead><tr><th scope="col">Metric</th>{batch.trial_numbers.map((number) => <th scope="col" key={number}>{label(number)}</th>)}</tr></thead>
        <tbody>
          {metricLabels.map((metric, index) => <tr key={metric}>
            <th scope="row">{metric}</th>
            {columns.map(({ number, values }) => <td key={number}>{values[index]}</td>)}
          </tr>)}
        </tbody>
      </table>
    </div>
    <p className="muted">
      Token F1 measures word overlap with the reference. Citation accuracy is the share of citations that contain a labeled evidence span.
      Answers without citations count as zero.
      Latency and estimated generation cost cover graded answers. Index build time is shown separately.
    </p>
    {batch.question_ids.map((id) => {
      const items = batch.items.filter((item) => item.question_id === id);
      const question = items[0];
      if (!question) return null;
      return <details key={id} className="rounded-lg border border-[var(--border)] p-3">
        <summary className="cursor-pointer font-semibold break-words">{question.question}</summary>
        <p className="mt-2 whitespace-pre-wrap break-words"><strong>Reference answer</strong> · {question.reference_answer}</p>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          {items.map((item) => <section className="min-w-0" key={item.trial_number}>
            <h4 className="font-semibold">{label(item.trial_number)}</h4>
            <AnswerDetail item={item} />
          </section>)}
        </div>
      </details>;
    })}
  </div>;
}

export default function FinalistAnswers({ run }: { run: Experiment }) {
  const path = `/api/experiments/${run.id}/answer-batches`;
  const [plan, setPlan] = useState<BatchPlan | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [history, setHistory] = useState<BatchSummary[]>([]);
  const [batchId, setBatchId] = useState("");
  const [report, setReport] = useState<BatchDetail | null>(null);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [starting, setStarting] = useState(false);
  const batch = report?.id === batchId ? report : null;
  const controlled = Boolean(run.options.comparison);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      api<BatchPlan>(`${path}/plan`, undefined, controller.signal),
      api<BatchSummary[]>(path, undefined, controller.signal),
    ]).then(([nextPlan, entries]) => {
      setPlan(nextPlan);
      setSelected(nextPlan.default_trials);
      setHistory(entries);
      setBatchId(entries[0]?.id ?? "");
    }).catch((failure) => { if (!controller.signal.aborted) setError(errorMessage(failure)); });
    return () => controller.abort();
  }, [path]);

  useEffect(() => {
    if (!batchId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const value = await api<BatchDetail>(`${path}/${batchId}`, undefined, controller.signal);
        if (controller.signal.aborted) return;
        setReport(value);
        setPollError("");
        setHistory((entries) => entries.map((entry) => entry.id === value.id ? value : entry));
        if (active(value.status)) timer = setTimeout(() => void refresh(), 2500);
      } catch (failure) {
        if (controller.signal.aborted) return;
        setPollError(errorMessage(failure));
        timer = setTimeout(() => void refresh(), 5000);
      }
    };
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [batchId, path]);

  const count = selected.length * (plan?.holdout_count ?? 0);
  const overLimit = plan?.answer_limit != null && count > plan.answer_limit;
  const busy = starting || history.some((entry) => active(entry.status));

  async function start(event: FormEvent) {
    event.preventDefault();
    setError("");
    setStarting(true);
    try {
      const entry = await api<BatchSummary>(path, { trial_numbers: selected });
      setHistory((entries) => [entry, ...entries]);
      setBatchId(entry.id);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setStarting(false);
    }
  }

  return <details className="my-4 rounded-lg border border-[var(--border)] p-3">
    <summary className="cursor-pointer font-semibold">Evaluate finalist answers</summary>
    {!plan && !error && <p className="muted">Loading finalist options…</p>}
    {plan && (plan.holdout_count === 0
      ? <p className="mt-2 muted">Run a new experiment with a holdout split to compare finalist answers.</p>
      : plan.candidates.length < 2
        ? <p className="mt-2 muted">At least two completed finalist trials are needed.</p>
        : <form className="mt-2 grid gap-2" onSubmit={(event) => void start(event)}>
          <fieldset className="grid gap-2" disabled={busy}>
            <legend className="font-semibold">Select two or three trials</legend>
            {plan.candidates.map((trial) => <label className="check-line" key={trial.number}>
              <input type="checkbox" checked={selected.includes(trial.number)}
                disabled={selected.length === 3 && !selected.includes(trial.number)}
                onChange={(event) => {
                  const checked = event.target.checked;
                  setSelected((numbers) => checked ? [...numbers, trial.number] : numbers.filter((number) => number !== trial.number));
                }} />
              <span>{trialLabel(trial.number, controlled)} · {retrievalLabels[trial.config.retrieval]} · {embeddingLabel(trial.config)}
                {" · "}{trial.config.chunk_size} chars · {trial.config.chunk_overlap} overlap · {rerankerLabel(trial.config)}</span>
            </label>)}
          </fieldset>
          <p className="muted">{count} answer evaluations across {plan.holdout_count} held-out questions · {plan.model}</p>
          {overLimit && <p className="feedback">The hosted limit is {plan.answer_limit} answer evaluations per batch.</p>}
          <button type="submit" className="w-fit" disabled={busy || selected.length < 2 || overLimit}>Run answer evaluation</button>
        </form>)}
    {error && <p className="feedback" role="alert">{error}</p>}
    {history.length > 0 && <label className="mt-3 grid gap-1">
      <span>Saved answer batches</span>
      <select value={batchId} disabled={busy} onChange={(event) => setBatchId(event.target.value)}>
        {history.map((entry) => <option key={entry.id} value={entry.id}>
          {new Date(entry.created_at).toLocaleString()} · {entry.trial_numbers.map((number) => trialLabel(number, controlled)).join(", ")} · {entry.status}
        </option>)}
      </select>
    </label>}
    {pollError && <p role="status" className="feedback">{pollError} Retrying the batch status request.</p>}
    {batch && <BatchResults batch={batch} controlled={controlled} />}
  </details>;
}
