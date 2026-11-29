"use client";

import { useActionState } from "react";
import { useTranslations } from "next-intl";
import { LOG_LEVELS, type LogLevel } from "@/lib/admin-modules";
import { changeLogLevel, type LevelState } from "@/app/[locale]/(admin)/admin/modules/actions";

/** Changing a level is an explicit action: pick, press the button, confirm the browser prompt. */
export function LevelForm({ module, current }: { module: string; current: LogLevel }) {
  const t = useTranslations("adminModules");
  const [state, action, pending] = useActionState<LevelState, FormData>(changeLogLevel, { error: null, done: false });
  return (
    <form
      action={action}
      onSubmit={(event) => {
        const level = new FormData(event.currentTarget).get("level");
        if (!window.confirm(t("confirm", { module, level: String(level) }))) event.preventDefault();
      }}
    >
      <input type="hidden" name="module" value={module} />
      <label>
        {t("logLevel")}{" "}
        <select name="level" defaultValue={current}>
          {LOG_LEVELS.map((level) => (
            <option key={level} value={level}>
              {level}
            </option>
          ))}
        </select>
      </label>{" "}
      <button type="submit" disabled={pending}>
        {t("apply")}
      </button>
      {state.done ? <p role="status">{t("applied")}</p> : null}
      {state.error ? <p role="alert">{t(`levelErrors.${state.error}`)}</p> : null}
    </form>
  );
}
