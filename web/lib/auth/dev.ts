import type { Role, SessionUser } from "../roles";
import type { AuthBackend } from "./types";

/**
 * Local test accounts for `AUTH_MODE=dev`, used only while identity (#7) is not merged.
 * Fictional people on the reserved .test domain; one password for all: "dev".
 */
const ACCOUNTS: Array<SessionUser & { password: string }> = [
  account("dev-dg", "Direction générale (test)", "dg@afi.test", ["director_general"]),
  account("dev-po", "Chargé des marchés (test)", "marches@afi.test", ["procurement_officer"]),
  account("dev-dalila", "Admin Dalila (test)", "dalila@afi.test", ["dalila_admin"]),
  account("dev-admin", "Super admin (test)", "admin@afi.test", ["super_admin"]),
];

function account(id: string, display_name: string, email: string, roles: Role[]) {
  return { id, display_name, email, roles, password: "dev" };
}

const PREFIX = "dev-session:";

export function devBackend(): AuthBackend {
  const find = (email: string) => ACCOUNTS.find((a) => a.email === email.trim().toLowerCase());
  const strip = ({ password: _password, ...user }: SessionUser & { password: string }): SessionUser => user;
  return {
    async login(email, password) {
      const found = find(email);
      if (!found || found.password !== password) return { kind: "invalid" };
      return { kind: "ok", token: PREFIX + found.email, user: strip(found) };
    },
    async verifyCode() {
      return { kind: "invalid" };
    },
    async enrolment() {
      return null;
    },
    async confirmEnrolment() {
      return { kind: "invalid" };
    },
    async me(token) {
      if (!token.startsWith(PREFIX)) return null;
      const found = find(token.slice(PREFIX.length));
      return found ? strip(found) : null;
    },
    async logout() {},
  };
}

export const DEV_ACCOUNTS = ACCOUNTS.map(({ email, roles }) => ({ email, roles }));
