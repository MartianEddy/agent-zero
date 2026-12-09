import { ArrowDown, Check, X } from "lucide-react";
import type { Evidence } from "@/app/investigate/types";
import { excerptAround, highlightSegments } from "@/lib/outcome.mjs";
import type { CitedEvidence } from "./model";

function sourceHost(item: Evidence): string {
  const url = item.source?.url;
  if (!url) return "Source";
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return "Source"; }
}

type Side = { title: string; tone: "for" | "against"; items: CitedEvidence[] };

function Passage({ item, claim, onCite }: { item: Evidence; claim: string; onCite: (id: string) => void }) {
  const parts = highlightSegments(excerptAround(item.content, claim), claim) as { text: string; match: boolean }[];
  return (
    <li className="rounded-md border border-line bg-surface p-3">
      <p className="text-xs font-medium text-muted">{sourceHost(item)}</p>
      <p className="mt-1 text-sm leading-6 text-ink-soft">
        {parts.map((part, index) => part.match
          ? <mark key={index} className="rounded bg-mixed-bg px-0.5 font-semibold text-ink">{part.text}</mark>
          : <span key={index}>{part.text}</span>)}
      </p>
      <button type="button" onClick={() => onCite(item.id)} className="mt-1 inline-flex min-h-11 items-center gap-1 text-sm font-medium text-brand-ink hover:underline">
        Open the full passage<ArrowDown className="size-3" aria-hidden />
      </button>
    </li>
  );
}

/** What backs the claim and what challenges it, side by side, with the shared words marked. */
export function EvidenceSplit({ claim, cited, onCite }: { claim: string; cited: CitedEvidence[]; onCite: (id: string) => void }) {
  const sides: Side[] = [
    { title: "What supports it", tone: "for", items: cited.filter((c) => c.relationship === "SUPPORTS") },
    { title: "What challenges it", tone: "against", items: cited.filter((c) => c.relationship === "CONTRADICTS") },
  ];
  if (sides.every((side) => side.items.length === 0)) return null;
  return (
    <div className="grid gap-4 sm:grid-cols-2" aria-label="Evidence for and against">
      {sides.map((side) => (
        <section key={side.title} aria-labelledby={`split-${side.tone}`}>
          <h3 id={`split-${side.tone}`} className="flex items-center gap-2 text-sm font-semibold">
            {side.tone === "for" ? <Check className="size-4 text-ok-fg" aria-hidden /> : <X className="size-4 text-bad-fg" aria-hidden />}
            {side.title}
          </h3>
          {side.items.length === 0
            ? <p className="mt-2 text-sm text-muted">{side.tone === "for" ? "No retrieved passage supports it." : "No retrieved passage challenges it."}</p>
            : <ul className="mt-2 grid gap-2">{side.items.map(({ item }) => <Passage key={item.id} item={item} claim={claim} onCite={onCite} />)}</ul>}
        </section>
      ))}
    </div>
  );
}
