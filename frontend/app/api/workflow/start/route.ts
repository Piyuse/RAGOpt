import { start } from "workflow/api";
import { hasWorkflowAuthorization } from "../../../../hosted/backend";
import { runAnswerBatch, runExperiment } from "../../../../hosted/runExperiment";

export async function POST(request: Request) {
  if (!hasWorkflowAuthorization(request)) return new Response(null, { status: 404 });
  const data = await request.json().catch(() => null) as { experimentId?: unknown; answerBatchId?: unknown } | null;
  const experimentId = data?.experimentId;
  const answerBatchId = data?.answerBatchId;
  if ((experimentId === undefined) === (answerBatchId === undefined)) {
    return Response.json({ detail: "Enter one experiment or answer batch ID." }, { status: 400 });
  }
  const id = experimentId ?? answerBatchId;
  if (typeof id !== "string" || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(id)) {
    return Response.json({ detail: "Enter a valid experiment or answer batch ID." }, { status: 400 });
  }
  if (experimentId !== undefined) await start(runExperiment, [id]);
  else await start(runAnswerBatch, [id]);
  return new Response(null, { status: 202 });
}
