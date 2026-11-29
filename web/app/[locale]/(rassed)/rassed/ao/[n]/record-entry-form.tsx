"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { CHOICES, ENTRY_KINDS, KIND_FIELDS, NOTE_MAX, type EntryKind, type FieldSpec } from "@/lib/contract-record";
import { recordEntry, type EntryState } from "./record-actions";

interface Props {
  n: number;
  lotId: string;
  locale: string;
  /** What the lot is, read out with the button so each one is distinct for screen readers. */
  label: string;
  today: string;
  /** Current entries, for a correction. */
  current: { id: number; kind: EntryKind; on: string }[];
  /** Guarantees lodged and not released, for a release. */
  releasable: { id: number; on: string; what: string }[];
}

/**
 * Recording a fact of the contract takes two moves: fill it in, then confirm what will be written. The
 * confirmation repeats it in words. Append-only: a mistake is corrected by a new entry, never edited.
 */
export function RecordEntryForm({ n, lotId, locale, label, today, current, releasable }: Props) {
  const t = useTranslations("record");
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [kind, setKind] = useState<EntryKind>("bid");
  const [on, setOn] = useState(today);
  const [values, setValues] = useState<Record<string, string>>({});
  const [correction, setCorrection] = useState(false);
  const [corrects, setCorrects] = useState("");
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<EntryState, FormData>(recordEntry, { error: null });
  const ids = { kind: useId(), on: useId(), note: useId(), corrects: useId(), field: useId() };
  const firstRef = useRef<HTMLSelectElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (open && !confirming) firstRef.current?.focus();
  }, [open, confirming]);
  useEffect(() => {
    if (state.error) setConfirming(false);
  }, [state]);

  if (!open) {
    return (
      <button ref={openerRef} type="button" className="step-open" aria-label={t("recordFor", { what: label })} onClick={() => setOpen(true)}>
        {t("record")}
      </button>
    );
  }

  const close = () => {
    setOpen(false);
    setConfirming(false);
    requestAnimationFrame(() => openerRef.current?.focus());
  };
  const set = (name: string, v: string) => setValues((prev) => ({ ...prev, [name]: v }));
  const fields = KIND_FIELDS[kind];
  const missing =
    !on ||
    fields.some((f) => f.required && (values[f.name] ?? "").trim() === "") ||
    (correction && (corrects === "" || note.trim() === ""));
  const dateText = on
    ? new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "long", timeZone: "UTC" }).format(new Date(`${on}T00:00:00Z`))
    : "";
  const choiceLabel = (field: string, v: string) => t(`choice.${field}.${v}`);

  const input = (f: FieldSpec) => {
    const id = `${ids.field}-${f.name}`;
    const value = values[f.name] ?? "";
    if (f.type === "flag") {
      return (
        <label key={f.name} className="crec-check">
          <input type="checkbox" checked={value === "on"} onChange={(e) => set(f.name, e.target.checked ? "on" : "")} />
          {t(`field.${f.name}`)}
        </label>
      );
    }
    let control;
    if (f.type === "choice") {
      control = (
        <select id={id} value={value} required={f.required} onChange={(e) => set(f.name, e.target.value)}>
          <option value="">—</option>
          {CHOICES[f.name].map((c) => (
            <option key={c} value={c}>
              {choiceLabel(f.name, c)}
            </option>
          ))}
        </select>
      );
    } else if (f.type === "entry") {
      control =
        releasable.length === 0 ? (
          <p className="crec-muted">{t("releaseNone")}</p>
        ) : (
          <select id={id} value={value} required onChange={(e) => set(f.name, e.target.value)}>
            <option value="">{t("releasePick")}</option>
            {releasable.map((g) => (
              <option key={g.id} value={g.id}>
                #{g.id} · {g.what}
              </option>
            ))}
          </select>
        );
    } else {
      const numeric = f.type !== "text";
      control = (
        <input
          id={id}
          value={value}
          required={f.required}
          inputMode={numeric ? (f.type === "count" ? "numeric" : "decimal") : undefined}
          dir={numeric ? "ltr" : undefined}
          maxLength={f.type === "text" ? 120 : 20}
          onChange={(e) => set(f.name, e.target.value)}
        />
      );
    }
    return (
      <div key={f.name} className="crec-field">
        <label htmlFor={id}>{t(`field.${f.name}`)}</label>
        {control}
      </div>
    );
  };

  return (
    <form action={action} className="step-form crec-form" aria-busy={pending}>
      <input type="hidden" name="n" value={n} />
      <input type="hidden" name="lot" value={lotId} />
      <input type="hidden" name="locale" value={locale} />

      {!confirming ? (
        <>
          <div className="crec-fields">
            <div className="crec-field">
              <label htmlFor={ids.kind}>{t("kindLabel")}</label>
              <select
                id={ids.kind}
                ref={firstRef}
                value={kind}
                onChange={(e) => {
                  setKind(e.target.value as EntryKind);
                  setValues({});
                }}
              >
                {ENTRY_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {t(`kind.${k}`)}
                  </option>
                ))}
              </select>
            </div>
            <div className="crec-field">
              <label htmlFor={ids.on}>{t("dateLabel")}</label>
              <input id={ids.on} type="date" value={on} max={today} required onChange={(e) => setOn(e.target.value)} />
            </div>
            {fields.map(input)}
          </div>

          {current.length > 0 && (
            <label className="crec-check">
              <input type="checkbox" checked={correction} onChange={(e) => setCorrection(e.target.checked)} />
              {t("correctLabel")}
            </label>
          )}
          {correction && (
            <div className="crec-field">
              <label htmlFor={ids.corrects}>{t("correctsLabel")}</label>
              <select id={ids.corrects} value={corrects} required onChange={(e) => setCorrects(e.target.value)}>
                <option value="">{t("correctsPick")}</option>
                {current.map((c) => (
                  <option key={c.id} value={c.id}>
                    #{c.id} · {t(`kind.${c.kind}`)} · {c.on}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="crec-field">
            <label htmlFor={ids.note}>{correction ? t("noteRequired") : t("noteLabel")}</label>
            <textarea id={ids.note} rows={2} maxLength={NOTE_MAX} value={note} required={correction} onChange={(e) => setNote(e.target.value)} />
          </div>

          {state.error && (
            <p className="step-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
          <div className="step-actions">
            <button type="button" className="step-next" disabled={missing} onClick={() => setConfirming(true)}>
              {t("review")}
            </button>
            <button type="button" className="button-link" onClick={close}>
              {t("cancel")}
            </button>
          </div>
        </>
      ) : (
        <>
          <input type="hidden" name="kind" value={kind} />
          <input type="hidden" name="on" value={on} />
          {fields.map((f) => (
            <input key={f.name} type="hidden" name={f.name} value={values[f.name] ?? ""} />
          ))}
          {correction && (
            <>
              <input type="hidden" name="correction" value="true" />
              <input type="hidden" name="corrects" value={corrects} />
            </>
          )}
          <input type="hidden" name="note" value={note} />
          <p className="step-confirm-text" role="status">
            {correction
              ? t("confirmCorrection", { id: corrects, kind: t(`kind.${kind}`), date: dateText, lot: label })
              : t("confirmText", { kind: t(`kind.${kind}`), date: dateText, lot: label })}
          </p>
          <ul className="crec-confirm-list">
            {fields
              .filter((f) => (values[f.name] ?? "") !== "")
              .map((f) => (
                <li key={f.name}>
                  {t(`field.${f.name}`)} :{" "}
                  {f.type === "choice"
                    ? choiceLabel(f.name, values[f.name])
                    : f.type === "flag"
                      ? t("yes")
                      : f.type === "entry"
                        ? `#${values[f.name]}`
                        : values[f.name]}
                </li>
              ))}
          </ul>
          <p className="step-explain">{t("confirmExplain")}</p>
          <div className="step-actions">
            <button type="submit" className="step-submit" disabled={pending}>
              {pending ? t("recording") : t("confirm")}
            </button>
            <button type="button" className="button-link" disabled={pending} onClick={() => setConfirming(false)}>
              {t("edit")}
            </button>
          </div>
        </>
      )}
    </form>
  );
}
