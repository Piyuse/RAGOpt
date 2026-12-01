import { useCallback, useEffect, useState } from "react";
import { api, ApiError, errorMessage } from "./api";
import Datasets from "./Datasets";
import DocumentSearch from "./DocumentSearch";
import Experiments from "./Experiments";
import Landing, { type Account } from "./Landing";
import type { Workspace } from "./types";

const empty: Workspace = { documents: [], datasets: [], versions: [] };

export default function App() {
  const isWorkspace = window.location.pathname === "/app";
  const [account, setAccount] = useState<Account | null>(null);
  const [checking, setChecking] = useState(true);
  const [sessionError, setSessionError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void api<Account>("/api/auth/me", undefined, controller.signal).then(setAccount).catch((error) => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) {
        if (isWorkspace) window.location.replace("/?account=login");
      } else {
        setSessionError(errorMessage(error));
      }
    }).finally(() => {
      if (!controller.signal.aborted) setChecking(false);
    });
    return () => controller.abort();
  }, [isWorkspace]);

  if (!isWorkspace) return <Landing account={account} />;
  if (sessionError) return <main className="site-frame workspace">
    <div className="alert" role="alert">{sessionError}
      <button type="button" className="secondary" onClick={() => window.location.reload()}>Retry</button>
    </div>
    <a className="docs-link" href="/">Return to RAGOpt</a>
  </main>;
  if (checking || !account) return <main className="site-frame workspace" role="status">Opening your workspace…</main>;
  return <Dashboard account={account} />;
}

function Dashboard({ account }: { account: Account }) {
  const [page, setPage] = useState<"Experiments" | "Datasets" | "Search">("Experiments");
  const [workspace, setWorkspace] = useState(empty);
  const [searchId, setSearchId] = useState("");
  const [error, setError] = useState("");
  const [signingOut, setSigningOut] = useState(false);

  const refresh = useCallback(() => {
    void api<Workspace>("/api/workspace").then((data) => {
      setWorkspace(data);
      setError("");
    }).catch((problem) => setError(errorMessage(problem)));
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  async function signOut() {
    setSigningOut(true);
    try {
      await api<void>("/api/auth/logout", {});
      window.location.replace("/");
    } catch (problem) {
      setError(errorMessage(problem));
      setSigningOut(false);
    }
  }

  return <>
    <header className="topbar">
      <div className="site-frame header-inner">
        <div className="brand"><span aria-hidden="true">R</span>RAGOpt</div>
        <nav aria-label="Workspace views">
          {(["Experiments", "Datasets", "Search"] as const).map((item) => (
            <button key={item} type="button" aria-pressed={page === item} onClick={() => setPage(item)}>{item}</button>
          ))}
        </nav>
        <div className="workspace-account">
          <a className="docs-link" href="/docs">API docs</a>
          <button className="secondary" type="button" title={account.email} disabled={signingOut} onClick={() => void signOut()}>
            {signingOut ? "Signing out…" : "Sign out"}
          </button>
        </div>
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
