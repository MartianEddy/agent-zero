"use client";

import { reportUrl } from "@/lib/result.mjs";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { ArrowRight, Download, ExternalLink, Link2, ListChecks, LoaderCircle, RotateCcw, Share2 } from "lucide-react";
import { toast } from "sonner";
import { safeEvidenceText, statusPresentation } from "@/app/investigate/presentation.mjs";
import { Breadcrumbs } from "@/components/workspace/Breadcrumbs";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useI18n } from "@/lib/i18n";
import { readOutcome } from "@/lib/outcome.mjs";
import { hostOf } from "@/lib/reasons.mjs";
import { useCase } from "@/lib/use-case";
import { canRetry as canRetryCase, failureKind } from "@/lib/wait.mjs";
import { BriefTab } from "./BriefTab";
import { ClaimResult } from "./ClaimResult";
import { EvidenceTab, type EvidenceFilter } from "./EvidenceTab";
import { FailurePanel } from "./FailurePanel";
import { MediaLightbox } from "./MediaLightbox";
import { MediaSummaryCard } from "./MediaSummaryCard";
import { MediaTab } from "./MediaTab";
import { relLabel } from "./labels";
import { buildCaseModel, citedEvidence } from "./model";
import { NotChecked } from "./NotChecked";
import { RelatedCases } from "./RelatedCases";
import { WaitingPanel } from "./WaitingPanel";
import { YouDecide } from "./YouDecide";

const subscribeNever = () => () => {};

