import { ArrowDown } from "lucide-react";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import type { Claim, Evidence, Finding } from "@/app/investigate/types";
import { Card } from "@/components/ui/card";
import { CLAIM_TYPE_LABEL } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { readOutcome } from "@/lib/outcome.mjs";
import { reasonList } from "@/lib/reasons.mjs";
import { resultKind } from "@/lib/result.mjs";
import { ConfidencePanel } from "./ConfidencePanel";
import { EvidenceSplit } from "./EvidenceSplit";
import { OutcomeBlock, type Outcome } from "./OutcomeBlock";
import { relLabel, siteName } from "./labels";
import { citedEvidence } from "./model";

function citationLabel(evidence: Evidence | undefined, fallback: number) {
  if (!evidence?.source?.url) return String(fallback);
  try { return new URL(evidence.source.url).hostname.replace(/^www\./, ""); } catch { return String(fallback); }
}

export function ClaimResult({ claim, finding, evidence, finished, dateBasis, onCite, canRetry, retrying, onRetry }: {
  claim: Claim; finding?: Finding; evidence: Evidence[]; finished: boolean; dateBasis: string | null; onCite: (evidenceId: string) => void;
  canRetry?: boolean; retrying?: boolean; onRetry?: () => void;
}) {
  const { t } = useI18n();
  const cited = finding ? citedEvidence(finding, evidence) : [];
  const outcome = finding ? (readOutcome(finding.confidence_detail) as Outcome) : null;
  // The reason behind the strength, shown once as a short list (the same sentence used to appear in two places).
  const reasons = finding ? reasonList([finding.confidence_rationale, finding.limitations]) : [];
  // One shortcut per site and relationship, each labelled with its source.
  const seen = new Set<string>();
  const buttons = cited.filter(({ item, relationship }) => { const mark = `${siteName(item.source?.url, item.id)}|${relationship}`; if (seen.has(mark)) return false; seen.add(mark); return true; });
  const technical = finding ? resultKind(finding.status, outcome) === "technical" : false;
  return (
    <Card className="overflow-hidden">
      <div className="border-b border-line bg-subtle/60 px-5 py-3 sm:px-6">
        <p className="text-xs font-semibold uppercase tracking-wider text-faint">{t("case.claim.checked")} · {CLAIM_TYPE_LABEL[claim.type] ?? claim.type}</p>
      </div>
      <div className="grid gap-5 p-5 sm:p-6">
        <h2 className="text-xl font-semibold leading-snug sm:text-2xl">{safeEvidenceText(claim.text)}</h2>
        {dateBasis && <p className="rounded-md bg-subtle px-3 py-2 text-sm text-muted">{safeEvidenceText(dateBasis)}</p>}

        {finding ? (
          <>
            <OutcomeBlock status={finding.status} outcome={outcome} canRetry={canRetry} retrying={retrying} onRetry={onRetry} />

            {!technical && <>
            <EvidenceSplit claim={claim.text} cited={cited} onCite={onCite} />
            <ConfidencePanel finding={finding} hideRationale />
            <div className="max-w-2xl leading-7 text-ink-soft">
              {finding.explanation?.length ? finding.explanation.map((item, index) => (
                <span key={`${finding.id}-${index}`}>{safeEvidenceText(item.sentence)}{" "}
                  {item.evidence_ids.map((id, i) => <button key={id} type="button" onClick={() => onCite(id)} aria-label={`${t("case.showcited")}: ${citationLabel(evidence.find((e) => e.id === id), i + 1)}`} className="relative mx-1 inline-flex translate-y-[-1px] items-center rounded border border-line-strong bg-surface px-1.5 py-0.5 align-middle font-mono text-xs text-brand-ink after:absolute after:-inset-2.5 after:content-[''] hover:bg-brand-soft">{citationLabel(evidence.find((e) => e.id === id), i + 1)}</button>)}{" "}
                </span>
              )) : <p>{safeEvidenceText(finding.statement)}</p>}
            </div>
            {finding.unsupported_statements_removed && <p className="text-sm text-muted" role="status">{t("case.removed")}</p>}
            {reasons.length > 0 && (
              <section aria-labelledby={`reasons-${finding.id}`}>
                <h3 id={`reasons-${finding.id}`} className="text-sm font-semibold">{t("case.reasons.title")}</h3>
                <ul className="mt-2 grid list-disc gap-1.5 pl-5 text-sm leading-6 text-muted">{reasons.map((item) => <li key={item.id}>{item.key ? t(item.key) : safeEvidenceText(item.text ?? "") as string}</li>)}</ul>
              </section>
            )}

            <div className="flex flex-wrap gap-2">
              {buttons.length > 0 ? buttons.map(({ item, relationship }) => (
                <button key={item.id} type="button" onClick={() => onCite(item.id)} className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-line-strong px-4 text-sm font-medium text-ink-soft hover:bg-subtle">
                  {t("case.passage.from", { host: siteName(item.source?.url, t("ev.role.other")), relationship: relLabel(t, relationship) })}<ArrowDown className="size-3" aria-hidden />
                </button>
              )) : <p className="text-sm text-muted">{t("case.nolink")}</p>}
            </div>
            </>}
          </>
        ) : <p className="text-muted">{finished ? t("case.claim.none") : t("case.claim.pending")}</p>}
      </div>
    </Card>
  );
}
