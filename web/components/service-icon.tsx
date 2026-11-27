/** Line icons for the home page services, drawn on a 24px grid with the text colour. */
const PATHS: Record<string, string> = {
  // hourglass: time running out on the offers
  watch: "M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9s8 4 8 9",
  // document with lines
  tender: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
  // calendar
  schedule: "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5M8 14h2M12 14h2M8 17h2",
  // sliders
  whatif: "M5 4v16M12 4v16M19 4v16M3 9h4M10 15h4M17 7h4",
  // scales of justice
  legal: "M12 4v16M8 20h8M5 7h14M5 7l-3 6h6zM19 7l-3 6h6z",
  // calculator
  penalty: "M6 3h12v18H6zM9 7h6M9 12h1M12 12h1M15 12h0M9 16h1M12 16h1M15 15v2",
};

export function ServiceIcon({ name }: { name: keyof typeof PATHS | string }) {
  return (
    <svg className="service-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name] ?? ""} />
    </svg>
  );
}
