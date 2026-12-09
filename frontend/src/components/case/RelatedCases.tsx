"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Network } from "lucide-react";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import { Card, CardBody } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { loadRelated } from "@/lib/graph-client";
import { relatedMatchWords } from "@/lib/graph-logic.mjs";
import type { RelatedData } from "@/lib/graph-types";

export function RelatedCases({ id }: { id: string }) {
  const [data, setData] = useState<RelatedData | "unavailable" | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadRelated(id, controller.signal).then(setData).catch(() => undefined);
    return () => controller.abort();
  }, [id]);

  return (
    <Card><CardBody>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold"><Network className="size-4 text-faint" aria-hidden />Related cases</h2>
        <Link href="/graph" className="text-sm font-medium text-brand-ink hover:underline">See all connections</Link>
      </div>
      {data === null && <div className="mt-3 grid gap-2" aria-busy="true"><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" /></div>}
      {data === "unavailable" && <p className="mt-2 text-sm leading-6 text-muted">Related cases cannot be shown right now. Everything else on this page is unaffected.</p>}
      {data && data !== "unavailable" && data.items.length === 0 && <p className="mt-2 text-sm leading-6 text-muted">No related cases yet. Cases of yours that share sources or wording with this one will appear here.</p>}
      {data && data !== "unavailable" && data.items.length > 0 && (
        <>
          <p className="mt-2 text-sm text-muted">Your other cases that share sources or wording with this one. A match is a pointer to look, not a result.</p>
          <ul className="mt-3 grid gap-2">
            {data.items.map((item) => (
              <li key={item.id}>
                <Link href={`/investigations/${encodeURIComponent(item.id)}`} className="block rounded-md border border-line p-3 transition-colors hover:bg-subtle">
                  <span className="flex flex-wrap items-center justify-between gap-2"><span className="font-mono text-xs font-semibold text-brand-ink">{item.reference}</span><span className="text-xs text-muted">{relatedMatchWords(item.score) as string}</span></span>
                  {item.reasons.length > 0 && <span className="mt-1 block text-sm leading-6 text-ink-soft">{item.reasons.slice(0, 2).map((reason) => safeEvidenceText(reason.text) as string).join(". ")}</span>}
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </CardBody></Card>
  );
}
