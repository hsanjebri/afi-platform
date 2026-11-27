"use client";

import { useEffect, useRef, type ReactNode } from "react";

/**
 * Marks its block with data-inview="false" once JavaScript runs, then "true" the first time the
 * block is on screen, so CSS can play its entrance once. Without JavaScript the attribute is never
 * set and the content simply shows in its final state.
 */
export function InView({
  children,
  className,
  threshold = 0.3,
}: {
  children: ReactNode;
  className?: string;
  threshold?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    node.dataset.inview = "false";
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          node.dataset.inview = "true";
          observer.disconnect();
        }
      },
      { threshold },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [threshold]);

  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  );
}
