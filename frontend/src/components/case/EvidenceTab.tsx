"use client";

import { ExternalLink, FileSearch } from "lucide-react";
import {
  aiDeclarationCopy, provenancePresentation, publicationDateLabel, safeEvidenceText,
  technicalMetadata, visualObservations,
} from "@/app/investigate/presentation.mjs";
import type { Evidence, Results, Source } from "@/app/investigate/types";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { groupBySite, reasonList, sourceFailureKey } from "@/lib/reasons.mjs";
import { cn } from "@/lib/utils";
import { relLabel } from "./labels";
import type { CaseModel } from "./model";

export type EvidenceFilter = "ALL" | "SUPPORTS" | "CONTRADICTS" | "CONTEXT";
const FILTERS: EvidenceFilter[] = ["ALL", "SUPPORTS", "CONTRADICTS", "CONTEXT"];
const ROLES = new Set(["PRIMARY", "AUTHORITATIVE", "INDEPENDENT", "DERIVATIVE", "SECONDARY"]);

export function EvidenceCard({ item, relationship, showSourceLink = true }: { item: Evidence; relationship?: string; showSourceLink?: boolean }) {
  const { t } = useI18n();
  const isMetadata = item.method === "MEDIA_TECHNICAL_METADATA" || item.method === "MEDIA_METADATA";
  const metadata = isMetadata ? (technicalMetadata(item.content) as [string, string][]) : [];
  const observations = item.method === "MEDIA_VISUAL_OBSERVATION" ? (visualObservations(item.content) as { observation: string }[]) : [];
  const provenance = item.method === "MEDIA_PROVENANCE" ? provenancePresentation(item.provenance?.status) : null;
  const family = item.source ? t("ev.family.source") : item.method === "MEDIA_PROVENANCE" ? t("ev.family.origin") : isMetadata ? t("ev.family.file") : item.method === "MEDIA_VISUAL_OBSERVATION" ? t("ev.family.see") : t("ev.family.other");
  const notes = reasonList([item.limitations]);
  return (
    <article id={`evidence-${item.id}`} className="scroll-mt-24 rounded-lg border border-line bg-bg p-4 target:ring-2 target:ring-brand-ink">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wider text-faint">{family}</span>
        {relationship && <Badge tone={relationship === "SUPPORTS" ? "ok" : relationship === "CONTRADICTS" ? "bad" : "neutral"}>{relLabel(t, relationship)}</Badge>}
      </div>
      <div className="text-sm leading-6 text-ink-soft">
        {isMetadata ? (metadata.length ? <dl className="grid gap-1.5 sm:grid-cols-2">{metadata.map(([label, value]) => <div key={label}><dt className="text-xs text-faint">{label}</dt><dd>{value}</dd></div>)}</dl> : <p>{t("ev.card.nometa")}</p>)
          : item.method === "MEDIA_VISUAL_OBSERVATION" ? (observations.length ? observations.map((o, i) => <p key={i}>{o.observation}</p>) : <p>{t("ev.card.novisual")}</p>)
          : provenance ? <p>{provenance.explanation as string} {aiDeclarationCopy(item.provenance?.ai_disclosures ?? []) as string}</p>
          : <p>{safeEvidenceText(item.content)}</p>}
      </div>
      {item.source && (
        <dl className="mt-3 grid gap-x-6 gap-y-1 border-t border-line pt-3 text-xs text-muted sm:grid-cols-2">
          <div className="flex gap-2"><dt className="text-faint">{t("ev.published")}</dt><dd>{item.published_date ? ((publicationDateLabel(item.published_date) as string | null) || item.published_date) : t("ev.published.none")}{item.is_stale === true ? t("ev.outdated") : ""}</dd></div>
          <div className="flex gap-2"><dt className="text-faint">{t("ev.check")}</dt><dd>{item.excerpt_validated ? t("ev.check.yes") : t("ev.check.no")}</dd></div>
        </dl>
      )}
      {notes.length > 0 && <ul className="mt-2 grid gap-1 text-xs text-muted">{notes.map((note) => <li key={note.id}>{note.key ? t(note.key) : safeEvidenceText(note.text ?? "") as string}</li>)}</ul>}
      {showSourceLink && item.source && <a className="mt-3 inline-flex min-h-11 items-center gap-1 text-sm font-medium text-brand-ink hover:underline" href={item.source.url} target="_blank" rel="noopener noreferrer">{t("ev.open")} <ExternalLink className="size-3.5" aria-hidden /></a>}
    </article>
  );
}

