"use client";

import { useCallback, useEffect, useState } from "react";
import { readError } from "@/lib/api";
import { pollDelay, shouldPoll } from "@/lib/wait.mjs";
import type { Investigation, Results } from "@/app/investigate/types";

/**
 * Loads a case and keeps it fresh while it runs. Polls with backoff (3 s up to 15 s), slows down
 * after failures, pauses while the tab is hidden, refreshes at once when the tab returns, and stops
 * when the case reaches a final status.
 */
export function useCase(id: string) {
  const [investigation, setInvestigation] = useState<Investigation | null>(null);
  const [results, setResults] = useState<Results | null>(null);
  const [lastChecked, setLastChecked] = useState<string>("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);
  const [paused, setPaused] = useState(false);
  const [restart, setRestart] = useState(0);

  const refresh = useCallback(async () => {
    const [statusResponse, resultsResponse] = await Promise.all([
      fetch(`/api/investigations/${id}`, { cache: "no-store" }),
      fetch(`/api/investigations/${id}/results`, { cache: "no-store" }),
    ]);
    if (!statusResponse.ok) throw new Error(await readError(statusResponse));
    const current = (await statusResponse.json()) as Investigation;
    setInvestigation(current);
    setLastChecked(new Date().toISOString());
    if (resultsResponse.ok) setResults((await resultsResponse.json()) as Results);
    return current;
  }, [id]);

  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    let attempt = 0;
    let failures = 0;
    let running = false;
    let active = true;

    const schedule = () => {
      if (stopped || !active) return;
      const delay = pollDelay(attempt, { hidden: document.hidden, failures });
      setPaused(delay === null);
      if (delay === null) return; // resumes on visibilitychange
      timer = window.setTimeout(() => void tick(false), delay);
    };

    const tick = async (first: boolean) => {
      if (running || stopped) return;
      running = true;
      try {
        const current = await refresh();
        if (stopped) return;
        failures = 0;
        setOffline(false);
        setError("");
        active = shouldPoll(current.status);
      } catch (reason) {
        if (stopped) return;
        failures += 1;
        if (first) { setError(reason instanceof Error ? reason.message : "This case could not be loaded."); active = false; }
        else setOffline(true); // the case keeps running on the server: say so and keep trying
      } finally {
        running = false;
        attempt += 1;
        if (first && !stopped) setLoading(false);
      }
      schedule();
    };

    const onVisibility = () => {
      if (document.hidden) { if (timer !== undefined) window.clearTimeout(timer); setPaused(active); return; }
      if (!active || stopped) return;
      if (timer !== undefined) window.clearTimeout(timer);
      setPaused(false);
      void tick(false);
    };

    document.addEventListener("visibilitychange", onVisibility);
    void tick(restart === 0);
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refresh, restart]);

  const retry = useCallback(async () => {
    const response = await fetch(`/api/investigations/${id}`, { method: "POST" });
    if (!response.ok) throw new Error(await readError(response));
    setResults(null);
    await refresh();
    setRestart((value) => value + 1); // starts polling again for the new run
  }, [id, refresh]);

  return { investigation, results, lastChecked, error, loading, offline, paused, refresh, retry };
}
