import "server-only";
import { cookies } from "next/headers";
import { authBackend, SESSION_COOKIE } from "./auth";
import type { SessionUser } from "./roles";

export function backend() {
  return authBackend(process.env);
}

/** The signed-in user, checked with identity on every call; null when signed out or expired. */
export async function currentUser(): Promise<SessionUser | null> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) return null;
  return backend().me(token);
}
