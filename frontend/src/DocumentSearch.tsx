import { useState, type FormEvent } from "react";

type SearchHit = {
  filename: string;
  text: string;
  start: number;
  end: number;
  score: number;
};

async function searchDocument(
  documentId: string,
  question: string,
): Promise<SearchHit[]> {
  const response = await fetch("/api/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ document_id: documentId, question, top_k: 3 }),
  });

  if (!response.ok) {
    const error: { detail?: unknown } = await response.json().catch(() => ({}));

    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `Search failed with HTTP ${response.status}.`,
    );
  }

  return response.json();
}

type DocumentSearchProps = {
  documentId: string;
};

export default function DocumentSearch({ documentId }: DocumentSearchProps) {
  const [question, setQuestion] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [message, setMessage] = useState("");
  const [searching, setSearching] = useState(false);

  async function copyPassage(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setMessage("Passage copied.");
    } catch {
      setMessage("Could not copy automatically. Select the passage text and press Ctrl+C.");
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = question.trim();

    if (!query) {
      setMessage("Enter a question.");
      return;
    }

    setSearching(true);
    setHits([]);
    setMessage("Searching…");

    try {
      const results = await searchDocument(documentId, query);
      setHits(results);
      setMessage(`Passages found: ${results.length}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Search failed.");
    } finally {
      setSearching(false);
    }
  }

  return (
    <section>
      <h2>Search document</h2>
      <form onSubmit={handleSubmit}>
        <label htmlFor="search-question">Question</label>
        <input
          id="search-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          maxLength={500}
          required
        />
        <button type="submit" disabled={searching}>
          Search
        </button>
      </form>

      <p role="status">{message}</p>

      {hits.length > 0 && (
        <ol className="hit-list">
          {hits.map((hit) => (
            <li key={hit.start}>
              <strong>{hit.filename}</strong>
              <p>{hit.text}</p>
              <div className="flex flex-wrap items-center gap-2">
                <small>
                  Similarity {hit.score.toFixed(3)} · Characters {hit.start}–{hit.end}
                </small>
                <button className="secondary" type="button" onClick={() => void copyPassage(hit.text)}>
                  Copy passage
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
