"use client";

import { useState } from "react";
import { SIDEBAR_COOKIE } from "@/lib/sidebar";
import { ConsoleIcon } from "./console-icons";

/**
 * The menu button of the top bar: collapses the sidebar to its icons, or expands it again. The choice is kept
 * in a cookie for a year so the server renders the same width on the next page (no flash).
 */
export function SidebarToggle({ collapsed, labels }: { collapsed: boolean; labels: { collapse: string; expand: string } }) {
  const [small, setSmall] = useState(collapsed);
  function toggle() {
    const next = !small;
    setSmall(next);
    document.querySelector(".console")?.classList.toggle("is-collapsed", next);
    document.cookie = `${SIDEBAR_COOKIE}=${next ? "collapsed" : "expanded"}; path=/; max-age=31536000; samesite=lax`;
  }
  const label = small ? labels.expand : labels.collapse;
  return (
    <button type="button" className="sidebar-toggle" onClick={toggle} aria-label={label} title={label} aria-expanded={!small}>
      <ConsoleIcon name="menu" size={22} />
    </button>
  );
}
