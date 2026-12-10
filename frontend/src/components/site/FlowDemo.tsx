"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { CircleHelp, FileSearch, Link2, LoaderCircle, Pencil, Scale, Send } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const STEP_KEYS = ["h.flow.s1", "h.flow.s2", "h.flow.s3", "h.flow.s4"] as const;
type T = (key: string) => string;

function Window({ children, label, note }: { children: React.ReactNode; label: string; note: string }) {
  return (
    <div data-night className="overflow-hidden rounded-2xl border border-night-line bg-night-2 shadow-pop" role="img" aria-label={`${label}. ${note}`}>
      <div className="flex items-center justify-between gap-3 border-b border-night-line bg-night-3/60 px-4 py-2.5">
        <span className="flex gap-1.5" aria-hidden><span className="size-2.5 rounded-full bg-white/15" /><span className="size-2.5 rounded-full bg-white/15" /><span className="size-2.5 rounded-full bg-white/15" /></span>
        <span className="truncate text-caption text-white/60">{note}</span>
      </div>
      <div className="min-h-[300px] p-5 sm:p-6">{children}</div>
    </div>
  );
}

function ShareScreen({ t }: { t: T }) {
  return (
    <div className="grid gap-4">
      <p className="text-small font-semibold text-white">{t("h.flow.ask")}</p>
      <div className="rounded-lg border border-night-line bg-night p-4 text-[15px] leading-7 text-white/90">{t("h.flow.claim")}<span className="ml-0.5 inline-block h-5 w-px translate-y-1 animate-pulse bg-brand motion-reduce:animate-none" /></div>
      <div className="flex flex-wrap gap-2 text-caption text-white/60"><span className="rounded-full border border-night-line px-3 py-1">{t("h.flow.addmedia")}</span><span className="rounded-full border border-night-line px-3 py-1">{t("h.flow.paste")}</span></div>
      <div className="mt-2 flex justify-end"><span className="inline-flex items-center gap-2 rounded-md bg-brand px-4 py-2.5 text-small font-semibold text-ink">{t("h.flow.review")} <Send className="size-4" /></span></div>
    </div>
  );
}
function ReviewScreen({ t }: { t: T }) {
  return (
    <div className="grid gap-4">
      <p className="text-small font-semibold text-white">{t("h.flow.reviewtitle")}</p>
      <div className="rounded-lg border border-brand/40 bg-brand/5 p-4">
        <p className="eyebrow text-brand">{t("h.flow.claimkind")}</p>
        <p className="mt-1.5 text-[15px] leading-7 text-white">{t("h.flow.claim")}</p>
        <span className="mt-2 inline-flex items-center gap-1.5 text-caption text-white/60"><Pencil className="size-3" /> {t("h.flow.editable")}</span>
      </div>
      <p className="text-caption text-white/60">{t("h.flow.notstarted")}</p>
      <div className="mt-1 flex justify-end"><span className="inline-flex items-center gap-2 rounded-md bg-brand px-4 py-2.5 text-small font-semibold text-ink">{t("h.flow.confirm")}</span></div>
    </div>
  );
}
function ResearchScreen({ t }: { t: T }) {
  const rows = [
    { name: t("h.flow.r1"), tag: t("h.flow.r1t"), state: t("h.flow.read"), ok: true },
    { name: t("h.flow.r2"), tag: t("h.flow.r2t"), state: t("h.flow.read"), ok: true },
    { name: t("h.flow.r3"), tag: t("h.flow.r3t"), state: t("h.flow.lead"), ok: false },
  ];
  return (
    <div className="grid gap-4">
      <div className="flex items-center gap-3 text-small font-semibold text-white"><LoaderCircle className="size-4 animate-spin text-brand motion-reduce:animate-none" /> {t("h.flow.reading")}</div>
      <ul className="grid gap-2.5">
        {rows.map((row, index) => (
          <motion.li key={row.name} initial={{ opacity: 0, transform: "translateX(-10px)" }} animate={{ opacity: 1, transform: "translateX(0px)" }} transition={{ delay: 0.12 * index, duration: 0.25, ease: [0.23, 1, 0.32, 1] }} className="flex items-center gap-3 rounded-lg border border-night-line bg-night p-3">
            <FileSearch className="size-4 shrink-0 text-white/60" aria-hidden />
            <div className="min-w-0 flex-1"><p className="truncate text-small text-white">{row.name}</p><p className="text-caption text-white/60">{row.tag}</p></div>
            <span className={cn("rounded-full px-2.5 py-1 text-caption font-semibold", row.ok ? "bg-brand/15 text-brand" : "bg-amber/15 text-amber")}>{row.state}</span>
          </motion.li>
        ))}
      </ul>
    </div>
  );
}
function ResultScreen({ t }: { t: T }) {
  return (
    <div className="grid gap-4">
      <p className="text-small text-white/60">{t("h.flow.claim")}</p>
      <Badge tone="unknown" className="w-fit px-3 py-2 text-[13px]"><CircleHelp /> {t("h.flow.nee")}</Badge>
      <p className="text-small leading-6 text-white/80">{t("h.flow.rtext")}</p>
      <div className="flex items-center gap-3 rounded-lg border border-night-line bg-night p-3"><Scale className="size-4 text-brand" aria-hidden /><div className="text-small text-white">{t("h.flow.strength")}: <strong>{t("h.flow.low")}</strong></div><div className="ml-auto flex gap-1" aria-hidden>{[1, 2, 3].map((n) => <span key={n} className={cn("h-1.5 w-6 rounded-full", n === 1 ? "bg-brand" : "bg-night-line")} />)}</div></div>
      <div className="flex flex-wrap gap-2 text-caption"><span className="inline-flex items-center gap-1.5 rounded-full border border-night-line px-3 py-1.5 text-white/70"><Link2 className="size-3" /> knbs.or.ke</span><span className="inline-flex items-center gap-1.5 rounded-full border border-night-line px-3 py-1.5 text-white/70"><Link2 className="size-3" /> nation.africa</span></div>
    </div>
  );
}

