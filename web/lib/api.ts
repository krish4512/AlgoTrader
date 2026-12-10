/** Same-origin JSON client. Errors carry the backend's `detail` text. */
export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    cache: "no-store",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(() => {
    throw new Error("The scanner backend did not respond.");
  });
  if (!res.ok) throw new Error(await errorText(res));
  return (res.status === 204 ? undefined : await res.json()) as T;
}

async function errorText(res: Response): Promise<string> {
  const body = await res.json().catch(() => null);
  const detail: unknown = body?.detail;
  if (typeof detail === "string") return detail;
  // FastAPI request validation: [{loc, msg}]
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.at(-1) ?? "input"}: ${d.msg}`).join("; ");
  // The proxy answers with plain text when nothing is listening behind it.
  return body === null ? "The scanner backend did not respond." : `The scanner backend returned an error (${res.status}).`;
}

export const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
