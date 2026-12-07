import { backendUrl, workflowAuthorization } from "./backend";

async function runStep(id: string, number: number, kind: "experiments" | "answer-batches" = "experiments"): Promise<boolean> {
  "use step";
  const response = await fetch(backendUrl(`/api/internal/${kind}/${id}/step`), {
    method: "POST",
    headers: { authorization: workflowAuthorization(), "content-type": "application/json" },
    body: JSON.stringify({ number }),
  });
  if (!response.ok) throw new Error(`Step for ${kind} returned HTTP ${response.status}.`);
  const result = await response.json() as { done: boolean };
  return result.done;
}

async function markFailed(id: string, kind: "experiments" | "answer-batches" = "experiments"): Promise<void> {
  "use step";
  const response = await fetch(backendUrl(`/api/internal/${kind}/${id}/fail`), {
    method: "POST", headers: { authorization: workflowAuthorization() },
  });
  if (!response.ok) throw new Error(`Failure handler for ${kind} returned HTTP ${response.status}.`);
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

export async function runAnswerBatch(batchId: string): Promise<void> {
  "use workflow";
  try {
    for (let number = 0; number < 10; number += 1) {
      if (await runStep(batchId, number, "answer-batches")) return;
    }
    throw new Error("Answer batch exceeded the hosted limit.");
  } catch (error) {
    await markFailed(batchId, "answer-batches");
    throw error;
  }
}
