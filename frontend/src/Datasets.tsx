import { useState, type FormEvent } from "react";
import { api, errorMessage } from "./api";
import DocumentUpload from "./DocumentUpload";
import EvidencePicker, { type EvidenceSelection } from "./EvidencePicker";
import type { Dataset, Version, Workspace } from "./types";

type Submit = (event: FormEvent<HTMLFormElement>, action: (form: FormData) => Promise<string>) => Promise<void>;

export default function Datasets({ workspace, refresh }: { workspace: Workspace; refresh: () => void }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [datasetId, setDatasetId] = useState("");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);

  const submit: Submit = async (event, action) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setPending(true);
    setMessage("");
    try {
      setMessage(await action(form));
      refresh();
    } catch (error) {
      setMessage(errorMessage(error));
    } finally {
      setPending(false);
    }
  };

  const dataset = workspace.datasets.find((item) => item.id === datasetId);
  return <>
    <header className="page-heading"><h1>Datasets</h1>
      <p>Upload your corpus, label the evidence, and publish a version for experiments.</p>
    </header>
    <div className="grid gap-5 lg:grid-cols-2">
      <section className="panel">
        <h2>Documents</h2>
        {import.meta.env.VITE_RAGOPT_HOSTED === "1" && <form className="mb-4" onSubmit={(event) => void submit(event, async () => {
          const sample = await api<{ dataset_id: string }>("/api/hosted/sample", {});
          setDatasetId(sample.dataset_id);
          return "Sample dataset published. Open Experiments to run an optimization.";
        })}>
          <button type="submit" className="secondary" disabled={pending}>Load sample dataset</button>
        </form>}
        <DocumentUpload onUploaded={refresh} />
        <form className="mt-4 grid gap-3" onSubmit={(event) => void submit(event, async (form) => {
          const created = await api<Dataset>("/api/datasets", { name: form.get("name"), document_ids: selected });
          setDatasetId(created.id);
          setSelected([]);
          return `Created ${created.name}.`;
        })}>
          <label>New dataset name<input name="name" placeholder="Library handbook" required maxLength={120} /></label>
          <div className="document-list">
            {workspace.documents.map((document) => (
              <label className="check-line" key={document.id}>
                <input type="checkbox" checked={selected.includes(document.id)} onChange={(event) => {
                  setSelected((ids) => event.target.checked ? [...ids, document.id] : ids.filter((id) => id !== document.id));
                }} />
                {document.filename}
              </label>
            ))}
            {!workspace.documents.length && <p className="muted">Upload a document to get started.</p>}
          </div>
          <button disabled={pending || !selected.length}>Create dataset</button>
        </form>
      </section>
      <section className="panel">
        <h2>Questions and versions</h2>
        <label>Working dataset
          <select value={datasetId} onChange={(event) => setDatasetId(event.target.value)}>
            <option value="">Select a dataset</option>
            {workspace.datasets.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        {dataset && <QuestionForm key={dataset.id} dataset={dataset} workspace={workspace} pending={pending} submit={submit} />}
        {dataset && <details className="mt-4">
          <summary>Import questions from JSON</summary>
          <form className="mt-3 grid gap-3" onSubmit={(event) => void submit(event, async (form) => {
            const file = form.get("questions");
            if (!(file instanceof File) || !file.size) throw new Error("Choose a JSON file.");
            const data: unknown = JSON.parse(await file.text());
            const imported = await api<{ question_ids: string[] }>(`/api/datasets/${dataset.id}/questions/import`,
              Array.isArray(data) ? { questions: data } : data);
            return `Imported ${imported.question_ids.length} questions.`;
          })}>
            <label>Question file<input name="questions" type="file" accept=".json,application/json" required /></label>
            <button disabled={pending}>Import questions</button>
          </form>
        </details>}
        <form className="mt-4" onSubmit={(event) => void submit(event, async () => {
          const version = await api<Version>(`/api/datasets/${datasetId}/versions`, {});
          return `Published a version with ${version.question_count} questions.`;
        })}>
          <button disabled={pending || !datasetId}>Publish version</button>
        </form>
        {dataset && <ul className="version-list">
          {workspace.versions.filter((version) => version.dataset_id === dataset.id).map((version) => (
            <li key={version.id}><code>{version.id.slice(0, 8)}</code> · {version.question_count} questions</li>
          ))}
        </ul>}
      </section>
    </div>
    <p role="status" className="feedback">{message}</p>
  </>;
}

function QuestionForm({ dataset, workspace, pending, submit }: {
  dataset: Dataset; workspace: Workspace; pending: boolean; submit: Submit;
}) {
  const [evidence, setEvidence] = useState<{ documentId: string; selection?: EvidenceSelection }[]>([{ documentId: "" }]);
  const [pickerIndex, setPickerIndex] = useState<number | null>(null);
  const documents = workspace.documents.filter((document) => dataset.document_ids.includes(document.id));

  function updateEvidence(index: number, documentId: string, selection?: EvidenceSelection) {
    setEvidence((items) => items.map((item, position) => position === index ? { documentId, selection } : item));
    setPickerIndex(null);
  }

  function removeLast() {
    if (pickerIndex === evidence.length - 1) setPickerIndex(null);
    setEvidence((items) => items.slice(0, -1));
  }

  return <form className="mt-4 grid gap-3" onSubmit={(event) => void submit(event, async (form) => {
    const answer = String(form.get("reference_answer") ?? "").trim();
    if (!answer) throw new Error("Enter a reference answer.");
    await api(`/api/datasets/${dataset.id}/questions`, {
      question: form.get("question"), reference_answer: answer,
      evidence: evidence.map(({ documentId, selection }, index) => selection ? {
        document_id: documentId, start_offset: selection.start_offset, end_offset: selection.end_offset,
      } : { document_id: documentId, quote: form.get(`quote-${index}`) }),
    });
    return "Saved the evaluation question.";
  })}>
    <label>Question<input name="question" required maxLength={500} /></label>
    <label>Reference answer<textarea name="reference_answer" required maxLength={2000} rows={2} /></label>
    {evidence.map(({ documentId, selection }, index) => (
      <div className="evidence-form" key={index}>
        <label>Evidence document<select value={documentId} onChange={(event) => updateEvidence(index, event.target.value)} required>
          <option value="">Select a document</option>
          {documents.map((document) => (
            <option key={document.id} value={document.id}>{document.filename}</option>
          ))}
        </select></label>
        {selection ? <label>Selected evidence {index + 1}<textarea readOnly value={selection.text} rows={2} /></label>
          : <label>Exact evidence quote {index + 1}<textarea name={`quote-${index}`} required maxLength={2000} rows={2} /></label>}
        <div className="flex flex-wrap gap-2">
          <button type="button" className="secondary" disabled={!documentId || pending} onClick={() => setPickerIndex(index)}>
            {selection ? "Change evidence selection" : "Select evidence"}
          </button>
          {selection && <button type="button" className="secondary" onClick={() => updateEvidence(index, documentId)}>Use a typed quote</button>}
        </div>
        {pickerIndex === index && documentId && <EvidencePicker documentId={documentId}
          onClose={() => setPickerIndex(null)} onPick={(picked) => updateEvidence(index, documentId, picked)} />}
      </div>
    ))}
    <div className="flex flex-wrap gap-2">
      <button type="button" className="secondary" disabled={evidence.length >= 20}
        onClick={() => setEvidence((items) => [...items, { documentId: "" }])}>Add evidence</button>
      {evidence.length > 1 && <button type="button" className="secondary" onClick={removeLast}>Remove last</button>}
      <button disabled={pending}>Save question</button>
    </div>
  </form>;
}
