"use client";

import { CircleHelp, ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";

/** An illustration of a result card. It is labelled as an example because it is not a live check. */
export function ResultPreview() {
  const { t } = useI18n();
  const rows: [string, string][] = [["h.res.official", "h.res.officialx"], ["h.res.indep", "h.res.indepx"], ["h.res.unknown", "h.res.unknownx"], ["h.res.next", "h.res.nextx"]];
  return (
    <Card className="overflow-hidden shadow-raised">
      <div className="flex items-center justify-between border-b border-line bg-subtle/70 px-5 py-2.5">
        <span className="eyebrow text-faint">{t("h.res.example")}</span>
        <span className="text-caption text-faint">{t("h.res.notlive")}</span>
      </div>
      <div className="p-5 sm:p-6">
        <p className="eyebrow text-faint">{t("h.res.claim")}</p>
        <p className="headline mt-1.5 text-h3 sm:text-[1.75rem]">{t("h.res.claimtext")}</p>
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <Badge tone="unknown" className="py-1.5 text-[13px]"><CircleHelp aria-hidden /> {t("h.flow.nee")}</Badge>
          <span className="text-small text-muted">{t("h.res.strength")}: <strong className="text-ink">{t("h.res.low")}</strong></span>
        </div>
        <p className="mt-4 text-small text-muted">{t("h.res.why")}</p>
        <dl className="mt-5 grid gap-x-6 gap-y-4 border-t border-line pt-5 text-small sm:grid-cols-2">
          {rows.map(([title, text]) => <div key={title}><dt className="font-semibold">{t(title)}</dt><dd className="mt-0.5 text-muted">{t(text)}</dd></div>)}
        </dl>
        <p className="mt-5 inline-flex items-center gap-1.5 text-small font-medium text-brand-ink">{t("h.res.links")} <ExternalLink className="size-3.5" aria-hidden /></p>
      </div>
    </Card>
  );
}
