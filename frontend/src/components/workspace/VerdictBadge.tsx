"use client";

import { CircleDashed, CircleSlash, LoaderCircle, TriangleAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { FindingStatus } from "@/app/investigate/types";
import { useI18n } from "@/lib/i18n";
import { verdictView } from "@/lib/verdict";

export function VerdictBadge({ status, short = false, className }: { status: FindingStatus; short?: boolean; className?: string }) {
  const view = verdictView(status);
  const Icon = view.icon;
  return <Badge tone={view.tone} className={className}><Icon aria-hidden />{short ? view.short : view.label}</Badge>;
}

export function StateBadge({ kind, cancelled = false }: { kind: "active" | "attention" | "none"; cancelled?: boolean }) {
  const { t } = useI18n();
  if (kind === "active") return <Badge tone="info"><LoaderCircle className="animate-spin motion-reduce:animate-none" aria-hidden />{t("state.active")}</Badge>;
  if (kind === "attention") return <Badge tone="mixed"><TriangleAlert aria-hidden />{t("state.attention")}</Badge>;
  if (cancelled) return <Badge><CircleSlash aria-hidden />{t("state.cancelled")}</Badge>;
  return <Badge><CircleDashed aria-hidden />{t("state.none")}</Badge>;
}
