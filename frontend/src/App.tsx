import { useState } from "react";
import DocumentUpload from "./DocumentUpload";

async function fetchHealth(): Promise<"ok"> {
  const response = await fetch("/api/health");

  if (!response.ok) {
    throw new Error(`Health check returned HTTP ${response.status}`);
  }

  const data: { status?: unknown } = await response.json();
  if (data.status !== "ok") {
    throw new Error("Unexpected health response");
  }

  return data.status;
}

export default function App() {
  const [message, setMessage] = useState("Check whether the API is running.");
  const [checking, setChecking] = useState(false);

  async function handleHealthCheck() {
    setChecking(true);
    setMessage("Checking API…");

    try {
      const status = await fetchHealth();
      setMessage(`API status: ${status}`);
    } catch {
      setMessage("Could not verify the API. Check the backend terminal.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <main>
      <h1>RAGOpt</h1>
      <button onClick={handleHealthCheck} disabled={checking}>
        Check API
      </button>
      <p role="status">{message}</p>
      <DocumentUpload />
    </main>
  );
}
