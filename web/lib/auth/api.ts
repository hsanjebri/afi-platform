import { AuthUnavailable, type AuthBackend, type Enrolment, type LoginResult } from "./types";
import { parseUser } from "./user";

type Fetch = typeof fetch;

/**
 * Identity's HTTP routes, as planned in #7: POST /auth/login sets an HttpOnly session cookie,
 * GET /auth/me returns the session user, POST /auth/logout ends the session. The Next.js server
 * keeps the token in its own HttpOnly cookie and forwards it to the API; the browser never reads it.
 */
export function apiBackend(apiUrl: string, cookieName: string, fetchImpl: Fetch = fetch,
  challengeCookieName = "afi_challenge",
): AuthBackend {
  const base = apiUrl.replace(/\/+$/, "");

  async function call(path: string, init: RequestInit): Promise<Response> {
    try {
      return await fetchImpl(`${base}${path}`, { ...init, cache: "no-store", redirect: "manual" });
    } catch {
      throw new AuthUnavailable(`identity unreachable at ${path}`);
    }
  }

  function cookieFrom(res: Response, name: string): string | null {
    for (const line of res.headers.getSetCookie()) {
      const [pair] = line.split(";");
      const eq = pair.indexOf("=");
      if (eq > 0 && pair.slice(0, eq).trim() === name) {
        const value = pair.slice(eq + 1).trim();
        return value || null;
      }
    }
    return null;
  }

  const tokenFrom = (res: Response) => cookieFrom(res, cookieName);

  async function sessionResult(res: Response): Promise<LoginResult> {
    if ([400, 401, 422].includes(res.status)) return { kind: "invalid" };
    if (!res.ok) return { kind: "unavailable" };
    const token = tokenFrom(res);
    if (!token) return { kind: "unavailable" };
    try {
      const user = parseUser(await res.json().catch(() => null)) ?? (await me(token));
      return user ? { kind: "ok", token, user } : { kind: "invalid" };
    } catch {
      return { kind: "unavailable" };
    }
  }

  async function postCode(path: string, challenge: string, code: string): Promise<LoginResult> {
    let res: Response;
    try {
      res = await call(path, {
        method: "POST",
        headers: { "content-type": "application/json", cookie: `${challengeCookieName}=${challenge}` },
        body: JSON.stringify({ code }),
      });
    } catch {
      return { kind: "unavailable" };
    }
    return sessionResult(res);
  }

  async function me(token: string) {
    const res = await call("/auth/me", { headers: { cookie: `${cookieName}=${token}` } });
    if (res.status === 401 || res.status === 403) return null;
    if (!res.ok) throw new AuthUnavailable(`/auth/me answered ${res.status}`);
    return parseUser(await res.json().catch(() => null));
  }

  return {
    async login(email, password): Promise<LoginResult> {
      let res: Response;
      try {
        res = await call("/auth/login", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ email, password }),
        });
      } catch {
        return { kind: "unavailable" };
      }
      if ([400, 401, 403, 422].includes(res.status)) return { kind: "invalid" };
      if (res.status === 202) {
        const challenge = cookieFrom(res, challengeCookieName);
        const body = (await res.json().catch(() => null)) as { step?: unknown; expires_at?: unknown } | null;
        const step = body?.step;
        if (!challenge || (step !== "code" && step !== "enrol") || typeof body?.expires_at !== "string") {
          return { kind: "unavailable" };
        }
        return { kind: "challenge", step, challenge, expiresAt: body.expires_at };
      }
      if (!res.ok) return { kind: "unavailable" };
      const token = tokenFrom(res);
      if (!token) return { kind: "unavailable" };
      try {
        const user = parseUser(await res.json().catch(() => null)) ?? (await me(token));
        return user ? { kind: "ok", token, user } : { kind: "invalid" };
      } catch {
        return { kind: "unavailable" };
      }
    },
    verifyCode: (challenge, code) => postCode("/auth/login/code", challenge, code),
    async enrolment(challenge): Promise<Enrolment | null> {
      const res = await call("/auth/enrolment", { headers: { cookie: `${challengeCookieName}=${challenge}` } });
      if (res.status === 401) return null;
      if (!res.ok) throw new AuthUnavailable(`/auth/enrolment answered ${res.status}`);
      const body = (await res.json().catch(() => null)) as Record<string, unknown> | null;
      const { secret, otpauth_uri: otpauthUri, account, issuer } = body ?? {};
      if (
        typeof secret !== "string" ||
        typeof otpauthUri !== "string" ||
        typeof account !== "string" ||
        typeof issuer !== "string"
      ) {
        throw new AuthUnavailable("/auth/enrolment answered an unreadable body");
      }
      return { secret, otpauthUri, account, issuer };
    },
    confirmEnrolment: (challenge, code) => postCode("/auth/enrolment", challenge, code),
    me,
    async logout(token) {
      await call("/auth/logout", { method: "POST", headers: { cookie: `${cookieName}=${token}` } }).catch(
        () => undefined,
      );
    },
  };
}
