/**
 * Line icons for the console navigation, drawn on a 24px grid with a 1.75 stroke so they sit at the
 * same optical weight as Arial semibold labels. Decorative only: every icon sits next to its label.
 */
const PATHS = {
  dashboard: "M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z",
  alerts: "M12 3 2.5 20h19zM12 10v4.5M12 17.2v.3",
  sessions: "M4 6h16v14H4zM4 10h16M8 3.5v4M16 3.5v4M8 14h3M13 14h3M8 17h3",
  execution: "M4 20V10M10 20V4M16 20v-7M2.5 20h19",
  legal: "M12 4v16M5 7h14M5 7l-2.5 6a3 3 0 0 0 5 0zM19 7l-2.5 6a3 3 0 0 0 5 0zM8 20h8",
  rassed: "M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M12 7v5l3 2",
  dalila: "M4 5h16v11H8l-4 3.5z",
  admin: "M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6zM9 12l2 2 4-4",
  calendar: "M4 6h16v14H4zM4 10h16M8 3.5v4M16 3.5v4",
  signOut: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
} as const;

export type ConsoleIconName = keyof typeof PATHS;

export function ConsoleIcon({ name, size = 20 }: { name: ConsoleIconName; size?: number }) {
  return (
    <svg
      className="console-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
