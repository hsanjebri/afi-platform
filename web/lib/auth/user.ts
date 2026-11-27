import { isRole, type SessionUser } from "../roles";

/** Reads a user from an API body; null unless it has an id, an e-mail and at least one known role. */
export function parseUser(body: unknown): SessionUser | null {
  if (typeof body !== "object" || body === null) return null;
  const b = body as Record<string, unknown>;
  if (typeof b.id !== "string" || typeof b.email !== "string" || !Array.isArray(b.roles)) return null;
  if (b.active === false) return null;
  const roles = b.roles.filter(isRole);
  if (roles.length === 0) return null;
  return {
    id: b.id,
    email: b.email,
    display_name: typeof b.display_name === "string" && b.display_name ? b.display_name : b.email,
    roles,
  };
}
