"use client";

import Link from "next/link";
import { ChevronRight, FileText, Image as ImageIcon, Link2, Video } from "lucide-react";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import { type HistoryItem } from "@/lib/api";
import { isRunning, relativeTime } from "@/lib/cases.mjs";
import { useI18n } from "@/lib/i18n";
import { hostOf } from "@/lib/reasons.mjs";
import { StateBadge, VerdictBadge } from "./VerdictBadge";

const ICONS = { TEXT: FileText, URL: Link2, IMAGE: ImageIcon, VIDEO: Video, AUDIO: FileText, DOCUMENT: FileText } as const;

export function CaseRow({ item }: { item: HistoryItem }) {
  const { t, lang } = useI18n();
  const raw = (item.title || "").trim();
  const title = /^https?:\/\//i.test(raw)
    ? (hostOf(raw) ? t("row.link", { host: hostOf(raw) }) : t("row.link.generic"))
    : (safeEvidenceText(raw || t("row.untitled")) as string);
  const Icon = ICONS[item.input_type] ?? FileText;
  const running = isRunning(item);
  const attention = item.status === "FAILED" || item.status === "NEEDS_REVIEW";
  return (
    <Link href={`/investigations/${encodeURIComponent(item.id)}`} className="group flex min-h-16 items-center gap-3 px-4 py-3.5 transition-colors hover:bg-subtle focus-visible:bg-subtle active:bg-subtle sm:gap-4 sm:px-5">
      <span className="grid size-10 shrink-0 place-items-center rounded-md bg-subtle text-muted transition-colors group-hover:bg-surface"><Icon className="size-4" aria-hidden /></span>
      <span className="min-w-0 flex-1">
        <span className="line-clamp-2 break-words text-[15px] font-medium leading-snug text-ink sm:line-clamp-1">{title}</span>
        <span className="mt-1 flex flex-wrap items-center gap-x-1.5 text-xs text-faint">
          <span className="font-mono">{item.reference}</span><span aria-hidden>·</span>
          <span>{t(`input.${item.input_type}`)}</span>
          {item.sources_count ? <><span aria-hidden>·</span><span>{t("row.sources", { n: item.sources_count })}</span></> : null}
          <span aria-hidden>·</span>
          <time dateTime={item.created_at}>{relativeTime(item.created_at, lang)}</time>
        </span>
      </span>
      <span className="shrink-0">
        {item.finding_status ? <VerdictBadge status={item.finding_status} short />
          : <StateBadge kind={running ? "active" : attention ? "attention" : "none"} cancelled={item.status === "CANCELLED"} />}
      </span>
      <ChevronRight className="hidden size-4 shrink-0 text-faint transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none sm:block" aria-hidden />
    </Link>
  );
}
