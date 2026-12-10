import {
  findingEvidenceReferences, presentedLimitations, recommendedNextSteps, relativeDateBasis,
  sourceResearchLane, unknownsFromResults, visualAnalysisNotice,
} from "@/app/investigate/presentation.mjs";
import type { Evidence, Finding, Investigation, Results, Source } from "@/app/investigate/types";
import { ACTIVE_STATUSES } from "@/lib/api";
import { isShowableMediaEvidence, previewAvailable as isPreviewAvailable, viewerItems } from "@/lib/media.mjs";
import { hostOf, sourceFailureKey } from "@/lib/reasons.mjs";

export type CitedEvidence = { item: Evidence; relationship: string };

export function citedEvidence(finding: Finding, evidence: Evidence[]): CitedEvidence[] {
  const links = findingEvidenceReferences(finding, evidence) as Evidence[];
  const byId = new Map(links.map((item) => [item.id, item]));
  return finding.evidence_ids.flatMap((id) => {
    const item = byId.get(id);
    if (!item) return [];
    const relationship = item.claim_links.find((link) => link.claim_id === finding.claim_id)?.relationship;
    return [{ item, relationship: relationship ?? "UNKNOWN" }];
  });
}

export function buildCaseModel(investigation: Investigation, results: Results | null) {
  const finished = !ACTIVE_STATUSES.has(investigation.status);
  const completed = investigation.status === "COMPLETE";
  const claims = results?.claims ?? [];
  // Raw probe output is never shown to people, so those records are dropped here for every tab.
  const evidence = (results?.evidence ?? []).filter((item) => item.method !== "MEDIA_FINGERPRINT" && isShowableMediaEvidence(item));
  const mediaEvidence = evidence.filter((item) => Boolean(item.media_asset));
  const mediaAssets = results?.media_assets ?? mediaEvidence.flatMap((item) => (item.media_asset ? [item.media_asset] : []));
  const originalImage = mediaAssets.find((asset) => asset.media_type === "IMAGE" && asset.role.toUpperCase() === "ORIGINAL");
  const originalVideo = mediaAssets.find((asset) => asset.media_type === "VIDEO" && asset.role.toUpperCase() === "ORIGINAL");
  const mediaSummary = results?.media_summary ?? null;
  const provenance = mediaSummary?.provenance ?? mediaEvidence.find((item) => item.provenance)?.provenance ?? null;
  const hasMedia = Boolean(originalImage || originalVideo || mediaSummary);
  const isVideo = mediaSummary ? mediaSummary.kind === "VIDEO" : Boolean(originalVideo && !originalImage);
  const previewReady = isPreviewAvailable(mediaSummary, finished);
  const viewer = viewerItems(investigation.id, mediaSummary, { isVideo, previewAvailable: previewReady }) as { src: string; seconds: number | null }[];

  const traces = results?.search_traces ?? [];
  const providerName = (provider: string) => provider.replaceAll("_", " ").toLowerCase();
  const failedProviders = [...new Set(traces.filter((t) => ["unavailable", "error", "budget_exceeded"].includes(t.action)).map((t) => providerName(t.provider)))];
  const searchedProviders = [...new Set(traces.filter((t) => ["search", "empty"].includes(t.action)).map((t) => providerName(t.provider)))];
  const laneNames = { PRIMARY: "official records", REFERENCE_REPORTING: "independent reporting", FACT_CHECK: "earlier fact-checks", SOCIAL: "social sources" } as const;
  const lanes = [...new Set(traces.filter((t) => ["search", "empty"].includes(t.action)).map((t) => t.route?.source_lane).filter((lane): lane is keyof typeof laneNames => Boolean(lane)))].map((lane) => laneNames[lane]);

  const sources = results?.sources ?? [];
  const sourceGroups = results ? ([
    { lane: "RECENT" as const, title: "Recent coverage", sources: sources.filter((s) => sourceResearchLane(s, traces) === "RECENT") },
    { lane: "HISTORICAL" as const, title: "Historical context", sources: sources.filter((s) => sourceResearchLane(s, traces) === "HISTORICAL") },
    { lane: "OTHER" as const, title: "Other sources found", sources: sources.filter((s) => sourceResearchLane(s, traces) === "OTHER") },
  ].filter((group) => group.sources.length > 0)) : [];

  const retrievalDisabled = Boolean(results?.usage_summary?.limitations.some((item) => item.includes("Source retrieval is disabled")));
  const readerReason = sources.find((s: Source) => s.retrieval_failure_reason)?.retrieval_failure_reason;
  const readerFailureKey = readerReason === "JINA_RATE_LIMITED" || readerReason === "JINA_QUOTA_EXHAUSTED" || readerReason === "JINA_AUTHENTICATION_FAILED" ? `src.fail.${readerReason}` : null;
  const unopenedSources = sources.flatMap((source: Source) => {
    const reasonKey = sourceFailureKey(source);
    if (!reasonKey) return [];
    return [{ id: source.id, name: source.publisher || source.domain || hostOf(source.url) || source.url, url: source.url, reasonKey }];
  });

  return {
    finished, completed, claims, evidence, mediaEvidence, originalImage, originalVideo, provenance, mediaSummary, hasMedia, isVideo, previewReady, viewer,
    failedProviders, searchedProviders, lanes, sourceGroups, retrievalDisabled, readerFailureKey, unopenedSources,
    unretrieved: sources.filter((s) => s.retrieval_status !== "RETRIEVED").length,
    unknowns: results ? (unknownsFromResults(results, finished) as string[]) : [],
    nextSteps: results ? (recommendedNextSteps(results, finished) as string[]) : [],
    limitations: results ? (presentedLimitations(results) as string[]) : [],
    mediaNotice: results ? (visualAnalysisNotice(results) as string | null) : null,
    dateBasis: relativeDateBasis(claims.map((c) => c.text).join(" "), investigation.created_at) as string | null,
    searchUnavailable: failedProviders.length > 0 && searchedProviders.length === 0,
  };
}
export type CaseModel = ReturnType<typeof buildCaseModel>;