export function CaseView({ id }: { id: string }) {
  const { t } = useI18n();
  const { investigation, results, lastChecked, error, loading, offline, paused, retry } = useCase(id);
  const [tab, setTab] = useState("summary");
  const [filter, setFilter] = useState<EvidenceFilter>("ALL");
  const [focus, setFocus] = useState<string | null>(null);
  const [viewer, setViewer] = useState<number | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const canShare = useSyncExternalStore(subscribeNever, () => typeof navigator.share === "function", () => false);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const sawRunning = useRef(false);

  const model = useMemo(() => (investigation ? buildCaseModel(investigation, results) : null), [investigation, results]);
  const finished = model?.finished ?? false;

  useEffect(() => {
    if (!focus || tab !== "evidence") return;
    const timer = window.setTimeout(() => {
      const element = document.getElementById(`evidence-${focus}`);
      element?.closest("details")?.setAttribute("open", "");
      element?.scrollIntoView({ behavior: "smooth", block: "center" });
      element?.focus?.({ preventScroll: true });
      setFocus(null);
    }, 80);
    return () => window.clearTimeout(timer);
  }, [focus, tab]);

  // When a case that was running finishes, announce it and move focus to the result heading, so
  // keyboard and screen-reader users land on the answer instead of on a panel that disappeared.
  useEffect(() => {
    if (!investigation) return;
    if (!finished) { sawRunning.current = true; return; }
    if (!sawRunning.current) return;
    sawRunning.current = false;
    setAnnouncement(t("wait.ready"));
    const timer = window.setTimeout(() => resultHeading.current?.focus(), 50);
    return () => window.clearTimeout(timer);
  }, [finished, investigation, t]);

  function cite(evidenceId: string) { setFilter("ALL"); setTab("evidence"); setFocus(evidenceId); }
  function openSources() { setFilter("ALL"); setTab("evidence"); window.setTimeout(() => document.getElementById("case-tabs")?.scrollIntoView({ block: "start" }), 0); }

  async function copyLink() {
    try { await navigator.clipboard.writeText(window.location.href); toast.success(t("case.link.copied"), { description: t("case.link.copied.desc") }); }
    catch { toast.error(t("case.link.fail"), { description: t("case.link.fail.desc") }); }
  }
  async function share() {
    try { await navigator.share({ title: t("case.share.title", { ref: investigation?.reference ?? "" }), url: window.location.href }); }
    catch (reason) { if (!(reason instanceof DOMException && reason.name === "AbortError")) toast.error(t("case.share.fail")); }
  }
  async function doRetry() {
    setRetrying(true);
    try { await retry(); toast.success(t("case.retry.ok")); }
    catch (reason) { toast.error(t("case.retry.fail"), { description: reason instanceof Error ? reason.message : undefined }); }
    finally { setRetrying(false); }
  }

  if (loading) return <WorkspaceShell><WorkspacePage><Skeleton className="mb-4 h-4 w-24" /><Skeleton className="mb-3 h-10 w-2/3" /><Skeleton className="mb-8 h-4 w-1/3" /><Skeleton className="h-64 w-full" /></WorkspacePage></WorkspaceShell>;

  if (!investigation || !model) {
    return (
      <WorkspaceShell><WorkspacePage>
        <Breadcrumbs items={[{ label: t("nav.cases"), href: "/investigations" }, { label: t("case.notfound.title") }]} />
        <Card><CardBody className="py-12 text-center">
          <h1 className="text-xl font-semibold">{t("case.notfound.title")}</h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted">{error || t("case.notfound.text")}</p>
          <div className="mt-6 flex flex-wrap justify-center gap-3"><Button asChild><Link href="/investigations">{t("case.back")}</Link></Button><Button asChild variant="outline"><Link href="/investigate">{t("nav.check")}</Link></Button></div>
        </CardBody></Card>
      </WorkspacePage></WorkspaceShell>
    );
  }

  const { completed } = model;
  const stopped = failureKind(investigation, results) !== null;
  const retryable = canRetryCase(investigation, results);
  const titleKey = completed ? "case.title.done" : stopped ? (investigation.status === "CANCELLED" ? "case.title.cancelled" : "case.title.stopped") : "case.title.running";
  const hasMedia = model.hasMedia;
  const keyAll = results ? model.claims.flatMap((claim) => { const f = results.findings.find((x) => x.claim_id === claim.id); return f ? citedEvidence(f, model.evidence).slice(0, 4) : []; }) : [];
  // One signal per site and relationship, so the same site never fills the row twice.
  const seenSignals = new Set<string>();
  const keyEvidence = keyAll.filter(({ item, relationship }) => { const mark = `${hostOf(item.source?.url ?? "") || item.id}|${relationship}`; if (seenSignals.has(mark)) return false; seenSignals.add(mark); return true; }).slice(0, 4);
  const sourcesRead = results ? results.sources.filter((source) => source.retrieval_status === "RETRIEVED").length : 0;
  const anyOutcome = results?.findings.some((f) => readOutcome(f.confidence_detail)) ?? false;
  const shareItems = results ? model.claims.flatMap((claim) => {
    const finding = results.findings.find((f) => f.claim_id === claim.id);
    if (!finding) return [];
    const outcome = readOutcome(finding.confidence_detail) as { headline: string; why: string } | null;
    const fallback = statusPresentation(finding.status) as { label: string; explanation: string };
    return [{ claim: safeEvidenceText(claim.text), headline: safeEvidenceText(outcome?.headline ?? fallback.label), why: safeEvidenceText(outcome?.why ?? fallback.explanation) }];
  }) : [];
  const allTechnical = results ? results.findings.length > 0 && results.findings.every((f) => (readOutcome(f.confidence_detail) as { technical: boolean } | null)?.technical) : false;

  return (
    <WorkspaceShell>
      <WorkspacePage>
        {results && finished && <a href="#result" className="sr-only focus:not-sr-only focus:mb-3 focus:inline-block focus:rounded-md focus:bg-ink focus:px-4 focus:py-3 focus:text-white">{t("case.skip")}</a>}
        <Breadcrumbs items={[{ label: t("nav.cases"), href: "/investigations" }, { label: investigation.reference }]} />
        <PageHeader eyebrow={t("case.eyebrow", { ref: investigation.reference })} title={t(titleKey)}
          description={lastChecked ? t("case.updated", { time: new Date(lastChecked).toLocaleTimeString() }) : undefined}
          actions={<>
            <Button variant="outline" size="sm" onClick={() => void copyLink()}><Link2 aria-hidden /> {t("case.copylink")}</Button>
            {canShare && <Button variant="outline" size="sm" onClick={() => void share()}><Share2 aria-hidden /> {t("case.share")}</Button>}
            {results && <Button asChild variant="outline" size="sm"><a href={reportUrl(investigation.id, "pdf")} download><Download aria-hidden /> {t("case.export")}</a></Button>}
            {finished && results && retryable && !stopped && <Button size="sm" variant="dark" disabled={retrying} onClick={() => void doRetry()}>{retrying ? <LoaderCircle className="animate-spin" aria-hidden /> : <RotateCcw aria-hidden />} {t("case.retry")}</Button>}
          </>} />

        <div className="sr-only" role="status" aria-live="polite">{announcement}</div>

        {!finished && <WaitingPanel investigation={investigation} results={results} offline={offline} paused={paused} lastChecked={lastChecked} />}
        {stopped && <FailurePanel investigation={investigation} results={results} retrying={retrying} onRetry={() => void doRetry()} />}
        {error && !offline && <Alert tone="error" className="mb-6">{error}</Alert>}

        {results && (
          <Tabs value={tab} onValueChange={setTab} id="case-tabs">
            <h2 id="result" ref={resultHeading} tabIndex={-1} className="sr-only">{t("case.title.done")}</h2>
            <TabsList className="max-w-full overflow-x-auto">
              <TabsTrigger value="summary">{t("case.tab.summary")}</TabsTrigger>
              <TabsTrigger value="evidence">{t("case.tab.evidence")}{results.sources.length ? ` (${results.sources.length})` : ""}</TabsTrigger>
              {hasMedia && <TabsTrigger value="media">{t("case.tab.media")}</TabsTrigger>}
              {finished && results.brief && <TabsTrigger value="brief">{t("case.tab.brief")}</TabsTrigger>}
            </TabsList>

            <TabsContent value="summary" className="grid gap-6">
              {hasMedia && <MediaSummaryCard investigation={investigation} model={model} onOpen={setViewer} />}
              {model.claims.length > 0 ? model.claims.map((claim) => (
                <ClaimResult key={claim.id} claim={claim} finding={results.findings.find((f) => f.claim_id === claim.id)} evidence={model.evidence} finished={finished} dateBasis={model.dateBasis} onCite={cite}
                  canRetry={retryable} retrying={retrying} onRetry={() => void doRetry()} />
              )) : (
                <Card><CardBody>
                  <h2 className="text-lg font-semibold">{hasMedia ? "Media review" : "Your request"}</h2>
                  <p className="mt-2 max-w-2xl leading-7 text-muted">{!finished ? "Agent 0 is looking at what you shared and working out what can be checked." : safeEvidenceText(results.brief?.summary ?? "A specific claim could not be identified. Share the exact statement, who or what it concerns, and any date or place.")}</p>
                </CardBody></Card>
              )}

              {keyEvidence.length > 0 && !allTechnical && (
                <section aria-labelledby="key-title">
                  <h2 id="key-title" className="mb-3 text-lg font-semibold">{t("case.signals")}</h2>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {keyEvidence.map(({ item, relationship }) => (
                      <Card key={item.id} className="flex flex-col p-4">
                        <p className="text-xs font-semibold text-muted">{item.source ? safeEvidenceText(results.sources.find((s) => s.id === item.source?.id)?.publisher || hostOf(item.source.url) || t("ev.role.other")) as string : t("ev.family.file")}</p>
                        <p className="mt-1.5 flex-1 text-sm leading-6 text-ink-soft">{safeEvidenceText(item.content).slice(0, 280)}{item.content.length > 280 ? "..." : ""}</p>
                        <div className="mt-2 flex flex-wrap items-center gap-x-4">
                          <button type="button" onClick={() => cite(item.id)} className="inline-flex min-h-11 w-fit items-center text-sm font-medium text-brand-ink hover:underline">{relLabel(t, relationship)}</button>
                          {item.source && <a href={item.source.url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 text-sm font-medium text-brand-ink hover:underline">{t("ev.open")} <ExternalLink className="size-3.5" aria-hidden /></a>}
                        </div>
                      </Card>
                    ))}
                  </div>
                </section>
              )}

              {finished && model.claims.length > 0 && (
                <Card><CardBody className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="flex items-center gap-2 text-lg font-semibold"><ListChecks className="size-4 text-muted" aria-hidden />{t("case.sources.title")}</h2>
                    <p className="mt-1 text-sm text-muted">{results.sources.length ? t("case.sources.summary", { read: sourcesRead, total: results.sources.length }) : t("case.sources.none")}</p>
                  </div>
                  {results.sources.length > 0 && <Button type="button" variant="outline" onClick={openSources}>{t("case.sources.see")} <ArrowRight aria-hidden /></Button>}
                </CardBody></Card>
              )}

              {finished && model.claims.length > 0 && (
                <NotChecked unopenedSources={model.unopenedSources} failedProviders={model.failedProviders} searchUnavailable={model.searchUnavailable} unretrieved={model.unretrieved}
                  sourcesTotal={results.sources.length} sourcesRetrieved={results.evidence_coverage.sources_retrieved} retrievalDisabled={model.retrievalDisabled}
                  hasMedia={hasMedia} limitations={[...model.limitations, ...model.unknowns.filter((item) => !item.startsWith("No additional unknowns"))]}
                  extra={[model.mediaNotice]} />
              )}

              {finished && completed && shareItems.length > 0 && !allTechnical && (
                <YouDecide investigationId={investigation.id} reference={investigation.reference} items={shareItems} onOpenSources={openSources} />
              )}

              {finished && model.claims.length > 0 && !anyOutcome && model.nextSteps.length > 0 && (
                <Card><CardBody>
                  <h2 className="font-semibold">{t("result.next")}</h2>
                  <ol className="mt-3 grid list-decimal gap-2 pl-5 text-sm leading-6 text-muted">{model.nextSteps.map((item) => <li key={item}>{item}</li>)}</ol>
                </CardBody></Card>
              )}

              {finished && <RelatedCases id={investigation.id} />}
            </TabsContent>

            <TabsContent value="evidence"><EvidenceTab results={results} model={model} filter={filter} onFilter={setFilter} /></TabsContent>
            {hasMedia && <TabsContent value="media"><MediaTab investigation={investigation} model={model} onOpen={setViewer} /></TabsContent>}
            {finished && results.brief && <TabsContent value="brief"><BriefTab results={results} model={model} /></TabsContent>}
          </Tabs>
        )}
        {hasMedia && <MediaLightbox items={model.viewer} index={viewer} onIndexChange={setViewer} onClose={() => setViewer(null)} />}
        {!results && !finished && <p className="text-sm text-muted">{t("case.waiting")}</p>}
      </WorkspacePage>
    </WorkspaceShell>
  );
}
