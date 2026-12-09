"use client";

import Link from "next/link";
import { LoaderCircle, RotateCcw, TriangleAlert } from "lucide-react";
import type { Investigation, Results } from "@/app/investigate/types";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { canRetry, failureKind } from "@/lib/wait.mjs";

/** A case that stopped, in human words: what happened, that no verdict exists, and a retry. */
export function FailurePanel({ investigation, results, retrying, onRetry }: {
  investigation: Investigation; results: Results | null; retrying: boolean; onRetry: () => void;
}) {
  const { t } = useI18n();
  const kind = failureKind(investigation, results);
  if (!kind) return null;
  const body = kind === "tools" ? "fail.body.tools" : kind === "review" ? "fail.body.review" : kind === "cancelled" ? "fail.body.cancelled" : "fail.body.stopped";
  const retryable = canRetry(investigation, results) || kind === "review";
  return (
    <Card className="mb-6 border-mixed-fg/30 bg-mixed-bg/50" role="alert">
      <CardBody>
        <div className="flex items-start gap-3">
          <TriangleAlert className="mt-1 size-5 shrink-0 text-mixed-fg" aria-hidden />
          <div className="min-w-0">
            <h2 className="text-lg font-semibold text-ink">{t("fail.title")}</h2>
            <p className="mt-1.5 max-w-2xl leading-7 text-ink-soft">{t(body)}</p>
            <p className="mt-1.5 text-sm text-muted">{t("fail.saved")}</p>
            <div className="mt-4 flex flex-wrap gap-3">
              {retryable && (
                <Button variant="dark" disabled={retrying} onClick={onRetry}>
                  {retrying ? <LoaderCircle className="animate-spin" aria-hidden /> : <RotateCcw aria-hidden />}{retrying ? t("case.retry.busy") : t("fail.retry")}
                </Button>
              )}
              <Button asChild variant="outline"><Link href="/investigations">{t("case.back")}</Link></Button>
            </div>
          </div>
        </div>
      </CardBody>
    </Card>
  );
}
