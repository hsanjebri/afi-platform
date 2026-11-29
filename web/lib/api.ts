import "server-only";
import { cookies } from "next/headers";
import { SESSION_COOKIE } from "./auth/cookie";

/** Thrown when the platform API cannot answer; screens show it as "data unavailable". */
export class ApiUnavailable extends Error {
  /** The HTTP status the API answered, or 0 when it could not be reached. */
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

/** The API URL for a path and the session cookie forwarded to it, so identity (#7) can check the caller's role. */
async function target(path: string): Promise<{ url: string; headers: Record<string, string> }> {
  const base = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
  const cookieName = process.env.API_SESSION_COOKIE ?? "afi_session";
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  return { url: `${base}${path}`, headers: token ? { cookie: `${cookieName}=${token}` } : {} };
}

/** GET from the platform API on the server. The browser never calls the API directly. */
export async function apiGet<T>(path: string): Promise<T> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, { cache: "no-store", headers });
  } catch {
    throw new ApiUnavailable(`API unreachable at ${path}`);
  }
  if (!res.ok) throw new ApiUnavailable(`${path} answered ${res.status}`, res.status);
  return (await res.json()) as T;
}

export type PostResult<T> = { ok: true; data: T } | { ok: false; status: number };

/**
 * POST JSON to the platform API on the server. A refusal comes back as its status so the screen
 * can say what happened; status 0 means the API could not be reached.
 */
export async function apiPost<T>(path: string, body: unknown): Promise<PostResult<T>> {
  return sendJson<T>("POST", path, body);
}

export type ReasonResult<T> = { ok: true; data: T } | { ok: false; status: number; body: unknown };

/**
 * POST JSON like `apiPost`, but a refusal also carries the answer's JSON body (or null), so a screen can show the
 * fixed reason code a module gave (`{detail: {reason}}`). The body never holds what was sent.
 */
export async function apiPostReason<T>(path: string, body: unknown): Promise<ReasonResult<T>> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      cache: "no-store",
      headers: { ...headers, "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, status: 0, body: null };
  }
  if (!res.ok) return { ok: false, status: res.status, body: await res.json().catch(() => null) };
  return { ok: true, data: (await res.json()) as T };
}

/** PUT JSON to the platform API on the server (a decision that replaces the current one), like apiPost. */
export async function apiPut<T>(path: string, body: unknown): Promise<PostResult<T>> {
  return sendJson<T>("PUT", path, body);
}

async function sendJson<T>(method: "POST" | "PUT", path: string, body: unknown): Promise<PostResult<T>> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      cache: "no-store",
      headers: { ...headers, "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, status: 0 };
  }
  if (!res.ok) return { ok: false, status: res.status };
  return { ok: true, data: (await res.json()) as T };
}

/**
 * POST raw bytes (a push-to-talk WAV) to the platform API on the server, with the session forwarded and optional extra
 * headers. Same result shape as `apiPost`: a refusal comes back as its status, 0 when the API could not be reached.
 */
export async function apiPostBinary<T>(
  path: string,
  body: ArrayBuffer,
  contentType: string,
  headers: Record<string, string> = {},
): Promise<PostResult<T>> {
  const dest = await target(path);
  let res: Response;
  try {
    res = await fetch(dest.url, {
      method: "POST",
      cache: "no-store",
      headers: { ...dest.headers, ...headers, "content-type": contentType },
      body,
    });
  } catch {
    return { ok: false, status: 0 };
  }
  if (!res.ok) return { ok: false, status: res.status };
  try {
    return { ok: true, data: (await res.json()) as T };
  } catch {
    return { ok: false, status: 502 };
  }
}

export type BinaryResult =
  | { ok: true; body: ArrayBuffer; contentType: string; disposition: string | null }
  | { ok: false; status: number };

/** GET a file from the platform API on the server, bytes unchanged. Status 0 means the API could not be reached. */
export async function apiGetBinary(path: string): Promise<BinaryResult> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, { cache: "no-store", headers });
  } catch {
    return { ok: false, status: 0 };
  }
  if (!res.ok) return { ok: false, status: res.status };
  try {
    return {
      ok: true,
      body: await res.arrayBuffer(),
      contentType: res.headers.get("content-type") ?? "application/octet-stream",
      disposition: res.headers.get("content-disposition"),
    };
  } catch {
    return { ok: false, status: 0 };
  }
}

export type PostNoContentResult = { ok: true } | { ok: false; status: number };

/**
 * POST JSON to the platform API on the server for a route that answers with no body (204). Same target,
 * headers and errors as `apiPost`; the body is never read. Status 0 means the API could not be reached.
 */
export async function apiPostNoContent(path: string, body: unknown): Promise<PostNoContentResult> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      cache: "no-store",
      headers: { ...headers, "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    return { ok: false, status: 0 };
  }
  if (!res.ok) return { ok: false, status: res.status };
  return { ok: true };
}

/**
 * GET a file from the platform API on the server (a Word draft), for a route handler to pass on. Returns the
 * API's response as is, or null when the API could not be reached. The browser never calls the API directly.
 */
export async function apiDownload(path: string): Promise<Response | null> {
  const { url, headers } = await target(path);
  try {
    return await fetch(url, { cache: "no-store", headers });
  } catch {
    return null;
  }
}


/**
 * POST raw bytes (a voice clip) to the platform API on the server, with extra headers, and read a JSON answer.
 * A refusal comes back as its status; status 0 means the API could not be reached.
 */
export async function apiPostBytes<T>(
  path: string,
  body: ArrayBuffer,
  contentType: string,
  extra: Record<string, string> = {},
): Promise<PostResult<T>> {
  const { url, headers } = await target(path);
  let res: Response;
  try {
    res = await fetch(url, {
      method: "POST",
      cache: "no-store",
      headers: { ...extra, ...headers, "content-type": contentType },
      body,
    });
  } catch {
    return { ok: false, status: 0 };
  }
  if (!res.ok) return { ok: false, status: res.status };
  return { ok: true, data: (await res.json()) as T };
}
