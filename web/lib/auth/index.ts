import { apiBackend } from "./api";
import { devBackend } from "./dev";
import type { AuthBackend } from "./types";

export type AuthEnv = Partial<Record<"AUTH_MODE" | "NODE_ENV" | "API_URL" | "API_SESSION_COOKIE", string>>;

export { SESSION_COOKIE } from "./cookie";

/** Picks the backend from the environment; the dev accounts can never run in a production build. */
export function authBackend(env: AuthEnv): AuthBackend {
  const mode = env.AUTH_MODE ?? "api";
  if (mode === "dev") {
    if (env.NODE_ENV === "production") throw new Error("AUTH_MODE=dev is refused in production");
    return devBackend();
  }
  if (mode !== "api") throw new Error(`unknown AUTH_MODE: ${mode}`);
  return apiBackend(env.API_URL ?? "http://localhost:8000", env.API_SESSION_COOKIE ?? "afi_session");
}

export { AuthUnavailable } from "./types";
export type { AuthBackend, LoginResult } from "./types";
