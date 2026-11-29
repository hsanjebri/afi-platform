"use server";

import { revalidatePath } from "next/cache";
import { apiPut } from "@/lib/api";
import { parseLogLevel, parseModuleName } from "@/lib/admin-modules";

export type LevelState = { error: "invalid" | "forbidden" | "unavailable" | null; done: boolean };

/** A super administrator changes one module's log level. Explicit human action; nothing else changes. */
export async function changeLogLevel(_previous: LevelState, form: FormData): Promise<LevelState> {
  const module = parseModuleName(form.get("module"));
  const level = parseLogLevel(form.get("level"));
  if (module === null || level === null) return { error: "invalid", done: false };
  const result = await apiPut(`/admin/modules/${module}/log-level`, { level });
  if (!result.ok) return { error: result.status === 403 ? "forbidden" : result.status === 0 ? "unavailable" : "invalid", done: false };
  revalidatePath("/[locale]/admin/modules", "page");
  return { error: null, done: true };
}
