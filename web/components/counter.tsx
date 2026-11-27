"use client";

import { useEffect, useRef, useState } from "react";

/**
 * A number that counts up once when it first scrolls into view. The server renders the final
 * value, so it reads correctly without JavaScript and with reduced motion.
 */
export function Counter({
  value,
  locale,
  duration = 1100,
  threshold = 0,
}: {
  value: number;
  locale: string;
  duration?: number;
  threshold?: number;
}) {
  const [shown, setShown] = useState(value);
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node || window.matchMedia("(prefers-reduced-motion: reduce)").matches || value === 0) return;
    let frame = 0;
    const run = () => {
      const start = performance.now();
      const tick = (now: number) => {
        const t = Math.min(1, (now - start) / duration);
        setShown(Math.round(value * (1 - Math.pow(1 - t, 3))));
        if (t < 1) frame = requestAnimationFrame(tick);
      };
      setShown(0);
      frame = requestAnimationFrame(tick);
    };
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          observer.disconnect();
          run();
        }
      },
      { threshold },
    );
    observer.observe(node);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [value, duration, threshold]);

  return (
    <span ref={ref} className="counter">
      {new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN").format(shown)}
    </span>
  );
}
