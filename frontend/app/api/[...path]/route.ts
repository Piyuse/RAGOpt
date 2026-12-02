import { backendUrl, browserHeaders } from "../../../hosted/backend";

async function proxy(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  if (path[0] === "internal" || path.some((part) => part === "." || part === "..")) {
    return new Response(null, { status: 404 });
  }
  const target = backendUrl(`/api/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`);
  const response = await fetch(target, {
    method: request.method,
    headers: browserHeaders(request),
    body: request.method === "GET" ? undefined : await request.arrayBuffer(),
    cache: "no-store",
    redirect: "manual",
  });
  const headers = new Headers({ "cache-control": "private, no-store" });
  for (const name of ["content-type", "content-disposition"]) {
    const value = response.headers.get(name);
    if (value) headers.set(name, value);
  }
  for (const cookie of response.headers.getSetCookie()) headers.append("set-cookie", cookie);
  return new Response(response.body, { status: response.status, headers });
}

export { proxy as GET, proxy as POST };
