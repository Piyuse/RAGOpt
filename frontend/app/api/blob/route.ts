import { del } from "@vercel/blob";
import { handleUpload, type HandleUploadBody } from "@vercel/blob/client";
import { backendUrl, browserHeaders, isSameOrigin } from "../../../hosted/backend";

function ownsUpload(path: unknown, accountId: string): path is string {
  if (typeof path !== "string") return false;
  const [folder, owner, filename, extra] = path.split("/");
  return folder === "uploads" && owner === accountId && !!filename && extra === undefined
    && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.pdf$/.test(filename);
}

export async function POST(request: Request) {
  const body = await request.json().catch(() => null) as HandleUploadBody | null;
  if (!body) return Response.json({ detail: "Invalid upload request." }, { status: 400 });
  if (body.type === "blob.generate-client-token" && !isSameOrigin(request)) {
    return Response.json({ detail: "Use this application to upload." }, { status: 403 });
  }
  try {
    const result = await handleUpload({
      request,
      body,
      onBeforeGenerateToken: async (pathname, _payload, multipart) => {
        // Use the existing session as the authority for who owns this pathname.
        const headers = browserHeaders(request);
        headers.delete("content-type");
        const accountResponse = await fetch(backendUrl("/api/auth/me"), { headers, cache: "no-store", redirect: "manual" });
        if (!accountResponse.ok) throw new Error("Sign in to upload a PDF.");
        const account = await accountResponse.json() as { id: string };
        if (multipart || !ownsUpload(pathname, account.id)) throw new Error("Invalid PDF upload path.");
        const quota = await fetch(backendUrl("/api/hosted/uploads/reserve"), { method: "POST", headers, redirect: "manual" });
        if (quota.status === 429) throw new Error("Daily demo upload limit reached.");
        if (!quota.ok) throw new Error("The hosted upload endpoint is unavailable.");
        return {
          allowedContentTypes: ["application/pdf"],
          maximumSizeInBytes: 10 * 1024 * 1024,
          validUntil: Date.now() + 5 * 60_000,
          addRandomSuffix: false,
          allowOverwrite: false,
          cacheControlMaxAge: 60,
        };
      },
    });
    return Response.json(result);
  } catch (error) {
    const message = error instanceof Error ? error.message : "";
    const allowed = new Set([
      "Sign in to upload a PDF.", "Invalid PDF upload path.",
      "Daily demo upload limit reached.", "The hosted upload endpoint is unavailable.",
    ]);
    return Response.json({ error: allowed.has(message) ? message : "Could not authorize the private upload." }, {
      status: message === "Daily demo upload limit reached." ? 429 : 400,
    });
  }
}

export async function DELETE(request: Request) {
  if (!isSameOrigin(request)) return new Response(null, { status: 403 });
  const response = await fetch(backendUrl("/api/auth/me"), { headers: browserHeaders(request), cache: "no-store", redirect: "manual" });
  if (!response.ok) return new Response(null, { status: 401 });
  const account = await response.json() as { id: string };
  const path = new URL(request.url).searchParams.get("path");
  if (!ownsUpload(path, account.id)) return new Response(null, { status: 400 });
  await del(path);
  return new Response(null, { status: 204 });
}
