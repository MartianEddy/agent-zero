"use client";

import { useState } from "react";
import { Copy, Download, ListChecks } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { buildShareText, reportUrl } from "@/lib/result.mjs";
import { useReportAvailable } from "@/lib/use-report";

/**
 * The human step. Agent 0 gathered the evidence; the person decides. Buttons: open the sources, copy
 * a share text, and (only when the report route exists) download the evidence report.
 */
export function YouDecide({ investigationId, reference, items, onOpenSources }: {
  investigationId: string; reference: string; items: { claim: string; headline: string; why: string }[]; onOpenSources: () => void;
}) {
  const { t } = useI18n();
  const reportAvailable = useReportAvailable(investigationId, true);
  const [fallbackText, setFallbackText] = useState("");

  async function copyShare() {
    const text = items.map((item) => buildShareText(t, { ...item, reference, url: window.location.href }) as string).join("\n\n");
    try {
      await navigator.clipboard.writeText(text);
      setFallbackText("");
      toast.success(t("decide.copied"));
    } catch {
      setFallbackText(text); // clipboard blocked: show the text so it can be selected by hand
      toast.error(t("decide.copyfail"));
    }
  }

  return (
    <Card className="border-ink/15">
      <CardBody>
        <h2 className="text-lg font-semibold">{t("decide.title")}</h2>
        <p className="mt-1 max-w-2xl text-sm leading-6 text-ink-soft">{t("decide.line")}</p>
        <div className="mt-4 flex flex-wrap gap-3">
          <Button type="button" variant="outline" onClick={onOpenSources}><ListChecks aria-hidden />{t("decide.sources")}</Button>
          <Button type="button" variant="outline" onClick={() => void copyShare()}><Copy aria-hidden />{t("decide.copy")}</Button>
          {reportAvailable && (
            <Button asChild variant="dark"><a href={reportUrl(investigationId, "html")} download><Download aria-hidden />{t("decide.report")}</a></Button>
          )}
        </div>
        {reportAvailable && <p className="mt-2"><a className="inline-flex min-h-11 items-center text-sm font-medium text-brand-ink underline-offset-4 hover:underline" href={reportUrl(investigationId, "json")} download>{t("decide.report.json")}</a></p>}
        {fallbackText && (
          <div className="mt-4">
            <label htmlFor="share-text" className="text-sm font-semibold">{t("decide.share.heading")}</label>
            <textarea id="share-text" readOnly rows={5} value={fallbackText} onFocus={(event) => event.currentTarget.select()} className="mt-1.5 w-full rounded-md border border-line-strong bg-surface p-3 text-sm" />
          </div>
        )}
      </CardBody>
    </Card>
  );
}
