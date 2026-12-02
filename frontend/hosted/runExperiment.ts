import { backendUrl, workflowAuthorization } from "./backend";

async function runStep(experimentId: string, number: number): Promise<boolean> {
  "use step";
  const response = await fetch(backendUrl(`/api/internal/experiments/${experimentId}/step`), {
    method: "POST",
    headers: { authorization: workflowAuthorization(), "content-type": "application/json" },
    body: JSON.stringify({ number }),
  });
  if (!response.ok) throw new Error(`Trial step returned HTTP ${response.status}.`);
  const result = await response.json() as { done: boolean };
  return result.done;
}

async function markFailed(experimentId: string): Promise<void> {
  "use step";
  const response = await fetch(backendUrl(`/api/internal/experiments/${experimentId}/fail`), {
    method: "POST", headers: { authorization: workflowAuthorization() },
  });
  if (!response.ok) throw new Error(`Experiment failure handler returned HTTP ${response.status}.`);
}

export async function runExperiment(experimentId: string): Promise<void> {
  "use workflow";
  try {
    for (let number = 0; number <= 8; number += 1) {
      if (await runStep(experimentId, number)) return;
    }
    throw new Error("Experiment exceeded the hosted trial limit.");
  } catch (error) {
    await markFailed(experimentId);
    throw error;
  }
}
