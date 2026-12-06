import { useEffect, useRef, useState } from "react";
import { api, errorMessage } from "./api";

export type EvidenceSelection = { start_offset: number; end_offset: number; text: string };

type Block = EvidenceSelection & { page: number | null; kind: "text" | "table_row" };
type BlockPage = { blocks: Block[]; next_offset: number | null };
type PageResult = { path: string; page: BlockPage } | { path: string; error: string };
const PAGE_SIZE = 12;

// Textareas use UTF-16 offsets and normalize CRLF. Python stores Unicode character offsets.
function sourceOffset(text: string, textareaOffset: number) {
  let source = 0;
  let displayed = 0;
  for (const [character] of text.matchAll(/\r\n|[\s\S]/gu)) {
    if (displayed >= textareaOffset) break;
    displayed += character === "\r\n" ? 1 : character.length;
    source += character === "\r\n" ? 2 : 1;
  }
  return source;
}

function SelectableBlock({ block, onPick }: { block: Block; onPick: (selection: EvidenceSelection) => void }) {
  const input = useRef<HTMLTextAreaElement>(null);
  const [hasHighlight, setHasHighlight] = useState(false);
  const [error, setError] = useState("");
  const label = [block.page == null ? null : `Page ${block.page}`, block.kind === "table_row" ? "Table row" : "Passage"]
    .filter(Boolean).join(" · ");

  function choose() {
    const textarea = input.current;
    if (!textarea) return;
    const all = Array.from(block.text);
    const hasSelection = textarea.selectionStart !== textarea.selectionEnd;
    const start = hasSelection ? sourceOffset(block.text, textarea.selectionStart) : 0;
    const end = hasSelection ? sourceOffset(block.text, textarea.selectionEnd) : all.length;
    const excerpt = all.slice(start, end).join("");
    const trimmedStart = excerpt.trimStart();
    const trimmed = trimmedStart.trimEnd();
    const length = Array.from(trimmed).length;
    if (!length || length > 2000) {
      setError("Select a passage between 1 and 2,000 characters.");
      return;
    }
    const leading = Array.from(excerpt.slice(0, excerpt.length - trimmedStart.length)).length;
    const startOffset = block.start_offset + start + leading;
    onPick({ start_offset: startOffset, end_offset: startOffset + length, text: trimmed });
  }

  return <div className="grid gap-2">
    <label>{label}<textarea ref={input} readOnly value={block.text} rows={block.kind === "table_row" ? 2 : 4}
      onSelect={(event) => {
        setHasHighlight(event.currentTarget.selectionStart !== event.currentTarget.selectionEnd);
        setError("");
      }} /></label>
    {error && <p role="alert">{error}</p>}
    <button type="button" className="secondary justify-self-start" onClick={choose}>
      {hasHighlight ? "Add selection as evidence" : block.kind === "table_row" ? "Add row as evidence" : "Add passage as evidence"}
    </button>
  </div>;
}

export default function EvidencePicker({ documentId, onPick, onClose }: {
  documentId: string; onPick: (selection: EvidenceSelection) => void; onClose: () => void;
}) {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<PageResult>();
  const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(PAGE_SIZE) });
  const path = `/api/documents/${documentId}/evidence?${params}`;
  const current = result?.path === path ? result : undefined;

  useEffect(() => {
    const controller = new AbortController();
    void api<BlockPage>(path, undefined, controller.signal)
      .then((page) => { if (!controller.signal.aborted) setResult({ path, page }); })
      .catch((problem) => { if (!controller.signal.aborted) setResult({ path, error: errorMessage(problem) }); });
    return () => controller.abort();
  }, [path]);

  function find() {
    setOffset(0);
    setQuery(search.trim());
  }

  return <section aria-label="Extracted document" className="grid gap-3 rounded-lg border p-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong>Extracted document</strong>
      <button type="button" className="secondary" onClick={onClose}>Close picker</button>
    </div>
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex-1">Find in document<input type="search" value={search} maxLength={200}
        onChange={(event) => setSearch(event.target.value)} onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            find();
          }
        }} /></label>
      <button type="button" className="secondary" onClick={find}>Find</button>
    </div>
    <p className="muted">Highlight a shorter excerpt to use it as evidence, or add the full row or passage.</p>
    {!current && <p role="status">Loading extracted text…</p>}
    {current && ("error" in current ? <p role="alert">{current.error}</p> : <>
      {current.page.blocks.length === 0 && <p role="status">No matching passages.</p>}
      <div className="grid max-h-96 gap-4 overflow-y-auto">
        {current.page.blocks.map((block) => <SelectableBlock key={block.start_offset} block={block} onPick={onPick} />)}
      </div>
      {(offset > 0 || current.page.next_offset !== null) && <div className="flex flex-wrap gap-2">
        <button type="button" className="secondary" disabled={offset === 0}
          onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous passages</button>
        <button type="button" className="secondary" disabled={current.page.next_offset === null}
          onClick={() => setOffset(offset + PAGE_SIZE)}>Next passages</button>
      </div>}
    </>)}
  </section>;
}
