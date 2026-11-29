/**
 * Dalila, the land-finding assistant, drawn as a map pin with a face: an original SVG character in AFI colours.
 * Pure presentation: the mood repeats what the screen is doing (listening to the mic, waiting for the API,
 * playing her voice, lots found); she never decides or adds a fact.
 */

export const DALILA_MOODS = ["idle", "listening", "thinking", "speaking", "happy"] as const;
export type DalilaMood = (typeof DALILA_MOODS)[number];

export function DalilaMascot({ mood, size = 96, label }: { mood: DalilaMood; size?: number; label?: string }) {
  return (
    <span className="dmascot" data-mood={mood} style={{ width: size, height: size * 1.26 }}>
      <svg viewBox="-2 -16 124 156" role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
        <defs>
          <linearGradient id="dmascot-body" x1="0" y1="0" x2="0.35" y2="1">
            <stop offset="0" stopColor="#2c89aa" />
            <stop offset="1" stopColor="#17598b" />
          </linearGradient>
          <radialGradient id="dmascot-face" cx="0.42" cy="0.38" r="0.7">
            <stop offset="0" stopColor="#ffffff" />
            <stop offset="1" stopColor="#e6f4fa" />
          </radialGradient>
        </defs>

        {/* listening: sound rings around her head */}
        <g className="dmascot-rings" fill="none" stroke="#04b4e3" strokeWidth="3">
          <circle cx="60" cy="54" r="50" />
          <circle cx="60" cy="54" r="50" />
        </g>

        {/* ground shadow, under the pin's tip */}
        <ellipse className="dmascot-shadow" cx="60" cy="132" rx="18" ry="4" fill="#17598b" opacity="0.18" />

        <g className="dmascot-body">
          {/* the pin */}
          <path
            d="M60 6C34.6 6 14 26.2 14 51.2c0 15.6 8.2 28.6 18.4 40.4C42.3 103 52.6 113.6 57.6 125a2.6 2.6 0 0 0 4.8 0c5-11.4 15.3-22 25.2-33.4C97.8 79.8 106 66.8 106 51.2 106 26.2 85.4 6 60 6Z"
            fill="url(#dmascot-body)"
          />
          {/* a sprout on top: land that grows */}
          <path className="dmascot-sprout" d="M60 7c-1-6 2-11 9-13-1 7-4 11-9 13Z M60 7c-1-5-5-8-10-8 1 5 4 7 10 8Z" fill="#008d36" />
          {/* face */}
          <circle cx="60" cy="52" r="33" fill="url(#dmascot-face)" />
          <g className="dmascot-eyes" fill="#0f4268">
            <ellipse className="dmascot-eye" cx="48" cy="48" rx="4.2" ry="5.4" />
            <ellipse className="dmascot-eye" cx="72" cy="48" rx="4.2" ry="5.4" />
            <circle cx="49.4" cy="46.2" r="1.4" fill="#ffffff" />
            <circle cx="73.4" cy="46.2" r="1.4" fill="#ffffff" />
          </g>
          <g fill="#04b4e3" opacity="0.35">
            <ellipse cx="40" cy="60" rx="5" ry="3" />
            <ellipse cx="80" cy="60" rx="5" ry="3" />
          </g>
          <path className="dmascot-smile" d="M50 62c5.5 6 14.5 6 20 0" fill="none" stroke="#0f4268" strokeWidth="3.2" strokeLinecap="round" />
          <ellipse className="dmascot-mouth" cx="60" cy="64" rx="5" ry="3.2" fill="#0f4268" />
        </g>

        {/* thinking: three dots that orbit above */}
        <g className="dmascot-dots" fill="#0a6fa9">
          <circle cx="92" cy="14" r="4" />
          <circle cx="103" cy="6" r="3" />
          <circle cx="111" cy="-2" r="2.2" />
        </g>
      </svg>
    </span>
  );
}
