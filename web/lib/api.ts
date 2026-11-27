import "server-only";
import { cookies } from "next/headers";
import { SESSION_COOKIE } from "./auth/cookie";

/** Thrown when the platform API cannot answer; screens show it as "data unavailable". */
export class ApiUnavailable extends Error {}

/**
 * GET from the platform API on the server, forwarding the session token so identity (#7) can check
 * the caller's role. The browser never calls the API directly.
 */
export async function apiGet<T>(path: string): Promise<T> {
  const base = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
  const cookieName = process.env.API_SESSION_COOKIE ?? "afi_session";
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  let res: Response;
  try {
    res = await fetch(`${base}${path}`, {
      cache: "no-store",
      headers: token ? { cookie: `${cookieName}=${token}` } : {},
    });
  } catch {
    throw new ApiUnavailable(`API unreachable at ${path}`);
  }
  if (!res.ok) throw new ApiUnavailable(`${path} answered ${res.status}`);
  return (await res.json()) as T;
}
