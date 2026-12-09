"use client";

import { Eye } from "lucide-react";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { reasonList } from "@/lib/reasons.mjs";
import { notCheckedItems } from "@/lib/result.mjs";

type Input = Parameters<typeof notCheckedItems>[0];
export type UnopenedSource = { id: string; name: string; url: string; reasonKey: string };

/**
 * "What was not checked": built from provider gaps, unopened sources and the result's own limitations.
 * Never empty. Each unopened source is named with its reason, and backend sentences are shown once
 * in plain words.
 */
export function NotChecked({ unopenedSources, ...props }: Input & { unopenedSources?: UnopenedSource[] }) {
  const { t } = useI18n();
  const items = notCheckedItems(props) as { id: string; key?: string; vars?: Record<string, string | number>; text?: string }[];
  const none = items.length === 1 && items[0].key === "nc.none";
  const keyed = items.filter((item) => item.key);
  const extra = reasonList(items.filter((item) => !item.key).map((item) => item.text));
  const unopened = unopenedSources ?? [];
  return (
    <Card>
      <CardBody>
        <h2 className="flex items-center gap-2 text-lg font-semibold"><Eye className="size-4 text-muted" aria-hidden />{t("nc.title")}</h2>
        {none
          ? <p className="mt-2 text-sm leading-6 text-muted">{t("nc.none")}</p>
          : (
            <ul className="mt-3 grid list-disc gap-2 pl-5 text-sm leading-6 text-ink-soft">
              {keyed.map((item) => <li key={item.id}>{t(item.key as string, item.vars)}</li>)}
              {extra.map((item) => <li key={item.id}>{item.key ? t(item.key) : safeEvidenceText(item.text ?? "") as string}</li>)}
            </ul>
          )}
        {unopened.length > 0 && (
          <div className="mt-4">
            <h3 className="text-sm font-semibold">{t("nc.unopened.list")}</h3>
            <ul className="mt-2 grid gap-2 text-sm leading-6">
              {unopened.map((source) => (
                <li key={source.id} className="rounded-md border border-line bg-bg px-3 py-2">
                  <a href={source.url} target="_blank" rel="noopener noreferrer" className="font-medium text-brand-ink underline-offset-4 hover:underline">{source.name}</a>
                  <p className="text-muted">{t(source.reasonKey)}</p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
