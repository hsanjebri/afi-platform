"use client";

import Image from "next/image";
import { useLocale, useTranslations } from "next-intl";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import "./rassed-mascot.css";

/**
 * Rassed, the mascot of the procurement co-pilot. Pure presentation: he only repeats a state that a screen
 * already computed (a request in flight, a count of missing pieces, an answer with citations). He never
 * decides anything and never adds a fact.
 */

export const MASCOT_STATES = ["idle", "thinking", "success", "warning", "explaining"] as const;
export type MascotState = (typeof MASCOT_STATES)[number];

const POSE: Record<MascotState, string> = {
  idle: "/brand/welcome.png",
  thinking: "/brand/thinking.png",
  success: "/brand/success.png",
  warning: "/brand/warning.png",
  explaining: "/brand/explaining.png",
};

const STORAGE_KEY = "rassed.mascot.minimized";
const SMALL_SCREEN = "(max-width: 639.98px)";

export function isMascotState(value: string | null | undefined): value is MascotState {
  return (MASCOT_STATES as readonly string[]).includes(value ?? "");
}

/** The ?mascot=… demo override (pitch helper): a known state, or null. */
export function forcedState(search: string): MascotState | null {
  const value = new URLSearchParams(search).get("mascot");
  return isMascotState(value) ? value : null;
}

/** The ?count=… demo companion of ?mascot=warning: a whole number from 0 to 99, or null. */
export function forcedCount(search: string): number | null {
  const value = new URLSearchParams(search).get("count");
  return value !== null && /^\d{1,2}$/.test(value) ? Number(value) : null;
}

/** The remembered minimised choice: null when never chosen or when storage is unavailable. */
export function readMinimized(storage: Pick<Storage, "getItem"> | undefined): boolean | null {
  try {
    const value = storage?.getItem(STORAGE_KEY);
    return value === "1" ? true : value === "0" ? false : null;
  } catch {
    return null;
  }
}

export function writeMinimized(storage: Pick<Storage, "setItem"> | undefined, minimized: boolean): void {
  try {
    storage?.setItem(STORAGE_KEY, minimized ? "1" : "0");
  } catch {
    // private mode or storage full: the choice simply lasts for this page only
  }
}

type Signal = { state: MascotState; count?: number; message?: string };
type Ctx = { signal: Signal; setSignal: (next: Signal) => void };

const MascotContext = createContext<Ctx | null>(null);
const IDLE: Signal = { state: "idle" };

/**
 * Holds what the screen asked the mascot to show. Each screen that sets a state puts it back to idle when it
 * leaves (MascotSignal and useMascot users clean up), so a new page starts idle.
 */
export function MascotProvider({ children }: { children: ReactNode }) {
  const [signal, setSignalState] = useState<Signal>(IDLE);
  const setSignal = useCallback((next: Signal) => setSignalState(next), []);
  const value = useMemo(() => ({ signal, setSignal }), [signal, setSignal]);
  return (
    <MascotContext.Provider value={value}>
      {children}
      <RassedMascot state={signal.state} count={signal.count} message={signal.message} />
    </MascotContext.Provider>
  );
}

/** For client screens: tell the mascot what is happening. Outside the provider it does nothing. */
export function useMascot(): (next: Signal) => void {
  return useContext(MascotContext)?.setSignal ?? noop;
}

function noop() {}

/** For server screens: render this to set the mascot's state while the element is on the page. */
export function MascotSignal({ state, count, message }: Signal) {
  const set = useMascot();
  useEffect(() => {
    set({ state, count, message });
    return () => set(IDLE);
  }, [set, state, count, message]);
  return null;
}

export function RassedMascot({ state, message, count }: { state: MascotState; message?: string; count?: number }) {
  const t = useTranslations("rassed");
  const locale = useLocale();
  const pathname = usePathname();
  const [forced, setForced] = useState<MascotState | null>(null);
  const [forcedN, setForcedN] = useState<number | null>(null);
  const [minimized, setMinimized] = useState<boolean | null>(null);

  // Read the demo override and the remembered choice after mount, so the server render stays stable.
  useEffect(() => {
    setForced(forcedState(window.location.search));
    setForcedN(forcedCount(window.location.search));
  }, [pathname]);
  useEffect(() => {
    const remembered = readMinimized(window.localStorage);
    setMinimized(remembered ?? window.matchMedia(SMALL_SCREEN).matches);
  }, []);

  const shown = forced ?? state;
  const shownCount = (forced ? forcedN : null) ?? count ?? 0;
  const text = forced ? t(shown, { count: shownCount }) : (message ?? t(shown, { count: shownCount }));

  const toggle = (next: boolean) => {
    setMinimized(next);
    writeMinimized(window.localStorage, next);
  };

  if (minimized === null) return null;

  if (minimized)
    return (
      <button
        type="button"
        className="rassed-mascot-avatar"
        onClick={() => toggle(false)}
        aria-label={t("open")}
        title={t("open")}
        data-state={shown}
      >
        <span className="rassed-mascot-head">
          <Image src={POSE.idle} alt="" fill sizes="402px" />
        </span>
      </button>
    );

  return (
    <aside className="rassed-mascot" data-state={shown} aria-label={t("name")}>
      <div className="rassed-mascot-bubble" dir={locale === "ar" ? "rtl" : "ltr"} lang={locale} role="status" aria-live="polite">
        <p key={shown}>
          {shown === "thinking" ? (
            <>
              {text.replace(/…$/, "")}
              <span className="rassed-mascot-dots" aria-hidden="true">
                <span>.</span>
                <span>.</span>
                <span>.</span>
              </span>
            </>
          ) : (
            text
          )}
        </p>
        <button type="button" className="rassed-mascot-min" onClick={() => toggle(true)} aria-label={t("minimize")} title={t("minimize")}>
          <span aria-hidden="true">–</span>
        </button>
      </div>
      <div className="rassed-mascot-figure" aria-hidden="true">
        {MASCOT_STATES.map((pose) => (
          <Image
            key={pose}
            src={POSE[pose]}
            alt=""
            fill
            sizes="330px"
            priority={pose === "idle"}
            className={pose === shown ? `is-on${pose === "success" ? " is-bouncing" : ""}` : undefined}
          />
        ))}
      </div>
    </aside>
  );
}
