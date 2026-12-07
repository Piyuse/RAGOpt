import { comparisonError, comparisonTrialCount, embeddingChoices } from "./experimentComparison";
import type { ComparisonRange, ControlledComparison } from "./types";

function RangeFields({ label, value, minimum, onChange }: {
  label: string; value: ComparisonRange; minimum: number; onChange: (value: ComparisonRange) => void;
}) {
  return <fieldset className="grid gap-2">
    <legend>{label} (characters)</legend>
    <div className="grid grid-cols-3 gap-2">
      {([["Minimum", "minimum"], ["Maximum", "maximum"], ["Step", "step"]] as const).map(([name, field]) => (
        <label key={field}>{name}<input type="number" min={field === "step" ? 1 : minimum} max={2000}
          value={Number.isNaN(value[field]) ? "" : value[field]} required
          onChange={(event) => onChange({ ...value, [field]: event.target.valueAsNumber })} /></label>
      ))}
    </div>
  </fieldset>;
}

export default function ComparisonFields({ comparison, update, limit }: {
  comparison: ControlledComparison; update: (value: ControlledComparison) => void; limit: number;
}) {
  const count = comparisonTrialCount(comparison);
  const error = comparisonError(comparison, limit);
  return <section aria-label="Controlled comparison settings" className="grid gap-3">
    {([0, 1] as const).map((index) => (
      <label key={index}>Embedding model {index === 0 ? "A" : "B"}
        <select value={comparison.embedding_models[index]} onChange={(event) => {
          const embedding_models: ControlledComparison["embedding_models"] = [...comparison.embedding_models];
          embedding_models[index] = event.target.value;
          update({ ...comparison, embedding_models });
        }}>
          {embeddingChoices.map((model) => <option value={model.id} key={model.id}>{model.label}</option>)}
        </select>
      </label>
    ))}
    <RangeFields label="Chunk size" value={comparison.chunk_size} minimum={100}
      onChange={(chunk_size) => update({ ...comparison, chunk_size })} />
    <RangeFields label="Chunk overlap" value={comparison.chunk_overlap} minimum={0}
      onChange={(chunk_overlap) => update({ ...comparison, chunk_overlap })} />
    <fieldset className="grid gap-2">
      <legend>Locked pipeline settings</legend>
      <label>Chunking strategy<select value={comparison.chunking} onChange={(event) =>
        update({ ...comparison, chunking: event.target.value as ControlledComparison["chunking"] })}>
        <option value="fixed">Fixed windows</option><option value="paragraph">Paragraph-aware</option>
      </select></label>
      <label>Search strategy<select value={comparison.retrieval} onChange={(event) =>
        update({ ...comparison, retrieval: event.target.value as ControlledComparison["retrieval"] })}>
        <option value="dense">Dense vector search</option><option value="hybrid">Hybrid search</option>
      </select></label>
      <label>Reranker<select value={comparison.reranker} onChange={(event) =>
        update({ ...comparison, reranker: event.target.value as ControlledComparison["reranker"] })}>
        <option value="none">None</option><option value="term_coverage">Term coverage</option><option value="cross_encoder">Cross-encoder</option>
      </select></label>
      <label>Candidate pool<input type="number" min={1} max={200} placeholder="Automatic"
        value={comparison.candidate_pool_size ?? ""} onChange={(event) =>
          update({ ...comparison, candidate_pool_size: event.target.value === "" ? null : event.target.valueAsNumber })} /></label>
    </fieldset>
    <p role="status" className="muted">{Number.isFinite(count) && count > 0 ? `${count / 2} pairs · ${count} trials. ` : ""}{error}</p>
  </section>;
}
