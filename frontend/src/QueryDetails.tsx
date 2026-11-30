import { useState } from "react";
import { api, errorMessage } from "./api";
import type { Experiment, Generation, QueryResult, TrialDetail } from "./types";

const percent = (value: number | null) => value === null ? "—" : `${(value * 100).toFixed(1)}%`;

export default function QueryDetails({ result, names, run, trial }: {
  result: QueryResult; names: Map<string, string>; run: Experiment; trial: TrialDetail;
}) {
  const [generated, setGenerated] = useState<Generation | null>(null);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const [ragas, setRagas] = useState(false);

  async function generate() {
    setPending(true);
    setGenerated(null);
    setMessage("");
    try {
      setGenerated(await api<Generation>(
        `/api/experiments/${run.id}/trials/${trial.number}/answer`,
        { question_id: result.question_id, use_ragas: ragas },
      ));
    } catch (error) { setMessage(errorMessage(error)); }
    finally { setPending(false); }
  }

  return <details className="query">
    <summary>{result.question} <span className="muted">· {percent(result.recall_at_k)} recall</span></summary>
    <p className="muted">First relevant rank {result.first_relevant_rank ?? "—"} · {result.latency_ms.toFixed(1)} ms</p>
    <h3>Labeled evidence</h3>
    <ul className="version-list">{result.evidence.map((span) => (
      <li key={`${span.document_id}-${span.start_offset}-${span.end_offset}`}>
        <strong>{span.status.replaceAll("_", " ")}</strong> · {names.get(span.document_id) ?? span.document_id.slice(0, 8)}
        {" · chars "}{span.start_offset}–{span.end_offset}{span.rank ? ` · rank ${span.rank}` : ""}
        {span.text && <p className="mt-1 whitespace-pre-wrap">{span.text}</p>}
      </li>
    ))}</ul>
    <h3>Returned passages</h3>
    <ol className="hit-list">{result.hits.map((hit) => <li key={`${hit.document_id}-${hit.start}`}>
      <strong>{hit.filename}</strong><p>{hit.text}</p>
    </li>)}</ol>
    <div className="mt-4 flex flex-wrap items-center gap-4">
      <button className="secondary" disabled={pending} onClick={() => void generate()}>{pending ? "Generating…" : "Generate and score answer"}</button>
      <label className="check-line"><input type="checkbox" checked={ragas} onChange={(event) => setRagas(event.target.checked)} />Use Ragas judge</label>
    </div>
    <p role="status" className="feedback">{message}</p>
    {generated && <div className="evidence-form">
      <div className="grid gap-3 md:grid-cols-2">
        <div>
          <h3>Reference answer</h3>
          <p className="whitespace-pre-wrap break-words">{generated.reference_answer}</p>
        </div>
        <div>
          <h3>Generated answer</h3>
          <p className="whitespace-pre-wrap break-words">{generated.answer}</p>
        </div>
      </div>
      <small>{generated.model} · Token F1 (word overlap) {percent(generated.token_f1)} · Ragas factual correctness {percent(generated.ragas_factual_correctness)} · Citation accuracy {percent(generated.citation_accuracy)} · {generated.generation_latency_ms.toFixed(0)} ms
        {generated.estimated_generation_cost_usd !== null && ` · $${generated.estimated_generation_cost_usd.toFixed(6)}`}</small>
      {!!generated.flags.length && <p>{generated.flags.map((flag) => flag.replaceAll("_", " ")).join(" · ")}</p>}
      {!!generated.citations.length && <ul className="version-list">{generated.citations.map((citation) => (
        <li key={`${citation.document_id}-${citation.start_offset}-${citation.end_offset}`}>
          {names.get(citation.document_id) ?? citation.document_id.slice(0, 8)} · characters {citation.start_offset}–{citation.end_offset}
        </li>
      ))}</ul>}
    </div>}
  </details>;
}
