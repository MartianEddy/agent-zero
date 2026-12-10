"use client";

import { Images } from "lucide-react";
import type { Investigation } from "@/app/investigate/types";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { PreviewImage } from "./MediaPreview";
import { previewSignal } from "./MediaTab";
import type { CaseModel } from "./model";

/** Compact media card for the Summary tab: a thumbnail and a button that opens the viewer. */
export function MediaSummaryCard({ investigation, model, onOpen }: { investigation: Investigation; model: CaseModel; onOpen: (index: number) => void }) {
  const { t } = useI18n();
  const ready = model.viewer.length > 0 && (model.isVideo || model.previewReady);
  return (
    <Card className="flex items-center gap-4 p-4">
      <div className="shrink-0">
        {model.isVideo
          ? <div className="grid size-24 place-items-center rounded-lg bg-night-2 text-white/75"><Images className="size-6" aria-hidden /></div>
          : <PreviewImage id={investigation.id} enabled={model.previewReady} signal={previewSignal(investigation, model)} compact />}
      </div>
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold">{model.isVideo ? t("media.summary.video") : t("media.summary.title")}</h2>
        <p className="mt-0.5 text-sm text-muted">{t("media.summary.note")}</p>
        <Button type="button" variant="outline" size="sm" className="mt-2 min-h-11" disabled={!ready} onClick={() => onOpen(0)}>{model.isVideo ? t("media.view.frames") : t("media.view")}</Button>
      </div>
    </Card>
  );
}