/** One card per site. Passages from every page of that site are grouped here, with the extras behind an expand. */
function SiteCard({ host, group, evidence, relationships, allSources, lane }: {
  host: string; group: Source[]; evidence: Evidence[]; relationships: Results["source_relationships"]; allSources: Source[]; lane: "RECENT" | "HISTORICAL" | "OTHER";
}) {
  const { t } = useI18n();
  const ids = new Set(group.map((source) => source.id));
  const primary = group.find((source) => source.retrieval_status === "RETRIEVED") ?? group[0];
  const passages = evidence.filter((item) => item.source && ids.has(item.source.id));
  const related = relationships.filter((r) => ids.has(r.source_id) || ids.has(r.related_source_id));
  const anyRead = group.some((source) => source.retrieval_status === "RETRIEVED");
  const allFailed = group.every((source) => source.retrieval_status === "FAILED");
  const unread = group.filter((source) => sourceFailureKey(source));
  const submitted = group.some((source) => source.discovery_method === "SUBMITTED_URL");
  const proposed = group.some((source) => source.discovery_method === "MODEL_PROPOSED");
  const relevant = [...new Set(group.flatMap((source) => source.authoritative_for))];
  const [first, ...rest] = passages;
  return (
    <Card className="p-4 shadow-card sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium text-faint">{safeEvidenceText(primary.publisher || primary.domain || host)}</p>
          <h4 className="mt-0.5 break-words text-[15px] font-semibold leading-snug">{safeEvidenceText(primary.title || primary.url)}</h4>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {lane !== "OTHER" && <Badge tone="info">{t(`ev.lane.${lane}`)}</Badge>}
          <Badge>{t(ROLES.has(primary.source_role) ? `ev.role.${primary.source_role}` : "ev.role.other")}</Badge>
          <Badge tone={anyRead ? "ok" : allFailed ? "bad" : "mixed"}>{anyRead ? t("ev.status.read") : allFailed ? t("ev.status.failed") : t("ev.status.lead")}</Badge>
          {passages.length > 0 && <Badge tone="neutral">{t("ev.passages", { n: passages.length })}</Badge>}
        </div>
      </div>
      <p className="mt-2 text-xs text-muted">{primary.published_at ? t("ev.pub", { date: (publicationDateLabel(primary.published_at) as string | null) ?? t("ev.pub.nodate") }) : t("ev.pub.none")}{primary.author ? ` · ${safeEvidenceText(primary.author)}` : ""}</p>
      {submitted && <p className="mt-2 text-xs text-muted">{t("ev.submitted")}</p>}
      {proposed && <p className="mt-2 text-xs text-muted">{t("ev.proposed")}</p>}
      {unread.length > 0 && (
        <ul className="mt-2 grid gap-1 text-sm text-ink-soft">
          {unread.map((source) => <li key={source.id} className="rounded-md bg-mixed-bg/50 px-3 py-2">{group.length > 1 && <span className="block text-xs text-muted">{safeEvidenceText(source.title || source.url)}</span>}{t("src.why", { reason: t(sourceFailureKey(source) as string) })}</li>)}
        </ul>
      )}
      {relevant.length > 0 && <p className="mt-2 text-xs text-muted">{t("ev.relevant", { text: safeEvidenceText(relevant.join("; ")) })}</p>}
      {related.length > 0 && <ul className="mt-2 grid gap-0.5 text-xs text-muted" aria-label={t("ev.rels")}>{related.map((r, i) => { const otherId = ids.has(r.source_id) ? r.related_source_id : r.source_id; const other = allSources.find((s) => s.id === otherId); return <li key={i}>{relLabel(t, r.relationship)}: {other ? safeEvidenceText(other.title || other.domain || t("ev.related")) : t("ev.related")}</li>; })}</ul>}
      <div className="mt-3 grid gap-3">
        {first ? <EvidenceCard item={first} relationship={first.claim_links[0]?.relationship} showSourceLink={false} />
          : unread.length === 0 && <p className="text-sm text-muted">{t("ev.nopassage")}</p>}
        {rest.length > 0 && (
          <details className="group rounded-lg border border-line">
            <summary className="flex min-h-11 cursor-pointer list-none items-center px-3 text-sm font-medium text-brand-ink [&::-webkit-details-marker]:hidden">{t("ev.passages.more", { n: rest.length })}</summary>
            <div className="grid gap-3 border-t border-line p-3">{rest.map((item) => <EvidenceCard key={item.id} item={item} relationship={item.claim_links[0]?.relationship} showSourceLink={false} />)}</div>
          </details>
        )}
      </div>
      {group.length > 1 ? (
        <details className="mt-3 rounded-lg border border-line">
          <summary className="flex min-h-11 cursor-pointer list-none items-center px-3 text-sm font-medium text-ink-soft [&::-webkit-details-marker]:hidden">{t("ev.pages", { n: group.length })}</summary>
          <ul className="grid gap-1 border-t border-line p-3 text-sm">{group.map((source) => <li key={source.id}><a className="inline-flex min-h-11 items-center gap-1 break-all font-medium text-brand-ink hover:underline" href={source.url} target="_blank" rel="noopener noreferrer">{safeEvidenceText(source.title || source.url)} <ExternalLink className="size-3.5 shrink-0" aria-hidden /></a></li>)}</ul>
        </details>
      ) : (
        <a className="mt-3 inline-flex min-h-11 items-center gap-1 text-sm font-medium text-brand-ink hover:underline" href={primary.url} target="_blank" rel="noopener noreferrer">{t("ev.open")} <ExternalLink className="size-3.5" aria-hidden /></a>
      )}
    </Card>
  );
}

