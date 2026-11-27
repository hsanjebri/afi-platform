import type { Role } from "./roles";

/**
 * Console areas and the roles that may open them.
 *
 * This is a screen-level default, so that people only see the areas they can use. The API stays the
 * authority: every business route checks the session role itself (#7). Team decision pending, same
 * as #7's permission table: the super admin manages accounts only and sees no business data.
 */
export const AREAS = ["rassed", "dalila", "admin"] as const;
export type Area = (typeof AREAS)[number];

export const AREA_ROLES: Record<Area, readonly Role[]> = {
  rassed: [
    "procurement_officer",
    "committee_secretariat",
    "evaluation_member",
    "technical",
    "finance",
    "director_general",
    "legal_admin",
  ],
  dalila: ["dalila_admin", "afi_agent"],
  admin: ["super_admin"],
};

export function canOpen(area: Area, roles: readonly Role[]): boolean {
  return roles.some((role) => AREA_ROLES[area].includes(role));
}

/** The areas a user may open, in console order. */
export function openAreas(roles: readonly Role[]): Area[] {
  return AREAS.filter((area) => canOpen(area, roles));
}

/** Where a user lands after sign-in: the first area they may open, or null when there is none. */
export function homeArea(roles: readonly Role[]): Area | null {
  return openAreas(roles)[0] ?? null;
}

/** The area a locale-less path belongs to ("/rassed/x" -> "rassed"), or null. */
export function areaOf(path: string): Area | null {
  const first = path.split("/")[1] ?? "";
  return (AREAS as readonly string[]).includes(first) ? (first as Area) : null;
}
