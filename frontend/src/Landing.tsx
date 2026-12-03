import { useState, type FormEvent } from "react";
import { api, errorMessage } from "./api";
import "./landing.css";

export type Account = { id: string; email: string };
type Mode = "login" | "signup";

const steps = [
  ["Prepare a dataset", "Upload your documents and label the evidence that answers each question."],
  ["Run an optimization", "Compare chunking, embedding models, and search strategies on the same questions."],
  ["Inspect and export", "See which evidence each run found and export the recommended configuration."],
] as const;

export default function Landing({ account }: { account: Account | null }) {
  const mode = new URLSearchParams(window.location.search).get("account");
  const showForm = !account && (mode === "login" || mode === "signup");

  return <div className="front-page">
    <header className="front-header">
      <div className="front-frame front-header-inner">
        <a className="brand" href="/"><span aria-hidden="true">R</span>RAGOpt</a>
        <nav aria-label="Main navigation">
          <a className="front-text-link front-how-link" href="/#how-it-works">How it works</a>
          {account
            ? <a className="button-link" href="/app">Open workspace</a>
            : <>
              <a className="front-text-link" href="/?account=login">Sign in</a>
              <a className="button-link" href="/?account=signup">Create account</a>
            </>}
        </nav>
      </div>
    </header>
    {showForm ? <main className="front-frame front-account">
      <div className="front-account-intro">
        <p className="front-eyebrow">RAGOpt workspace</p>
        <h1>{mode === "signup" ? "Start your first experiment." : "Back to your experiments."}</h1>
        <p>Evaluate retrieval on your own documents and see which configuration works best.</p>
      </div>
      <AccountForm mode={mode} />
    </main> : <main className="front-frame">
      <section className="front-hero" aria-labelledby="front-title">
        <div>
          <p className="front-eyebrow">RAG evaluation &amp; optimization</p>
          <h1 id="front-title">Find the best RAG pipeline for your data.</h1>
          <p className="front-intro">Upload documents and evaluation questions. RAGOpt tests retrieval configurations and shows which one finds your evidence with the right balance of accuracy, latency, and cost.</p>
          <div className="front-actions">
            <a className="button-link" href={account ? "/app" : "/?account=signup"}>{account ? "Open workspace" : "Create account"}</a>
            <a className="front-text-link" href="#how-it-works">See how it works</a>
          </div>
        </div>
        <ExperimentPreview />
      </section>
      <section className="front-workflow" id="how-it-works">
        <h2>How it works</h2>
        <ul>{steps.map(([title, description]) => <li key={title}>
          <h3>{title}</h3><p>{description}</p>
        </li>)}</ul>
      </section>
    </main>}
  </div>;
}

function ExperimentPreview() {
  return <figure className="front-preview">
    <figcaption><span>Experiment preview</span><span>Example results</span></figcaption>
    <div className="front-preview-body">
      <p className="front-eyebrow">Dataset</p>
      <h2>Library handbook</h2>
      <table>
        <thead><tr><th scope="col">Pipeline</th><th scope="col">nDCG</th><th scope="col">p95</th></tr></thead>
        <tbody>
          <tr><th scope="row">Dense search</th><td>64%</td><td>21 ms</td></tr>
          <tr><th scope="row">BM25+</th><td>57%</td><td>8 ms</td></tr>
          <tr className="front-preview-winner"><th scope="row">Hybrid search<span className="front-preview-caption">Recommended</span></th><td>88%</td><td>27 ms</td></tr>
        </tbody>
      </table>
      <div className="front-preview-summary"><span>Evidence ranking improved</span><strong>+24 pts nDCG</strong></div>
    </div>
  </figure>;
}

function AccountForm({ mode }: { mode: Mode }) {
  const signup = mode === "signup";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const title = verifying ? "Verify your email" : signup ? "Create account" : "Sign in";

  async function authenticate(code?: string) {
    setPending(true);
    setError("");
    try {
      if (signup && !code) {
        await api<void>("/api/auth/signup/code", { email });
        setVerifying(true);
        return;
      }
      const result = await api<Account | { verification_required: true }>(`/api/auth/${mode}`, { email, password, code });
      if ("verification_required" in result) {
        setVerifying(true);
        return;
      }
      window.location.replace("/app");
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setPending(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = new FormData(event.currentTarget).get("code");
    void authenticate(typeof code === "string" ? code : undefined);
  }

  function changeEmail() {
    setVerifying(false);
    setPassword("");
    setError("");
  }

  return <section className="front-auth-card" aria-labelledby="auth-title">
    <h2 id="auth-title">{title}</h2>
    <form onSubmit={submit}>
      <label>Email<input type="email" name="email" placeholder="you@example.com" autoComplete="email" maxLength={254}
        value={email} onChange={(event) => setEmail(event.target.value)} readOnly={verifying || pending} required /></label>
      {verifying && <>
        <p className="front-form-note">Enter the 8-digit code from your email. It expires in 15 minutes.</p>
        <label>Verification code<input type="text" name="code" inputMode="numeric" autoComplete="one-time-code"
          pattern="[0-9]{8}" maxLength={8} required /></label>
      </>}
      {((signup && verifying) || (!signup && !verifying)) && <>
        <label>Password<input type="password" name="password" autoComplete={signup ? "new-password" : "current-password"}
          minLength={signup ? 12 : 1} maxLength={128} value={password} onChange={(event) => setPassword(event.target.value)}
          readOnly={pending} required aria-describedby={signup ? "password-hint" : undefined} /></label>
        {signup && <p id="password-hint" className="front-form-note">Use at least 12 characters.</p>}
      </>}
      {error && <p role="alert" className="front-form-error">{error}</p>}
      <button type="submit" disabled={pending}>{pending ? "Please wait…" : signup && !verifying ? "Send verification code" : title}</button>
      {verifying && <>
        <button type="button" className="secondary" disabled={pending} onClick={() => void authenticate()}>Resend code</button>
        <button type="button" className="secondary" disabled={pending} onClick={changeEmail}>Change email</button>
      </>}
    </form>
    <p className="front-form-note">{signup ? "Already have an account?" : "New to RAGOpt?"}{" "}
      <a className="front-text-link" href={signup ? "/?account=login" : "/?account=signup"}>{signup ? "Sign in" : "Create account"}</a>
    </p>
  </section>;
}
