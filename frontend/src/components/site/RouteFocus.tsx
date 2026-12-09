"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";

/** Skip link, translated. Targets the main landmark that every page renders as #content. */
export function SkipLink() {
  const { t } = useI18n();
  return <a href="#content" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-ink focus:px-4 focus:py-3 focus:text-white">{t("nav.skip")}</a>;
}

/**
 * After a client-side route change, moves focus to the page heading (or the main landmark) and
 * announces the new page title politely, so keyboard and screen-reader users do not stay stranded
 * on the link they pressed. Skipped on the first load and for in-page changes.
 */
export function RouteFocus() {
  const pathname = usePathname();
  const first = useRef(true);
  const { t } = useI18n();
  const tRef = useRef(t);
  useEffect(() => { tRef.current = t; }, [t]);
  const [announcement, setAnnouncement] = useState("");

  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const timer = window.setTimeout(() => {
      const heading = document.querySelector<HTMLElement>("main h1");
      const target = heading ?? document.getElementById("content");
      if (target) { if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1"); target.focus({ preventScroll: false }); }
      setAnnouncement(tRef.current("route.changed", { title: heading?.textContent?.trim() || document.title }));
    }, 50);
    return () => window.clearTimeout(timer);
  }, [pathname]);

  return <div className="sr-only" role="status" aria-live="polite">{announcement}</div>;
}
