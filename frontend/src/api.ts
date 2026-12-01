export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, {
    signal, method: data === undefined ? "GET" : "POST",
    headers: data === undefined ? undefined : { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
    const problem: { detail?: unknown } = await response.json().catch(() => ({}));
    const detail = Array.isArray(problem.detail)
      ? problem.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join(" · ")
      : problem.detail;
    if (response.status === 401 && !path.startsWith("/api/auth/") && window.location.pathname === "/app") {
      window.location.replace("/?account=login");
    }
    throw new ApiError(
      typeof detail === "string" && detail ? detail : `Request failed (HTTP ${response.status}).`,
      response.status,
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : "The request failed.";