/** Four steps on the left, what the person sees on the right. Auto-advances unless paused or reduced motion is on. */
export function FlowDemo() {
  const { t } = useI18n();
  const reduce = useReducedMotion();
  const [active, setActive] = useState(0);
  const [hold, setHold] = useState(false);

  useEffect(() => {
    if (reduce || hold) return;
    const timer = window.setTimeout(() => setActive((value) => (value + 1) % STEP_KEYS.length), 5200);
    return () => window.clearTimeout(timer);
  }, [active, hold, reduce]);

  const screens = [<ShareScreen key="s" t={t} />, <ReviewScreen key="r" t={t} />, <ResearchScreen key="x" t={t} />, <ResultScreen key="y" t={t} />];

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:items-center" onPointerEnter={() => setHold(true)} onPointerLeave={() => setHold(false)}>
      <ol className="grid gap-2">
        {STEP_KEYS.map((key, index) => (
          <li key={key}>
            <button type="button" onClick={() => setActive(index)} aria-current={active === index ? "step" : undefined}
              className={cn("relative w-full overflow-hidden rounded-xl border p-4 text-left transition-[background-color,border-color,box-shadow] duration-200 sm:p-5", active === index ? "border-line-strong bg-surface shadow-raised" : "border-transparent hover:bg-subtle")}>
              <div className="flex items-start gap-4">
                <span className={cn("grid size-8 shrink-0 place-items-center rounded-full font-mono text-small font-semibold transition-colors", active === index ? "bg-ink text-white" : "bg-subtle text-muted")}>{index + 1}</span>
                <div>
                  <h3 className="text-[15px] font-semibold text-ink">{t(`${key}.t`)}</h3>
                  <p className="mt-1 text-small text-muted">{t(`${key}.x`)}</p>
                </div>
              </div>
              {active === index && !reduce && !hold && <motion.span key={`${active}-bar`} className="absolute bottom-0 left-0 h-0.5 w-full origin-left bg-brand-ink" initial={{ transform: "scaleX(0)" }} animate={{ transform: "scaleX(1)" }} transition={{ duration: 5.2, ease: "linear" }} />}
            </button>
          </li>
        ))}
      </ol>
      <Window label={t(`h.flow.l${active + 1}`)} note={t("h.flow.demo")}>
        <AnimatePresence mode="wait">
          <motion.div key={active} initial={reduce ? false : { opacity: 0, transform: "translateY(8px)" }} animate={{ opacity: 1, transform: "translateY(0px)" }} exit={reduce ? undefined : { opacity: 0 }} transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}>{screens[active]}</motion.div>
        </AnimatePresence>
      </Window>
    </div>
  );
}
