"use server";

import { BUSINESS_ROLES, type InvitationDelivery } from "@/lib/admin";
import { apiPost } from "@/lib/api";

export type InviteState = {
  error: "invalid" | "exists" | "unavailable" | null;
  result: { delivery: InvitationDelivery; link: string | null } | null;
};

type InvitationBody = { delivery: InvitationDelivery; link?: string | null };

/** Invites a person by e-mail. The link comes back, and is shown, only when the e-mail was not sent. */
export async function invite(_previous: InviteState, form: FormData): Promise<InviteState> {
  const email = String(form.get("email") ?? "").trim();
  const roles = form.getAll("roles").filter((r): r is string => typeof r === "string" && (BUSINESS_ROLES as readonly string[]).includes(r));
  if (!email || roles.length === 0) return { error: "invalid", result: null };

  const res = await apiPost<InvitationBody>("/admin/invitations", { email, roles });
  if (res.ok) return { error: null, result: { delivery: res.data.delivery, link: res.data.link ?? null } };
  if (res.status === 422) return { error: "invalid", result: null };
  if (res.status === 409) return { error: "exists", result: null };
  return { error: "unavailable", result: null };
}
