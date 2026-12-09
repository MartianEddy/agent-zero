"use client";

import Image from "next/image";
import { useState } from "react";
import { aiDeclarationCopy, provenancePresentation, safeEvidenceText, technicalMetadata, visualObservations } from "@/app/investigate/presentation.mjs";
import type { Investigation } from "@/app/investigate/types";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody } from "@/components/ui/card";
import { formatBytes } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { EvidenceCard } from "./EvidenceTab";
import type { CaseModel } from "./model";

export function MediaTab({ investigation, model }: { investigation: Investigation; model: CaseModel }) {
  const { t } = useI18n();
  const [previewFailed, setPreviewFailed] = useState(false);
  const { originalImage, originalVideo, provenance, mediaEvidence, finished } = model;
  const metadata = mediaEvidence.filter((item) => item.method === "MEDIA_TECHNICAL_METADATA" || item.method === "MEDIA_METADATA");
  const visual = mediaEvidence.filter((item) => item.method === "MEDIA_VISUAL_OBSERVATION");
  const prov = provenance ? provenancePresentation(provenance.status) : null;

  return (
    <div className="grid gap-5">
      {originalImage && (
        <Card><CardBody className="grid gap-5 sm:grid-cols-[minmax(0,320px)_1fr]">
          <div className="grid min-h-48 place-items-center overflow-hidden rounded-lg bg-subtle">
            {!finished ? <p className="p-4 text-sm text-muted">{t("media.preparing")}</p>
              : previewFailed ? <p className="p-4 text-sm text-muted">{t("media.nopreview")}</p>
              : <Image src={`/api/investigations/${investigation.id}/media-preview`} alt={t("media.alt")} width={960} height={640} unoptimized onError={() => setPreviewFailed(true)} className="h-auto w-full" />}
          </div>
          <div>
            <h2 className="text-lg font-semibold">{t("media.image.title")}</h2>
            <p className="mt-1 text-sm text-muted">{originalImage.mime_type} · {formatBytes(originalImage.size_bytes)}</p>
            <p className="mt-3 text-sm leading-6 text-muted">{t("media.image.note")}</p>
          </div>
        </CardBody></Card>
      )}
      {originalVideo && (
        <Card><CardBody>
          <h2 className="text-lg font-semibold">{t("media.video.title")}</h2>
          <p className="mt-1 text-sm text-muted">{originalVideo.mime_type} · {formatBytes(originalVideo.size_bytes)}</p>
          <p className="mt-3 text-sm leading-6 text-muted">{t("media.video.note")}</p>
        </CardBody></Card>
      )}
      {model.mediaNotice && <Alert tone="warn">{model.mediaNotice}</Alert>}

      {originalImage && (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card><CardBody>
            <h3 className="font-semibold">{t("media.origin")}</h3>
            {prov && provenance ? <>
              <Badge className="mt-2">{prov.label as string}</Badge>
              <p className="mt-3 text-sm leading-6 text-muted">{prov.explanation as string}</p>
              {(aiDeclarationCopy(provenance.ai_disclosures) as string) && <p className="mt-2 text-sm leading-6 text-muted">{aiDeclarationCopy(provenance.ai_disclosures) as string}</p>}
              <p className="mt-2 text-xs leading-5 text-faint">{prov.limitation as string} {t("media.origin.limit")}</p>
            </> : <p className="mt-2 text-sm text-muted">{finished ? t("media.origin.none") : t("media.origin.checking")}</p>}
          </CardBody></Card>
          <Card><CardBody>
            <h3 className="font-semibold">{t("media.file")}</h3>
            {metadata.length ? metadata.map((item) => { const fields = technicalMetadata(item.content) as [string, string][]; return fields.length ? <dl key={item.id} className="mt-3 grid gap-2 text-sm">{fields.map(([label, value]) => <div key={label}><dt className="text-xs text-faint">{label}</dt><dd className="text-ink-soft">{value}</dd></div>)}</dl> : <p key={item.id} className="mt-2 text-sm text-muted">{t("media.file.checked")}</p>; }) : <p className="mt-2 text-sm text-muted">{finished ? t("media.file.none") : t("media.file.checking")}</p>}
            <p className="mt-3 text-xs leading-5 text-faint">{t("media.file.note")}</p>
          </CardBody></Card>
          <Card><CardBody>
            <h3 className="font-semibold">{t("media.see")}</h3>
            {visual.length ? <ul className="mt-3 grid gap-2 text-sm text-ink-soft">{visual.flatMap((item) => visualObservations(item.content) as { observation: string }[]).map((o, i) => <li key={i}>{safeEvidenceText(o.observation)}</li>)}</ul> : <p className="mt-2 text-sm text-muted">{model.mediaNotice ? t("media.see.unfinished") : finished ? t("media.see.none") : t("media.see.progress")}</p>}
            <p className="mt-3 text-xs leading-5 text-faint">{t("media.see.note")}</p>
          </CardBody></Card>
        </div>
      )}
      {originalVideo && <div className="grid gap-3">{mediaEvidence.length ? mediaEvidence.map((item) => <EvidenceCard key={item.id} item={item} relationship={item.claim_links[0]?.relationship} />) : <p className="text-sm text-muted">{finished ? t("media.video.none") : t("media.video.progress")}</p>}</div>}
    </div>
  );
}
