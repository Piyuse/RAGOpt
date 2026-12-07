import { useEffect, useState } from "react";
import { api, errorMessage } from "./api";
import { compareQuestions, pairedTrial, percent, trialLabel } from "./experimentComparison";
import type { Experiment, QueryResult, TrialDetail } from "./types";

export default function QuestionComparison({ run }: { run: Experiment }) {
  const [referenceId, setReferenceId] = useState<number>();
  const [candidateId, setCandidateId] = useState<number>();
  const controlled = Boolean(run.options.comparison);
  const completed = run.trials.filter((trial) => trial.metrics);
  const completedNumbers = new Set(completed.map((trial) => trial.number));
  const references = controlled ? completed.filter((trial) => completedNumbers.has(pairedTrial(trial.number))) : completed;
  const pairedReference = references.find((trial) => trial.number === run.recommendation?.comparison_trial_number);
  const reference = references.find((trial) => trial.number === referenceId) ?? pairedReference ?? references[0];
  const candidates = completed.filter((trial) => reference && trial.number !== reference.number
    && (!controlled || trial.number === pairedTrial(reference.number)));
  const candidate = candidates.find((trial) => trial.number === candidateId)
    ?? candidates.find((trial) => trial.number === run.recommendation?.trial_number) ?? candidates[0];

  return <section className="panel">
    <h2>Question-by-question comparison</h2>
    {reference && candidate ? <>
      <div className="mb-3 grid gap-3 sm:grid-cols-2">
        <label>Reference trial<select value={reference.number} onChange={(event) => setReferenceId(Number(event.target.value))}>
          {references.map((item) => <option key={item.number} value={item.number}>{trialLabel(item.number, controlled)}</option>)}
        </select></label>
        <label>Candidate trial<select value={candidate.number} onChange={(event) => setCandidateId(Number(event.target.value))}>
          {candidates.map((item) => (
            <option key={item.number} value={item.number}>{trialLabel(item.number, controlled)}{item.number === run.recommendation?.trial_number ? " (recommended)" : ""}</option>
          ))}
        </select></label>
      </div>
      <ComparisonResults key={`${run.id}-${reference.number}-${candidate.number}`} runId={run.id}
        reference={reference.number} candidate={candidate.number} controlled={controlled} />
    </> : <p className="muted">{controlled ? "Complete both trials in a pair to compare their evidence ranks."
      : "Complete two trials to compare their evidence ranks."}</p>}
  </section>;
}

type Evidence = QueryResult["evidence"][number];

function evidenceRank(span: Evidence) {
  if (span.rank !== null) return `Rank ${span.rank}${span.status === "ranked_below_k" ? " (below K)" : ""}`;
  return span.status === "not_covered_by_chunks" ? "Split or absent from chunks" : "Missed";
}

function ComparisonResults({ runId, reference, candidate, controlled }: {
  runId: string; reference: number; candidate: number; controlled: boolean;
}) {
  const [data, setData] = useState<[TrialDetail, TrialDetail]>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const load = (number: number) => api<TrialDetail>(`/api/experiments/${runId}/trials/${number}`, undefined, controller.signal);
    Promise.all([load(reference), load(candidate)]).then(setData).catch((problem) => {
      if (!controller.signal.aborted) setError(errorMessage(problem));
    });
    return () => controller.abort();
  }, [runId, reference, candidate]);

  if (error) return <p role="alert" className="feedback">{error}</p>;
  if (!data) return <p role="status" className="muted">Loading trial results…</p>;
  const [before, after] = data;
  const rows = compareQuestions(before.result?.results ?? [], after.result?.results ?? []);
  if (!rows.length) return <p className="muted">These trials have no questions in common.</p>;
  const changes = rows.filter((item) => item.outcome !== "Tied").length;

  return <>
    <p className="muted mb-2">{changes === 0 ? `Evidence ranks tied on all ${rows.length} shared trial questions.` : `${changes} of ${rows.length} shared trial questions changed.`}</p>
    <div className="table-scroll"><table>
      <thead><tr><th>Question</th><th>{trialLabel(reference, controlled)} recall</th><th>{trialLabel(candidate, controlled)} recall</th><th>Evidence</th></tr></thead>
      <tbody>{rows.map(({ before, after, evidence, outcome }) => <tr key={before.question_id}>
        <td className="question-cell">
          <details>
            <summary>{before.question}</summary>
            <ul className="mt-2 grid gap-2">
              {evidence.map(({ before, after }) => <li key={`${before.document_id}:${before.start_offset}:${before.end_offset}`}>
                <strong>{evidenceRank(before)} → {evidenceRank(after)}</strong>
                {before.text && <p className="whitespace-pre-wrap break-words">{before.text}</p>}
              </li>)}
            </ul>
          </details>
        </td>
        <td>{percent(before.recall_at_k)}</td><td>{percent(after.recall_at_k)}</td>
        <td><span className={`status ${outcome === "Improved" ? "completed" : outcome === "Regressed" ? "failed" : ""}`}>{outcome}</span></td>
      </tr>)}</tbody>
    </table></div>
  </>;
}
