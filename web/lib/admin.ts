import "server-only";
import { apiGet } from "./api";
import { ROLES, type Role } from "./roles";

export const SIGN_IN_OUTCOMES = [
  "signed_in",
  "code_requested",
  "password_failed",
  "code_failed",
  "unknown_account",
  "inactive_account",
  "refused_locked",
  "enrolled",
  "authenticator_unavailable",
  "authenticator_reset",
  "signed_out",
] as const;

export type SignInOutcome = (typeof SIGN_IN_OUTCOMES)[number];

/** One row of the sign-in log, as identity's `SignInEventOut`. The log holds no typed value by design. */
export interface SignInEvent {
  id: number;
  at: string;
  user_id: string | null;
  email: string | null;
  outcome: SignInOutcome;
  account_locked: boolean;
}

export type InvitationDelivery = "sent" | "not_configured" | "failed";

/** What the screen keeps of an invitation: how it went out, and the link only when the e-mail did not. */
export interface InvitationResult {
  delivery: InvitationDelivery;
  link: string | null;
}

/** The roles an invitation can grant: every role but the super administrator. */
export const BUSINESS_ROLES: readonly Role[] = ROLES.filter((role) => role !== "super_admin");

/** The last sign-in events, newest first (super administrator only; the API checks the session). */
export function listSignIns(limit = 50): Promise<SignInEvent[]> {
  return apiGet<SignInEvent[]>(`/admin/sign-ins?limit=${limit}`);
}
