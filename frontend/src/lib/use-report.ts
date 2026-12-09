"use client";

import { useEffect, useState } from "react";
import { interpretProbe, reportProbeUrl } from "@/lib/result.mjs";

// The evidence report route is being added to the API and may answer 404 until then. The button is
// hidden unless a probe says the report exists. One probe per case per page visit.
const known = new Map<string, boolean>();

export function useReportAvailable(id: string, enabled: boolean): boolean {
  const [available, setAvailable] = useState<boolean>(() => known.get(id) ?? false);
  useEffect(() => {
    if (!enabled) return;
    if (known.has(id)) return;
    const controller = new AbortController();
    fetch(reportProbeUrl(id), { cache: "no-store", signal: controller.signal })
      .then((response) => {
        const ok = interpretProbe(response.status) === "available";
        known.set(id, ok);
        setAvailable(ok);
      })
      .catch(() => { /* network trouble is not proof the route is missing; stay hidden for now */ });
    return () => controller.abort();
  }, [id, enabled]);
  return available;
}