export function EvidenceTab({ results, model, filter, onFilter }: { results: Results; model: CaseModel; filter: EvidenceFilter; onFilter: (filter: EvidenceFilter) => void }) {
  const { t } = useI18n();
  const passes = (item: Evidence) => {
    if (filter === "ALL") return true;
    const links = item.claim_links.map((l) => l.relationship);
    if (filter === "SUPPORTS") return links.includes("SUPPORTS");
    if (filter === "CONTRADICTS") return links.includes("CONTRADICTS");
    return links.some((v) => ["CONTEXTUALIZES", "MENTIONS", "UNKNOWN"].includes(v));
  };
  const filtered = model.evidence.filter(passes);
  const sourceEvidence = filtered.filter((item) => Boolean(item.source));
  const other = filtered.filter((item) => !item.source && !item.media_asset);
  const hasOther = model.evidence.some((item) => !item.source && !item.media_asset);
  const coverage = results.evidence_coverage;
  const allRetrieved = results.sources.length > 0 && results.sources.every((s) => s.retrieval_status === "RETRIEVED");
  const names = (list: string[]) => list.join(", ");

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">{allRetrieved ? t("ev.title.read") : t("ev.title.found")}</h2>
        <div role="group" aria-label={t("ev.filter.label")} className="flex flex-wrap gap-2">
          {FILTERS.map((item) => (
            <button key={item} type="button" aria-pressed={filter === item} onClick={() => onFilter(item)}
              className={cn("min-h-11 rounded-full border border-line-strong bg-surface px-4 text-sm font-semibold text-muted transition-[background-color,transform] hover:bg-subtle active:scale-[.98] motion-reduce:transition-none", filter === item && "border-ink bg-ink text-white hover:bg-ink")}>
              {t(`ev.f.${item}`)}
            </button>
          ))}
        </div>
      </div>

      <p className="text-sm leading-6 text-muted">
        {model.searchedProviders.length ? `${t("ev.intro.searched", { names: model.searchedProviders.join(", ") })} ` : `${t("ev.intro.notyet")} `}
        {model.lanes.length ? `${t("ev.intro.lanes", { lanes: model.lanes.join(", ") })} ` : `${t("ev.intro.official")} `}
        {t("ev.intro.leads")}
      </p>
      {model.readerFailureKey && <Alert tone="warn">{t(model.readerFailureKey)}</Alert>}
      {model.failedProviders.length > 0 && results.sources.length > 0 && <Alert tone="warn">{t("ev.alert.providers", { failed: names(model.failedProviders), ok: names(model.searchedProviders) || t("ev.providers.fallback") })}</Alert>}
      {!model.retrievalDisabled && model.unretrieved > 0 && <Alert tone="info">{coverage.sources_retrieved === 0 ? t("ev.alert.noneopened") : t("ev.alert.someleads")}</Alert>}
      {model.retrievalDisabled && <Alert tone="info">{t("ev.alert.disabled")}</Alert>}

      {results.sources.length > 0 ? model.sourceGroups.map((group) => (
        <section key={group.lane} className="grid gap-3" aria-label={t(`ev.group.${group.lane}`)}>
          <h3 className="text-sm font-semibold uppercase tracking-wider text-faint">{t(`ev.group.${group.lane}`)}</h3>
          {(groupBySite(group.sources) as { host: string; sources: Source[] }[]).map((site) => (
            <SiteCard key={site.host} host={site.host} group={site.sources} evidence={sourceEvidence} relationships={results.source_relationships} allSources={results.sources} lane={group.lane} />
          ))}
        </section>
      )) : (
        <Card className="flex items-start gap-3 p-5 text-sm text-muted">
          <FileSearch className="mt-0.5 size-5 shrink-0 text-faint" aria-hidden />
          <p>{!model.finished ? t("ev.empty.progress") : model.searchUnavailable ? t("ev.empty.searchfail", { names: names(model.failedProviders) }) : t("ev.empty.none")}</p>
        </Card>
      )}

      {hasOther && (
        <section className="grid gap-3" aria-label={t("ev.other.title")}>
          <h3 className="text-sm font-semibold uppercase tracking-wider text-faint">{t("ev.other.title")}</h3>
          {other.length ? other.map((item) => <EvidenceCard key={item.id} item={item} relationship={item.claim_links[0]?.relationship} />) : <p className="text-sm text-muted">{t("ev.other.none")}</p>}
        </section>
      )}
    </div>
  );
}
