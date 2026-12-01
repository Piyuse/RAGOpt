import { useId, useState, type FormEvent } from "react";
import { api, errorMessage } from "./api";
import type { RecommendationResponse } from "./types";

export default function RecommendationPlayground({ experimentId }: { experimentId: string }) {
  const passageId = useId();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<RecommendationResponse | null>(null);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const question = String(form.get("question") ?? "").trim();
    if (!question) {
      setError("Enter a question.");
      return;
    }

    setPending(true);
    setError("");
    setResult(null);
    try {
      setResult(await api<RecommendationResponse>(`/api/experiments/${experimentId}/ask`, {
        question,
        generate_answer: form.has("generate_answer"),
        decompose: form.has("decompose"),
      }));
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setPending(false);
    }
  }

  return <details className="my-4 rounded-lg border border-[var(--border)] p-3">
    <summary className="cursor-pointer font-semibold">Test recommendation</summary>
    <p className="mt-2 muted">Ask a new question using this run’s recommended pipeline and published documents.</p>
    <form className="mt-3 grid gap-3" onSubmit={(event) => void ask(event)}>
      <label>Question<textarea name="question" rows={2} maxLength={500} required /></label>
      <label className="check-line">
        <input type="checkbox" name="generate_answer" defaultChecked />Generate an answer using the configured provider
      </label>
      <label className="check-line">
        <input type="checkbox" name="decompose" />Split compound questions before searching (uses the answer provider)
      </label>
      <button type="submit" disabled={pending}>{pending ? "Asking…" : "Ask question"}</button>
    </form>
    {error && <p role="alert" className="feedback">{error}</p>}
    {result && <div className="mt-4">
      <p className="break-words"><strong>{result.question}</strong></p>
      {result.decomposition_error && <p role="status" className="feedback">{result.decomposition_error}</p>}
      {result.search_queries.length > 1 && <>
        <h3>Searches used</h3>
        <ol className="list-decimal pl-5">
          {result.search_queries.map((query, index) => <li key={query} className="break-words">
            {index === result.search_queries.length - 1 && <span className="muted">Original question · </span>}{query}
          </li>)}
        </ol>
      </>}
      {result.answer && <>
        <h3>Answer</h3>
        <p className="whitespace-pre-wrap break-words">{result.answer.answer}</p>
        {result.answer.citation_numbers.length > 0 && <p className="mt-2">
          Sources {result.answer.citation_numbers.map((rank) => (
            <a key={rank} className="ml-2 underline" href={`#${passageId}-${rank}`}>Passage {rank}</a>
          ))}
        </p>}
        <p className="muted">{result.answer.model} · {result.answer.generation_latency_ms.toFixed(0)} ms</p>
      </>}
      {result.answer_error && result.answer_error !== result.decomposition_error
        && <p role="status" className="feedback">{result.answer_error}</p>}
      <h3>Retrieved passages</h3>
      <p className="muted">{result.passages.length} of up to {result.passage_limit}
        {result.passage_limit > result.top_k && ` · Saved top-K ${result.top_k}`}
        {" · "}Indexing {result.indexing_ms.toFixed(0)} ms · Retrieval {result.retrieval_ms.toFixed(1)} ms</p>
      {result.passages.length ? <ol className="hit-list">{result.passages.map((hit, index) => (
        <li id={`${passageId}-${index + 1}`} key={`${hit.document_id}-${hit.start}`}>
          <strong>Rank {index + 1} · {hit.filename}</strong>
          <p>{hit.text}</p>
          <small className="muted">Characters {hit.start}–{hit.end}</small>
        </li>
      ))}</ol> : <p className="mt-2">This pipeline returned no passages for the question.</p>}
    </div>}
  </details>;
}
