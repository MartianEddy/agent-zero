"use client";

import { CircleCheck, CircleHelp, CircleX, LoaderCircle, MessageSquareQuote, Megaphone, RotateCcw, Scale, Wrench, type LucideIcon } from "lucide-react";
import { safeEvidenceText, statusPresentation } from "@/app/investigate/presentation.mjs";
import type { FindingStatus } from "@/app/investigate/types";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";
import { KIND_META, resultKind } from "@/lib/result.mjs";
import { cn } from "@/lib/utils";

export type Outcome = { code: string; headline: string; why: string; nextStep: string; technical: boolean } | null;

const ICONS: Record<string, LucideIcon> = { check: CircleCheck, cross: CircleX, scale: Scale, megaphone: Megaphone, question: CircleHelp, quote: MessageSquareQuote, wrench: Wrench };
const TONES: Record<string, string> = {
  ok: "border-ok-fg/30 bg-ok-bg/60 text-ok-fg",
  bad: "border-bad-fg/30 bg-bad-bg/60 text-bad-fg",
  mixed: "border-mixed-fg/30 bg-mixed-bg/60 text-mixed-fg",
  info: "border-info-fg/30 bg-info-bg/60 text-info-fg",
  unknown: "border-unknown-fg/25 bg-unknown-bg/70 text-unknown-fg",
  opinion: "border-opinion-fg/25 bg-opinion-bg/70 text-opinion-fg",
  // Our problem, not a verdict: dashed edge, warning colours, wrench icon.
  problem: "border-dashed border-mixed-fg/50 bg-mixed-bg/40 text-mixed-fg",
};

/**
 * The first thing a result shows: what kind of result it is (text, icon and colour together), the
 * plain headline, why, and the next step. A technical outcome is shown as a problem on our side,
 * with a retry, and never as a verdict.
 */
export function OutcomeBlock({ status, outcome, canRetry, retrying, onRetry }: {
  status: FindingStatus; outcome: Outcome; canRetry?: boolean; retrying?: boolean; onRetry?: () => void;
}) {
  const { t } = useI18n();
  const kind = resultKind(status, outcome) as keyof typeof KIND_META;
  const meta = KIND_META[kind];
  const Icon = ICONS[meta.icon] ?? CircleHelp;

  if (kind === "technical") {
    return (
      <div className={cn("rounded-lg border p-4 sm:p-5", TONES.problem)} data-kind="technical">
        <p className="flex items-center gap-2 text-sm font-semibold"><Icon className="size-4" aria-hidden />{t(meta.labelKey)}</p>
        <h3 className="mt-2 text-lg font-semibold leading-snug text-ink">{t("result.technical.title")}</h3>
        <p className="mt-1 max-w-2xl leading-7 text-ink-soft">{t("result.technical.body")}</p>
        {outcome?.why && <p className="mt-1 text-sm text-muted">{safeEvidenceText(outcome.why)}</p>}
        {canRetry && onRetry
          ? <Button className="mt-4" variant="dark" disabled={retrying} onClick={onRetry}>{retrying ? <LoaderCircle className="animate-spin" aria-hidden /> : <RotateCcw aria-hidden />}{t("result.technical.retry")}</Button>
          : <p className="mt-3 text-sm font-medium text-ink-soft">{t("result.technical.noretry")}</p>}
      </div>
    );
  }

  const explanation = (statusPresentation(status).explanation as string) ?? "";
  return (
    <div className={cn("rounded-lg border p-4 sm:p-5", TONES[meta.tone])} data-kind={kind}>
      <p className="flex items-center gap-2 text-sm font-semibold"><Icon className="size-4" aria-hidden />{t(meta.labelKey)}</p>
      {outcome ? (
        <>
          <h3 className="mt-2 text-xl font-semibold leading-snug text-ink">{safeEvidenceText(outcome.headline)}</h3>
          <p className="mt-1.5 max-w-2xl leading-7 text-ink-soft">{safeEvidenceText(outcome.why)}</p>
          {outcome.nextStep && <p className="mt-3 max-w-2xl text-sm leading-6 text-ink"><span className="font-semibold">{t("result.next")}:</span> {safeEvidenceText(outcome.nextStep)}</p>}
        </>
      ) : <p className="mt-2 max-w-2xl leading-7 text-ink-soft">{explanation}</p>}
    </div>
  );
}
