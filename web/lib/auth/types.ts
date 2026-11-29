import type { SessionUser } from "../roles";

export type LoginResult =
  | { kind: "ok"; token: string; user: SessionUser }
  | { kind: "challenge"; step: "code" | "enrol"; challenge: string; expiresAt: string }
  | { kind: "invalid" }
  | { kind: "unavailable" };

/** What the authenticator app needs: the base32 key and the otpauth link. */
export type Enrolment = { secret: string; otpauthUri: string; account: string; issuer: string };

/** Thrown when the identity service cannot answer; never means "signed out". */
export class AuthUnavailable extends Error {}

/** Where sessions come from: identity's HTTP routes (#7), or local test accounts in development. */
export interface AuthBackend {
  login(email: string, password: string): Promise<LoginResult>;
  verifyCode(challenge: string, code: string): Promise<LoginResult>;
  /** The key to enrol, or null when the challenge is unknown or expired; throws AuthUnavailable on failure. */
  enrolment(challenge: string): Promise<Enrolment | null>;
  confirmEnrolment(challenge: string, code: string): Promise<LoginResult>;
  /** The user behind a session token, or null when the token is unknown or expired. */
  me(token: string): Promise<SessionUser | null>;
  logout(token: string): Promise<void>;
}
