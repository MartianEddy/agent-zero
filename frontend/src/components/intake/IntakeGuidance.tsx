"use client";

import { Ban, CircleCheck } from "lucide-react";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { EXAMPLES } from "@/lib/i18n.mjs";

/** First-time guidance: what can be sent, what is not read yet, and examples in both languages. */
export function IntakeGuidance({ onExample }: { onExample: (text: string) => void }) {
  const { t } = useI18n();
  return (
    <section aria-labelledby="guide-title" className="grid gap-4">
      <Card><CardBody>
        <h2 id="guide-title" className="text-base font-semibold">{t("intake.guide.title")}</h2>
        <div className="mt-3 grid gap-4">
          <div className="flex gap-3">
            <CircleCheck className="mt-0.5 size-5 shrink-0 text-ok-fg" aria-hidden />
            <div><h3 className="text-sm font-semibold">{t("intake.guide.can.title")}</h3><p className="mt-0.5 text-sm leading-6 text-muted">{t("intake.guide.can.text")}</p></div>
          </div>
          <div className="flex gap-3">
            <Ban className="mt-0.5 size-5 shrink-0 text-mixed-fg" aria-hidden />
            <div><h3 className="text-sm font-semibold">{t("intake.guide.cannot.title")}</h3><p className="mt-0.5 text-sm leading-6 text-muted">{t("intake.guide.cannot.text")}</p></div>
          </div>
        </div>
      </CardBody></Card>
      <Card><CardBody>
        <h2 className="text-base font-semibold">{t("intake.examples.title")}</h2>
        {(["en", "sw"] as const).map((code) => (
          <div key={code} className="mt-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">{t(`intake.examples.${code}`)}</h3>
            <ul className="mt-2 grid gap-2">
              {EXAMPLES[code].map((example: string) => (
                <li key={example}><button type="button" lang={code} onClick={() => onExample(example)} className="min-h-11 w-full rounded-md border border-line px-3 py-2 text-left text-sm text-ink-soft transition-colors hover:border-line-strong hover:bg-subtle">{example}</button></li>
              ))}
            </ul>
          </div>
        ))}
      </CardBody></Card>
    </section>
  );
}
