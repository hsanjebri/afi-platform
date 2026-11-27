import type { SessionUser } from "../roles";

export type LoginResult =
  | { kind: "ok"; token: string; user: SessionUser }
  | { kind: "invalid" }
  | { kind: "unavailable" };

/** Thrown when the identity service cannot answer; never means "signed out". */
export class AuthUnavailable extends Error {}

/** Where sessions come from: identity's HTTP routes (#7), or local test accounts in development. */
export interface AuthBackend {
  login(email: string, password: string): Promise<LoginResult>;
  /** The user behind a session token, or null when the token is unknown or expired. */
  me(token: string): Promise<SessionUser | null>;
  logout(token: string): Promise<void>;
}
