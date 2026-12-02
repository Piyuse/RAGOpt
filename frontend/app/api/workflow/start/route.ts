import { start } from "workflow/api";
import { hasWorkflowAuthorization } from "../../../../hosted/backend";
import { runExperiment } from "../../../../hosted/runExperiment";

export async function POST(request: Request) {
  if (!hasWorkflowAuthorization(request)) return new Response(null, { status: 404 });
  const data = await request.json().catch(() => null) as { experimentId?: unknown } | null;
  const id = data?.experimentId;
  if (typeof id !== "string" || !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(id)) {
    return Response.json({ detail: "Enter an experiment ID." }, { status: 400 });
  }
  await start(runExperiment, [id]);
  return new Response(null, { status: 202 });
}
