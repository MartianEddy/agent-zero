"use client";

import { useCallback, useEffect, useState } from "react";
import type { HistoryItem } from "@/lib/api";
import { isRunning } from "@/lib/cases.mjs";

/**
 * The signed-in person's (or this browser's) cases. While any case is still running the list is
 * refreshed quietly every few seconds, so a status chip changes without a reload.
 */
export function useHistory(pollMs = 8000) {
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [error, setError] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/investigations/history", { cache: "no-store" })
      .then((response) => { if (!response.ok) throw new Error(); return response.json() as Promise<HistoryItem[]>; })
      .then((data) => { if (!cancelled) { setItems(data); setError(false); } })
      .catch(() => { if (!cancelled) setError(true); });
    return () => { cancelled = true; };
  }, [tick]);

  const running = items?.some(isRunning) ?? false;
  useEffect(() => {
    if (!running || pollMs <= 0) return;
    const timer = window.setInterval(() => { if (!document.hidden) setTick((value) => value + 1); }, pollMs);
    return () => window.clearInterval(timer);
  }, [running, pollMs]);

  const reload = useCallback(() => { setError(false); setItems(null); setTick((value) => value + 1); }, []);
  return { items, error: error && items === null, loading: items === null && !error, reload };
}
