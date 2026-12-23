import type { z } from "zod";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: string,
  ) {
    super(message);
  }
}

/** On the server, call the API directly; in the browser, go through this site's own origin. */
function base(): string {
  return typeof window === "undefined" ? (process.env.API_URL ?? "http://localhost:8000") : "";
}

export async function api<T>(path: string, schema: z.ZodType<T>, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(base() + path, { cache: "no-store", ...init });
  } catch {
    throw new ApiError("The research service can't be reached right now.", 0, "unreachable");
  }
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const problem = body as { detail?: string; type?: string } | null;
    throw new ApiError(
      problem?.detail ?? `The research service answered with HTTP ${response.status}.`,
      response.status,
      problem?.type?.split(":").at(-1) ?? "http_error",
    );
  }
  return schema.parse(body);
}
