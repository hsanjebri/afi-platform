/**
 * Staff roles, copied from `Role` in platform/modules/identity/contract.py.
 * tests/roles.test.ts fails when the two lists drift apart.
 */
export const ROLES = [
  "super_admin",
  "dalila_admin",
  "afi_agent",
  "procurement_officer",
  "committee_secretariat",
  "evaluation_member",
  "technical",
  "finance",
  "director_general",
  "legal_admin",
] as const;

export type Role = (typeof ROLES)[number];

export function isRole(value: unknown): value is Role {
  return typeof value === "string" && (ROLES as readonly string[]).includes(value);
}

/** The signed-in staff member, as identity's `User` (contract.py). */
export interface SessionUser {
  id: string;
  display_name: string;
  email: string;
  roles: Role[];
}
