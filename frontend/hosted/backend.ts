import { timingSafeEqual } from "node:crypto";

export function backendUrl(path: string) {
  const origin = process.env.RAGOPT_BACKEND_URL;
  if (!origin) throw new Error("RAGOPT_BACKEND_URL is missing.");
  return new URL(path, origin);
}

export function workflowAuthorization() {
  const secret = process.env.RAGOPT_WORKFLOW_SECRET;
  if (!secret) throw new Error("RAGOPT_WORKFLOW_SECRET is missing.");
  return `Bearer ${secret}`;
}

export function hasWorkflowAuthorization(request: Request) {
  const expected = Buffer.from(workflowAuthorization());
  const actual = Buffer.from(request.headers.get("authorization") ?? "");
  return expected.length === actual.length && timingSafeEqual(expected, actual);
}

export function browserHeaders(request: Request) {
  const headers = new Headers();
  for (const name of ["cookie", "content-type", "origin", "sec-fetch-site"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  return headers;
}

export function isSameOrigin(request: Request) {
  const origin = request.headers.get("origin");
  const allowed = process.env.RAGOPT_PUBLIC_ORIGIN?.replace(/\/$/, "");
  return Boolean(allowed && origin === allowed && request.headers.get("sec-fetch-site") !== "cross-site");
}
