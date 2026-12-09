"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Check, Clock } from "lucide-react";
import type { Investigation, Results } from "@/app/investigate/types";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { buildStages, elapsedMs, expectationFor, formatElapsed, seenFrom, STAGE_KEYS } from "@/lib/wait.mjs";
import { cn } from "@/lib/utils";

type Stage = { key: string; state: "done" | "now" | "next"; n?: number };

/**
 * What the person sees while a case runs. Every line comes from real case data: the stages follow
 * the case status and what has been found so far, the clock counts from when the case was created,
 * and the bar drifts without filling, so it never pretends to know a percentage.
 */
export function WaitingPanel({ investigation, results, offline, paused, lastChecked }: {
  investigation: Investigation; results: Results | null; offline?: boolean; paused?: boolean; lastChecked?: string;
}) {
  const { t } = useI18n();
  const [furthest, setFurthest] = useState(0);
  const [now, setNow] = useState<number | null>(null);

  // The clock starts after hydration so the server and client render match, then ticks each second
  // while the tab is visible.
  useEffect(() => {
    const tick = () => { if (!document.hidden) setNow(Date.now()); };
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, []);

  const stages = buildStages(investigation.status, seenFrom(results), furthest) as Stage[];
  const nowIndex = stages.findIndex((stage) => stage.state === "now");
  const nowKey = nowIndex < 0 ? null : stages[nowIndex].key;
  const nowStageIndex = nowKey === null ? 0 : STAGE_KEYS.indexOf(nowKey);
  // Remember the furthest stage reached so the list never goes backwards (adjusting state during render).
  if (nowStageIndex > furthest) setFurthest(nowStageIndex);

  const current = stages[nowIndex] ?? stages[0];
  const label = (stage: Stage) => t(`wait.stage.${stage.key}`, stage.n === undefined ? undefined : { n: stage.n });
  const elapsed = now === null ? null : elapsedMs(investigation.created_at, now);
  const expectation = expectationFor(elapsed);
  const expectText = expectation === "usual" ? t("wait.expect") : expectation === "longer" ? t("wait.longer") : t("wait.muchlonger");
  const stateWord = (state: Stage["state"]) => t(state === "done" ? "wait.done" : state === "now" ? "wait.now" : "wait.next");

  return (
    <Card className="mb-6 min-h-[22rem] border-info-fg/20 bg-info-bg/40 sm:min-h-[19rem]">
      <CardBody>
        <div className="flex items-start gap-3">
          <Clock className="mt-1 size-5 shrink-0 text-info-fg" aria-hidden />
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-semibold">{t("wait.title")}</h2>
            {/* The one live region: it changes only when the stage changes, not every second. */}
            <p role="status" aria-live="polite" className="mt-0.5 text-base font-medium text-ink-soft">{label(current)}</p>
          </div>
          <p className="shrink-0 text-right font-mono text-sm tabular-nums text-muted" aria-hidden>{elapsed === null ? "0:00" : formatElapsed(elapsed)}</p>
        </div>

        <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-line-strong/60" aria-hidden>
          <div className="h-full w-1/4 rounded-full bg-info-fg motion-safe:animate-calm-slide motion-reduce:w-full motion-reduce:opacity-30" />
        </div>
        <p className="mt-3 text-sm text-muted">{t("wait.elapsed", { time: elapsed === null ? "0:00" : formatElapsed(elapsed) })}. {expectText}</p>

        <ol className="mt-5 grid gap-2.5" aria-label={t("wait.steps.label")}>
          {stages.map((stage) => (
            <li key={stage.key} aria-current={stage.state === "now" ? "step" : undefined} className="flex min-h-8 items-center gap-3">
              <span className={cn("grid size-6 shrink-0 place-items-center rounded-full border text-xs font-semibold",
                stage.state === "done" && "border-ok-fg bg-ok-fg text-white",
                stage.state === "now" && "border-info-fg bg-surface text-info-fg",
                stage.state === "next" && "border-line-strong bg-surface text-muted")}>
                {stage.state === "done" ? <Check className="size-3.5" aria-hidden /> : stage.state === "now" ? <span className="size-2 rounded-full bg-info-fg motion-safe:animate-pulse" aria-hidden /> : null}
              </span>
              <span className={cn("text-sm", stage.state === "next" ? "text-muted" : "font-medium text-ink")}>
                {label(stage)}<span className="sr-only">. {stateWord(stage.state)}</span>
              </span>
            </li>
          ))}
        </ol>

        <div className="mt-5 rounded-lg border border-info-fg/20 bg-surface/80 p-3.5 text-sm leading-6 text-ink-soft">
          <p className="font-medium">{t("wait.leave")}</p>
          <Link href="/investigations" className="mt-1 inline-flex min-h-11 items-center font-semibold text-brand-ink underline-offset-4 hover:underline">{t("wait.leave.link")}</Link>
        </div>

        {(offline || paused) && <p role="status" className="mt-3 text-sm text-mixed-fg">{offline ? t("wait.offline") : t("wait.paused")}</p>}
        {lastChecked && !offline && !paused && <p className="mt-3 text-xs text-muted">{t("wait.lastupdate", { time: new Date(lastChecked).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) })}</p>}
      </CardBody>
    </Card>
  );
}
