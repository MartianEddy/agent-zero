"use client";

import { Eye } from "lucide-react";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import { Card, CardBody } from "@/components/ui/card";
import { useI18n } from "@/lib/i18n";
import { notCheckedItems } from "@/lib/result.mjs";

type Input = Parameters<typeof notCheckedItems>[0];

/** "What was not checked": built from provider gaps, unopened sources and the result's own limitations. Never empty. */
export function NotChecked(props: Input) {
  const { t } = useI18n();
  const items = notCheckedItems(props) as { id: string; key?: string; vars?: Record<string, string | number>; text?: string }[];
  const none = items.length === 1 && items[0].key === "nc.none";
  return (
    <Card>
      <CardBody>
        <h2 className="flex items-center gap-2 text-lg font-semibold"><Eye className="size-4 text-muted" aria-hidden />{t("nc.title")}</h2>
        {none
          ? <p className="mt-2 text-sm leading-6 text-muted">{t("nc.none")}</p>
          : <ul className="mt-3 grid list-disc gap-2 pl-5 text-sm leading-6 text-ink-soft">{items.map((item) => <li key={item.id}>{item.key ? t(item.key, item.vars) : safeEvidenceText(item.text ?? "")}</li>)}</ul>}
      </CardBody>
    </Card>
  );
}
