"use client";

import { useActionState, useEffect, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { WATCH_NOTE_MAX, type WatchDecision } from "@/lib/watch";
import { decideWatchItem, type WatchState } from "./actions";

/** Accept or reject one item: choose, read the decision back, confirm. Accepting applies nothing by itself. */
export function WatchDecideForm({ id, title, locale }: { id: number; title: string; locale: string }) {
  const t = useTranslations("watch");
  const [choice, setChoice] = useState<WatchDecision | null>(null);
  const [note, setNote] = useState("");
  const [state, action, pending] = useActionState<WatchState, FormData>(decideWatchItem, { error: null });
  const noteId = useId();

  useEffect(() => {
    if (state.error) setChoice(null);
  }, [state]);

  if (choice === null) {
    return (
      <div className="watch-decide">
        <button type="button" className="rec-primary" onClick={() => setChoice("accepted")}>
          {t("accept")}
        </button>
        <button type="button" className="rec-secondary" onClick={() => setChoice("rejected")}>
          {t("reject")}
        </button>
        {state.error && (
          <p className="rec-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
      </div>
    );
  }

  return (
    <form action={action} className="rec-confirm" aria-busy={pending}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="decision" value={choice} />
      <input type="hidden" name="locale" value={locale} />
      <p>{t(choice === "accepted" ? "confirmAccept" : "confirmReject", { title })}</p>
      <p className="rec-explain">{t(choice === "accepted" ? "acceptExplain" : "rejectExplain")}</p>
      <div className="rec-fields">
        <label htmlFor={noteId}>{t("noteLabel")}</label>
        <textarea id={noteId} name="note" rows={2} maxLength={WATCH_NOTE_MAX} value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <div className="rec-actions">
        <button type="submit" className="rec-primary" disabled={pending}>
          {pending ? t("saving") : t(choice === "accepted" ? "confirmAcceptButton" : "confirmRejectButton")}
        </button>
        <button type="button" className="rec-link" disabled={pending} onClick={() => setChoice(null)}>
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
