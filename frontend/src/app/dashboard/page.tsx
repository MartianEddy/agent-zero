"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore, type FormEvent, type KeyboardEvent } from "react";
import { ArrowRight, ArrowUpRight, Paperclip, RefreshCw, Smartphone } from "lucide-react";
import { Rise } from "@/components/motion/Rise";
import { CaseRow } from "@/components/workspace/CaseRow";
import { StateBadge } from "@/components/workspace/VerdictBadge";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { countByFilter, dayPart, isRunning, relativeTime } from "@/lib/cases.mjs";
import { WHATSAPP_CONTACT_URL } from "@/lib/contact";
import { useI18n } from "@/lib/i18n";
import { EXAMPLES } from "@/lib/i18n.mjs";
import { useAuthStatus } from "@/lib/use-auth";
import { useHistory } from "@/lib/use-history";
import { VERDICT_ORDER, verdictView } from "@/lib/verdict";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";

const subscribeNever = () => () => {};

export default function DashboardPage() {
  const router = useRouter();
  const id = useId();
  const { t, lang } = useI18n();
  const auth = useAuthStatus();
  const { items, error, loading, reload } = useHistory();
  const [claim, setClaim] = useState("");
  // The server has no clock for the visitor, so the greeting stays neutral until the browser takes over.
  const hour = useSyncExternalStore(subscribeNever, () => new Date().getHours(), () => null);
  const [announcement, setAnnouncement] = useState("");
  const hadRunning = useRef(false);

  const counts = useMemo(() => countByFilter(items ?? []), [items]);
  const running = useMemo(() => (items ?? []).filter(isRunning), [items]);
  const examples = EXAMPLES[lang] ?? EXAMPLES.en;

  // Say so when a case that was running finishes, for people using a screen reader.
  useEffect(() => {
    if (items === null) return;
    if (running.length > 0) { hadRunning.current = true; return; }
    if (hadRunning.current) { hadRunning.current = false; setAnnouncement(t("wait.ready")); }
  }, [items, running.length, t]);

  const stats = [
    { label: t("dash.stat.total"), value: counts.ALL },
    { label: t("dash.stat.done"), value: counts.DONE },
    { label: t("dash.stat.running"), value: counts.RUNNING },
    { label: t("dash.stat.attention"), value: counts.ATTENTION },
  ];

  function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = claim.trim();
    router.push(text ? `/investigate?q=${encodeURIComponent(text)}` : "/investigate");
  }
  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); }
  }

  const greeting = hour === null ? t("dash.greet.hello") : t(`dash.greet.${dayPart(hour)}`);
  const sub = auth === "in" ? t("dash.sub.in") : auth === "out" ? t("dash.sub.out") : auth === "off" ? t("dash.sub.off") : "";
  const first = running[0];

  return (
    <WorkspaceShell>
      <WorkspacePage>
        <PageHeader eyebrow={greeting} title={t("dash.title")} description={sub || undefined} />
        <div className="sr-only" role="status" aria-live="polite">{announcement}</div>

        <form onSubmit={start} className="mb-3 max-w-3xl rounded-2xl border border-line bg-surface p-3 shadow-raised transition-shadow focus-within:border-ink focus-within:ring-4 focus-within:ring-brand/40">
          <label htmlFor={id} className="sr-only">{t("dash.check.label")}</label>
          <Textarea id={id} rows={3} maxLength={20000} value={claim} onChange={(event) => setClaim(event.target.value)} onKeyDown={onKey} placeholder={t("dash.check.ph")} className="border-0 px-1 shadow-none focus:ring-0" />
          <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
            <Button asChild variant="ghost" size="sm"><Link href="/investigate"><Paperclip aria-hidden /> {t("dash.check.media")}</Link></Button>
            <Button type="submit">{t("dash.check.submit")} <ArrowRight aria-hidden /></Button>
          </div>
        </form>
        <div className="mb-8 max-w-3xl">
          <p className="text-xs text-faint">{t("dash.check.hint")}</p>
          <div role="group" aria-label={t("dash.examples")} className="mt-2 flex flex-wrap gap-2">
            {examples.map((example: string) => (
              <button key={example} type="button" onClick={() => setClaim(example)} className="min-h-11 max-w-full rounded-full border border-line-strong bg-surface px-3.5 py-2 text-left text-sm text-ink-soft transition-[background-color,transform] hover:bg-subtle active:scale-[.98] motion-reduce:transition-none">
                <span className="line-clamp-2">{example}</span>
              </button>
            ))}
          </div>
        </div>

        {first && (
          <Rise className="mb-8">
            <Card className="shadow-raised">
              <CardBody className="flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0">
                  <p className="mb-1.5 flex items-center gap-2 eyebrow text-brand-ink"><span className="relative flex size-2" aria-hidden><span className="absolute inline-flex size-full animate-ping rounded-full bg-brand-ink/40 motion-reduce:animate-none" /><span className="relative inline-flex size-2 rounded-full bg-brand-ink" /></span>{t("dash.continue.title")}</p>
                  <p className="headline line-clamp-2 break-words text-h3 sm:text-[1.5rem]">{safeEvidenceText(first.title || t("row.untitled")) as string}</p>
                  <p className="mt-1 text-sm text-muted">{t("dash.continue.text")}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-2"><StateBadge kind="active" /><span className="font-mono text-xs text-faint">{first.reference}</span><span className="text-xs text-faint">{relativeTime(first.created_at, lang)}</span></div>
                </div>
                <Button asChild variant="dark"><Link href={`/investigations/${encodeURIComponent(first.id)}`}>{t("dash.continue.open")} <ArrowRight aria-hidden /></Link></Button>
              </CardBody>
            </Card>
          </Rise>
        )}

        <section aria-label={t("dash.stats.label")} className="mb-8 grid grid-cols-2 overflow-hidden rounded-xl border border-line bg-surface shadow-card sm:grid-cols-4 sm:divide-x sm:divide-line">
          {stats.map((stat, index) => (
            <div key={stat.label} className={`px-5 py-4 ${index % 2 === 1 ? "border-l border-line sm:border-l-0" : ""} ${index > 1 ? "border-t border-line sm:border-t-0" : ""}`}>
              {loading ? <Skeleton className="h-9 w-10" /> : <Rise index={index}><p className="headline text-[2.25rem] tabular-nums">{error ? "-" : stat.value}</p></Rise>}
              <p className="mt-0.5 text-caption text-muted">{stat.label}</p>
            </div>
          ))}
        </section>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(260px,1fr)]">
          <Card className="overflow-hidden">
            <CardHeader className="pb-4"><CardTitle>{t("dash.recent")}</CardTitle><Link href="/investigations" className="inline-flex min-h-11 items-center text-sm font-medium text-brand-ink hover:underline">{t("dash.viewall")}</Link></CardHeader>
            <div className="divide-y divide-line border-t border-line" aria-busy={loading}>
              {loading && [0, 1, 2].map((key) => <div key={key} className="flex items-center gap-4 px-5 py-4"><Skeleton className="size-10" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-3/4" /><Skeleton className="h-3 w-1/3" /></div></div>)}
              {error && (
                <div className="px-5 py-8 text-center">
                  <p className="text-sm text-muted">{t("dash.error")}</p>
                  <Button className="mt-3" variant="outline" size="sm" onClick={reload}><RefreshCw aria-hidden />{t("error.retry")}</Button>
                </div>
              )}
              {items && items.length === 0 && (
                <div className="px-5 py-10 text-center">
                  <p className="font-medium">{t("dash.empty.title")}</p>
                  <p className="mx-auto mt-1 max-w-sm text-sm text-muted">{t("dash.empty.text")}</p>
                  <ul className="mx-auto mt-4 grid max-w-md gap-2">
                    {examples.map((example: string) => <li key={example}><Link href={`/investigate?q=${encodeURIComponent(example)}`} className="flex min-h-11 items-center justify-between gap-3 rounded-lg border border-line-strong px-3.5 py-2 text-left text-sm text-ink-soft transition-colors hover:bg-subtle"><span>{example}</span><ArrowRight className="size-4 shrink-0 text-faint" aria-hidden /></Link></li>)}
                  </ul>
                </div>
              )}
              {items?.slice(0, 6).map((item, index) => <Rise key={item.id} index={index}><CaseRow item={item} /></Rise>)}
            </div>
          </Card>

          <div className="grid content-start gap-6">
            <Card>
              <CardHeader><CardTitle>{t("dash.read.title")}</CardTitle><Link href="/methodology" className="inline-flex min-h-11 items-center text-sm font-medium text-brand-ink hover:underline">{t("dash.read.details")}</Link></CardHeader>
              <CardBody>
                <ul className="grid gap-3.5">
                  {VERDICT_ORDER.map((status) => { const view = verdictView(status); const Icon = view.icon; return (
                    <li key={status}><Badge tone={view.tone}><Icon aria-hidden />{view.label}</Badge><p className="mt-1.5 text-xs leading-5 text-muted">{view.meaning}</p></li>
                  ); })}
                </ul>
              </CardBody>
            </Card>
            <Card>
              <CardBody>
                <Smartphone className="mb-3 size-5 text-brand-ink" aria-hidden />
                <h2 className="font-semibold">{t("dash.wa.title")}</h2>
                <p className="mt-1.5 text-sm leading-6 text-muted">{t("dash.wa.text")}</p>
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <Button asChild size="sm" variant="dark"><a href={WHATSAPP_CONTACT_URL} target="_blank" rel="noopener noreferrer">{t("dash.wa.open")} <ArrowUpRight aria-hidden /></a></Button>
                  <Link href="/whatsapp" className="inline-flex min-h-11 items-center text-sm font-medium text-brand-ink hover:underline">{t("dash.wa.how")}</Link>
                </div>
              </CardBody>
            </Card>
          </div>
        </div>
      </WorkspacePage>
    </WorkspaceShell>
  );
}
