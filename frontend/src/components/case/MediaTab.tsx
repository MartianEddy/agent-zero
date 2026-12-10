"use client";

import Link from "next/link";
import { Check, CircleAlert, Loader, MinusCircle } from "lucide-react";
import { aiDeclarationCopy, provenancePresentation, safeEvidenceText, technicalMetadata, visualObservations } from "@/app/investigate/presentation.mjs";
import type { Investigation, MediaFileDetails, ProvenanceSummary } from "@/app/investigate/types";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody } from "@/components/ui/card";
import { formatBytes } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { actionKey, seenBeforeKey, statusKey, stepKey } from "@/lib/media.mjs";
import { EvidenceCard } from "./EvidenceTab";
import { FrameThumb, PreviewImage } from "./MediaPreview";
import type { CaseModel } from "./model";

type T = (key: string, vars?: Record<string, string | number>) => string;

export function previewSignal(investigation: Investigation, model: CaseModel) {
  return `${investigation.status}:${model.mediaSummary?.preview_ready ?? "n"}:${model.mediaSummary?.frames?.length ?? 0}`;
}

export function MediaTab({ investigation, model, onOpen }: { investigation: Investigation; model: CaseModel; onOpen: (index: number) => void }) {
  const { t } = useI18n();
  const { originalImage, originalVideo, provenance, mediaEvidence, finished, mediaSummary, isVideo } = model;
  const metadata = mediaEvidence.filter((item) => item.method === "MEDIA_TECHNICAL_METADATA" || item.method === "MEDIA_METADATA");
  const visual = mediaEvidence.filter((item) => item.method === "MEDIA_VISUAL_OBSERVATION");
  const asset = isVideo ? originalVideo : originalImage;
  const file = mediaSummary?.file ?? null;
  const ratio = file?.width && file?.height ? file.width / file.height : originalImage?.width && originalImage?.height ? originalImage.width / originalImage.height : null;
  const frames = mediaSummary?.frames ?? [];
  const analysis = mediaSummary?.analysis ?? [];
  const seen = mediaSummary?.seen_before ?? [];

  return (
    <div className="grid gap-5">
      <Card className="overflow-hidden"><CardBody className="grid gap-4">
        {!isVideo && (
          <PreviewImage id={investigation.id} enabled={model.previewReady} signal={previewSignal(investigation, model)} ratio={ratio} onOpen={() => onOpen(0)} />
        )}
        <div>
          <h2 className="font-display text-2xl">{isVideo ? t("media.video.title") : t("media.image.title")}</h2>
          {asset && <p className="mt-1 text-sm text-muted">{asset.mime_type} · {formatBytes(asset.size_bytes)}</p>}
          <p className="mt-2 max-w-2xl text-sm leading-6 text-muted">{isVideo ? t("media.video.note") : t("media.image.note")}</p>
        </div>
      </CardBody></Card>

      {isVideo && (
        <section aria-labelledby="frames-title">
          <h3 id="frames-title" className="text-lg font-semibold">{t("media.frames.title")}</h3>
          {frames.length > 0 ? <>
            <p className="mt-1 text-sm text-muted">{t("media.frames.note")}</p>
            <ul className="mt-3 flex snap-x gap-3 overflow-x-auto pb-2" aria-label={t("media.frames.title")}>
              {frames.map((frame, i) => <FrameThumb key={frame.index} src={model.viewer[i]?.src ?? ""} seconds={frame.timestamp_seconds} onOpen={() => onOpen(i)} />)}
            </ul>
          </> : <p className="mt-2 text-sm text-muted">{finished ? t("media.frames.none") : t("media.frames.preparing")}</p>}
        </section>
      )}

      {model.mediaNotice && <Alert tone="warn">{model.mediaNotice}</Alert>}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card><CardBody>
          <h3 className="font-semibold">{t("media.file")}</h3>
          {file ? <FileDetails file={file} t={t} />
            : metadata.length ? metadata.map((item) => { const fields = technicalMetadata(item.content) as [string, string][]; return fields.length ? <dl key={item.id} className="mt-3 grid gap-2 text-sm">{fields.map(([label, value]) => <div key={label}><dt className="text-xs text-faint">{label}</dt><dd className="text-ink-soft">{value}</dd></div>)}</dl> : <p key={item.id} className="mt-2 text-sm text-muted">{t("media.file.checked")}</p>; })
            : <p className="mt-2 text-sm text-muted">{finished ? t("media.file.none") : t("media.file.checking")}</p>}
          <p className="mt-3 text-xs leading-5 text-faint">{t("media.file.note")}</p>
        </CardBody></Card>

        <Card><CardBody>
          <h3 className="font-semibold">{mediaSummary ? t("media.cc.title") : t("media.origin")}</h3>
          <Credentials provenance={provenance} finished={finished} t={t} />
        </CardBody></Card>

        <Card><CardBody>
          <h3 className="font-semibold">{t("media.see")}</h3>
          {visual.length ? <ul className="mt-3 grid gap-2 text-sm text-ink-soft">{visual.flatMap((item) => visualObservations(item.content) as { observation: string }[]).map((o, i) => <li key={i}>{safeEvidenceText(o.observation)}</li>)}</ul> : <p className="mt-2 text-sm text-muted">{model.mediaNotice ? t("media.see.unfinished") : finished ? t("media.see.none") : t("media.see.progress")}</p>}
          <p className="mt-3 text-xs leading-5 text-faint">{t("media.see.note")}</p>
        </CardBody></Card>

        {analysis.length > 0 && (
          <Card><CardBody>
            <h3 className="font-semibold">{t("media.chk.title")}</h3>
            <ul className="mt-3 grid gap-3">
              {analysis.map((check) => {
                const label = stepKey(check.step);
                if (!label) return null;
                const Icon = check.status === "DONE" ? Check : check.status === "FAILED" ? CircleAlert : check.status === "SKIPPED" ? MinusCircle : Loader;
                return (
                  <li key={check.step} className="flex items-start gap-3 text-sm">
                    <Icon className={`mt-0.5 size-4 shrink-0 ${check.status === "DONE" ? "text-ok-fg" : check.status === "FAILED" ? "text-bad-fg" : "text-muted"}`} aria-hidden />
                    <div><p className="font-medium text-ink-soft">{t(label)}<span className="font-normal text-muted"> · {t(statusKey(check.status))}</span></p>
                      {check.reason && <p className="mt-0.5 leading-5 text-muted">{safeEvidenceText(check.reason) as string}</p>}</div>
                  </li>
                );
              })}
            </ul>
          </CardBody></Card>
        )}

        {seen.length > 0 && (
          <Card className="lg:col-span-2"><CardBody>
            <h3 className="font-semibold">{t("media.seen.title")}</h3>
            <p className="mt-1 text-sm text-muted">{t("media.seen.intro")}</p>
            <ul className="mt-2 grid gap-1">
              {seen.map((entry) => (
                <li key={entry.investigation_id}>
                  <Link href={`/investigations/${encodeURIComponent(entry.investigation_id)}`} aria-label={t("media.seen.open", { ref: entry.reference })} className="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 text-sm hover:underline">
                    <Badge>{t(seenBeforeKey(entry.match))}</Badge>
                    <span className="font-medium text-brand-ink">{t("media.seen.on", { ref: entry.reference, date: formatDate(entry.created_at) })}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </CardBody></Card>
        )}
      </div>

      {isVideo && !mediaSummary && (
        <div className="grid gap-3">{mediaEvidence.length ? mediaEvidence.map((item) => <EvidenceCard key={item.id} item={item} relationship={item.claim_links[0]?.relationship} />) : <p className="text-sm text-muted">{finished ? t("media.video.none") : t("media.video.progress")}</p>}</div>
      )}
    </div>
  );
}

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleDateString(undefined, { dateStyle: "medium" }) : "";
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div><dt className="text-xs text-faint">{label}</dt><dd className="text-ink-soft">{children}</dd></div>;
}

function FileDetails({ file, t }: { file: MediaFileDetails; t: T }) {
  const yesNo = (value: boolean | null | undefined) => (value === true ? t("media.fd.yes") : value === false ? t("media.fd.no") : t("media.fd.unknown"));
  return (
    <dl className="mt-3 grid gap-2 text-sm">
      {file.format && <Row label={t("media.fd.format")}>{file.format}</Row>}
      {file.width && file.height ? <Row label={t("media.fd.size")}>{t("media.fd.size.value", { w: file.width, h: file.height })}</Row> : null}
      <Row label={t("media.fd.camera")}>{yesNo(file.camera_details_present)}</Row>
      <Row label={t("media.fd.capture")}>{yesNo(file.capture_time_present)}</Row>
      <Row label={t("media.fd.location")}>{yesNo(file.location_present)}{file.location_present === true && <span className="block text-xs text-faint">{t("media.fd.location.note")}</span>}</Row>
      {file.edited_with && <Row label={t("media.fd.edited")}>{safeEvidenceText(file.edited_with) as string}</Row>}
    </dl>
  );
}

function Credentials({ provenance, finished, t }: { provenance: ProvenanceSummary | null; finished: boolean; t: T }) {
  if (!provenance) return <p className="mt-2 text-sm text-muted">{finished ? t("media.origin.none") : t("media.origin.checking")}</p>;
  const prov = provenancePresentation(provenance.status ?? "ERROR") as { label: string; explanation: string; limitation: string };
  const actions = [...new Set((provenance.actions ?? []).map((a) => actionKey(a.action)))];
  const declaration = aiDeclarationCopy(provenance.ai_disclosures ?? []) as string | null;
  return (
    <>
      <Badge className="mt-2">{prov.label}</Badge>
      <p className="mt-3 text-sm leading-6 text-muted">{prov.explanation}</p>
      {provenance.credentials_present && (
        <dl className="mt-3 grid gap-2 text-sm">
          <Row label={t("media.cc.signer")}>{provenance.signer ? safeEvidenceText(provenance.signer) as string : provenance.signer_identity_available ? t("media.cc.signer.named") : t("media.cc.signer.none")}</Row>
          {provenance.generator && <Row label={t("media.cc.generator")}>{safeEvidenceText(provenance.generator) as string}</Row>}
          {actions.length > 0 && <Row label={t("media.cc.actions")}>{actions.slice(0, 6).map((key) => t(key)).join(", ")}{actions.length > 6 ? ` ${t("media.cc.more", { n: actions.length - 6 })}` : ""}</Row>}
        </dl>
      )}
      {declaration && <p className="mt-3 rounded-md bg-info-bg px-3 py-2 text-sm leading-6 text-info-fg"><span className="font-medium">{t("media.cc.ai")}. </span>{declaration}</p>}
      <p className="mt-2 text-xs leading-5 text-faint">{prov.limitation} {t("media.origin.limit")}</p>
    </>
  );
}
