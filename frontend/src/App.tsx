import { useCallback, useEffect, useState } from "react";
import { api, errorMessage } from "./api";
import Datasets from "./Datasets";
import DocumentSearch from "./DocumentSearch";
import Experiments from "./Experiments";
import type { Workspace } from "./types";

const empty: Workspace = { documents: [], datasets: [], versions: [] };

export default function App() {
  const [page, setPage] = useState<"Experiments" | "Datasets" | "Search">("Experiments");
  const [workspace, setWorkspace] = useState(empty);
  const [searchId, setSearchId] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    void api<Workspace>("/api/workspace").then((data) => {
      setWorkspace(data);
      setError("");
    }).catch((problem) => setError(errorMessage(problem)));
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  return <>
    <header className="topbar">
      <div className="site-frame header-inner">
        <div className="brand"><span aria-hidden="true">R</span>RAGOpt</div>
        <nav aria-label="Workspace views">
          {(["Experiments", "Datasets", "Search"] as const).map((item) => (
            <button key={item} type="button" aria-pressed={page === item} onClick={() => setPage(item)}>{item}</button>
          ))}
        </nav>
        <a className="docs-link" href="/docs">API docs</a>
      </div>
    </header>
    <main className="site-frame workspace">
      {error && <div className="alert" role="alert">{error} <button className="secondary" onClick={refresh}>Retry</button></div>}
      {page === "Experiments" && <Experiments workspace={workspace} />}
      {page === "Datasets" && <Datasets workspace={workspace} refresh={refresh} />}
      {page === "Search" && <>
        <header className="page-heading"><h1>Document search</h1>
          <p>Inspect the passages returned by the baseline pipeline.</p></header>
        <section className="panel search-panel">
          <label>Saved document<select value={searchId} onChange={(event) => setSearchId(event.target.value)}>
            <option value="">Select a document</option>
            {workspace.documents.map((document) => <option key={document.id} value={document.id}>{document.filename}</option>)}
          </select></label>
          {searchId && <DocumentSearch key={searchId} documentId={searchId} />}
        </section>
      </>}
    </main>
  </>;
}
