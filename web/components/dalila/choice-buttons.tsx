"use client";

import type { Lang, ChoiceOption } from "@/lib/dalila-conversation";
import { labelOf } from "@/lib/dalila-conversation";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The buttons of the current step; each one submits its own key, written by the API. */
export function ChoiceButtons({
  choices,
  language,
  t,
  disabled,
}: {
  choices: ChoiceOption[];
  language: Lang;
  t: Translate;
  disabled: boolean;
}) {
  if (choices.length === 0) return null;
  return (
    <fieldset className="choice-buttons" aria-label={t("choicesLabel")}>
      {choices.map((option) => (
        <button
          key={option.key}
          type="submit"
          name="choice"
          value={option.key}
          className="ack-submit"
          disabled={disabled}
          data-choice={option.key}
        >
          {labelOf(option, language)}
        </button>
      ))}
    </fieldset>
  );
}
