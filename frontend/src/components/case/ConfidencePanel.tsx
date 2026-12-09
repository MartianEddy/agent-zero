"use client";

import { ChevronDown } from "lucide-react";
import type { Finding } from "@/app/investigate/types";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import {
  driverSentence, intervalSentence, normalizeConfidenceDetail, strengthSentence, strengthWords, tierLabel, weightWords,
} from "@/lib/confidence.mjs";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const LEGACY_LEVEL = { LOW: 1, MEDIUM: 2, HIGH: 3 } as const;

const SHOW_INTERVAL = false;

function IntervalBar({ interval, point }: { interval: [number, number]; point: number | null }) {
  const low = Math.round(interval[0] * 100);
  const high = Math.round(interval[1] * 100);
  return (
    <figure className="mt-4">
      <div role="img" aria-label={`Plausible range from ${low} to ${high} on a scale from 0, sources challenge the claim, to 100, sources back the claim.`} className="relative h-3 rounded-full bg-line-strong">
        <div className="absolute inset-y-0 rounded-full bg-brand-ink/80" style={{ left: `${low}%`, width: `${Math.max(2, high - low)}%` }} />
        {point !== null && <div className="absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-ink" style={{ left: `${Math.round(point * 100)}%` }} />}
      </div>
      <div className="mt-1.5 flex justify-between text-xs text-faint" aria-hidden><span>0 Challenges the claim</span><span>Backs the claim 100</span></div>
      <figcaption className="mt-2 text-sm leading-6 text-muted">{intervalSentence(interval) as string}</figcaption>
    </figure>
  );
}

/** Verdict strength in plain words, with the number second. Renders well when `confidence_detail` is absent. */
export function ConfidencePanel({ finding, hideRationale = false }: { finding: Finding; hideRationale?: boolean }) {
  const { t } = useI18n();
  const d = normalizeConfidenceDetail(finding.confidence_detail) as null | { score: number | null; interval: [number, number] | null; pTrue: number | null; drivers: { group: string; direction: "SUPPORTS" | "CONTRADICTS"; weight: number; tier: string | null }[]; groupsFor: number; groupsAgainst: number };
  const legacy = finding.evidence_confidence;
  const words = strengthWords(d?.score ?? null, legacy) as string | null;
  const noScore = d !== null && d.score === null;
  if (!words && !noScore) return null;
  const level = d?.score != null ? (d.score >= 80 ? 3 : d.score >= 60 ? 2 : 1) : legacy ? LEGACY_LEVEL[legacy] : 0;

  return (
    <div className="rounded-lg border border-line p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="text-sm font-semibold">{t("conf.strength", { words: words ? t(`conf.${words.toLowerCase()}`) : t("conf.nostrength") })}</p>
        {words && <div className="flex gap-1" aria-hidden>{[1, 2, 3].map((n) => <span key={n} className={cn("h-1.5 w-7 rounded-full", n <= level ? "bg-brand-ink" : "bg-line-strong")} />)}</div>}
        {d?.score != null && <p className="ml-auto text-sm text-muted"><span className="font-mono text-base font-semibold text-ink">{d.score}</span> {t("conf.out")}</p>}
      </div>
      {words && <p className="mt-2 text-sm leading-6 text-muted">{words ? t(`conf.sentence.${words.toLowerCase()}`) : (strengthSentence(words) as string)}</p>}
      {noScore && <p className="mt-2 text-sm leading-6 text-muted">{t("conf.noscore")}</p>}
      {!hideRationale && finding.confidence_rationale && <p className="mt-2 text-sm leading-6 text-muted">{safeEvidenceText(finding.confidence_rationale)}</p>}
      {/* The range is not shown yet: measured against its own point estimate it was consistent in
          only 77% of random cases (docs/architecture/algorithms/confidence-model.md). Showing a
          range we cannot stand behind would claim precision we do not have. The API still
          returns it, and this line comes back when the interval is replaced. */}
      {SHOW_INTERVAL && d?.interval && <IntervalBar interval={d.interval} point={d.pTrue} />}

      {d && d.drivers.length > 0 && (
        <details className="group mt-4 rounded-md border border-line bg-bg">
          <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 px-3 text-sm font-medium text-ink [&::-webkit-details-marker]:hidden">
            {t("conf.why")}
            <ChevronDown className="size-4 text-faint transition-transform group-open:rotate-180" aria-hidden />
          </summary>
          <div className="border-t border-line px-3 py-3">
            <p className="text-sm text-muted">Source groups that moved the result most. Sources that copy each other count once.</p>
            <ul className="mt-3 grid gap-2">
              {d.drivers.map((driver, index) => (
                <li key={`${driver.group}-${index}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 text-sm">
                  <span className="text-ink-soft">{driverSentence(driver) as string} <span className="text-faint">{tierLabel(driver.tier) as string}.</span></span>
                  <span className="text-xs text-muted">{weightWords(driver.weight) as string} ({driver.weight.toFixed(1)})</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-faint">{d.groupsFor} backing and {d.groupsAgainst} challenging source group{d.groupsFor + d.groupsAgainst === 1 ? "" : "s"}.</p>
          </div>
        </details>
      )}
      <p className="mt-3 text-sm leading-6 text-muted">{t("conf.disclaimer")}</p>
    </div>
  );
}
