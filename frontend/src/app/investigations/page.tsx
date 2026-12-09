"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, type FormEvent } from "react";
import { LoaderCircle, Plus, Search, X } from "lucide-react";
import { toast } from "sonner";
import type { Investigation } from "@/app/investigate/types";
import { Rise } from "@/components/motion/Rise";
import { CaseRow } from "@/components/workspace/CaseRow";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Select } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { CASE_FILTERS, CASE_SORTS, countByFilter, matchesFilter, matchesQuery, sortCases } from "@/lib/cases.mjs";
import { useI18n } from "@/lib/i18n";
import { useHistory } from "@/lib/use-history";
import { cn } from "@/lib/utils";

const FILTER_KEY: Record<string, string> = { ALL: "cases.filter.all", RUNNING: "cases.filter.running", DONE: "cases.filter.done", ATTENTION: "cases.filter.attention" };
const SORT_KEY: Record<string, string> = { NEWEST: "cases.sort.new", OLDEST: "cases.sort.old", RESULT: "cases.sort.result" };

export default function CasesPage() {
  const router = useRouter();
  const { t } = useI18n();
  const { items, error, loading, reload } = useHistory();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("ALL");
  const [sort, setSort] = useState("NEWEST");
  const [reference, setReference] = useState("");
  const [lookupBusy, setLookupBusy] = useState(false);

  const counts = useMemo(() => countByFilter(items ?? []), [items]);
  const filtered = useMemo(
    () => sortCases((items ?? []).filter((item) => matchesFilter(item, filter) && matchesQuery(item, query)), sort),
    [items, query, filter, sort],
  );

  async function openByReference(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLookupBusy(true);
    try {
      const response = await fetch(`/api/investigations/reference?reference=${encodeURIComponent(reference.trim())}`, { cache: "no-store" });
      if (!response.ok) {
        const payload = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(typeof payload?.detail === "string" ? payload.detail : t("cases.lookup.fail"));
      }
      const found = await response.json() as Investigation;
      router.push(`/investigations/${encodeURIComponent(found.id)}`);
    } catch (reason) {
      toast.error(reason instanceof Error ? reason.message : t("cases.lookup.fail2"));
      setLookupBusy(false);
    }
  }

  const clear = () => { setQuery(""); setFilter("ALL"); };

  return (
    <WorkspaceShell>
      <WorkspacePage>
        <PageHeader eyebrow={t("nav.cases")} title={t("cases.title")} description={t("cases.desc")}
          actions={<Button asChild><Link href="/investigate"><Plus aria-hidden /> {t("nav.check")}</Link></Button>} />

        <div className="mb-4 grid gap-4 lg:grid-cols-[1fr_auto] lg:items-end">
          <div>
            <Label htmlFor="case-search">{t("cases.search")}</Label>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-faint" aria-hidden />
              <Input id="case-search" type="search" className="pl-10 pr-11" placeholder={t("cases.search.ph")} value={query} onChange={(event) => setQuery(event.target.value)} autoComplete="off" />
              {query && <button type="button" aria-label={t("cases.nomatch.clear")} onClick={() => setQuery("")} className="absolute right-0 top-0 grid size-11 place-items-center text-faint hover:text-ink"><X className="size-4" aria-hidden /></button>}
            </div>
          </div>
          <form onSubmit={openByReference} className="flex items-end gap-2">
            <div><Label htmlFor="case-reference">{t("cases.ref")}</Label><Input id="case-reference" className="w-36 font-mono uppercase sm:w-40" placeholder="AZ-7KQ2F" value={reference} onChange={(event) => setReference(event.target.value.toUpperCase())} autoComplete="off" required /></div>
            <Button type="submit" variant="outline" disabled={lookupBusy}>{lookupBusy ? <LoaderCircle className="animate-spin" aria-hidden /> : null}{t("cases.open")}</Button>
          </form>
        </div>

        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div role="group" aria-label={t("cases.filter.label")} className="flex flex-wrap gap-2">
            {CASE_FILTERS.map((item) => (
              <button key={item} type="button" aria-pressed={filter === item} onClick={() => setFilter(item)}
                className={cn("inline-flex min-h-11 items-center gap-2 rounded-full border border-line-strong bg-surface px-3.5 text-sm font-medium text-muted transition-[background-color,transform] hover:bg-subtle active:scale-[.98] motion-reduce:transition-none", filter === item && "border-ink bg-ink text-white hover:bg-ink")}>
                {t(FILTER_KEY[item])}
                {items && <span className={cn("rounded-full px-1.5 text-xs tabular-nums", filter === item ? "bg-white/20" : "bg-subtle")}>{counts[item as keyof typeof counts]}</span>}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <Label htmlFor="case-sort" className="mb-0 whitespace-nowrap text-muted">{t("cases.sort.label")}</Label>
            <Select id="case-sort" value={sort} onChange={(event) => setSort(event.target.value)} className="w-auto">
              {CASE_SORTS.map((item) => <option key={item} value={item}>{t(SORT_KEY[item])}</option>)}
            </Select>
          </div>
        </div>
        <p className="sr-only" role="status" aria-live="polite">{items ? t("cases.count", { n: filtered.length, total: items.length }) : ""}</p>

        <Card className="overflow-hidden shadow-card" aria-busy={loading}>
          {loading && <div className="divide-y divide-line">{[0, 1, 2, 3].map((key) => <div key={key} className="flex items-center gap-4 px-5 py-4"><Skeleton className="size-10" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-3 w-1/4" /></div></div>)}</div>}
          {error && <div className="px-5 py-10 text-center"><p className="font-medium">{t("cases.error.title")}</p><p className="mt-1 text-sm text-muted">{t("cases.error")}</p><div className="mt-4 flex flex-wrap justify-center gap-3"><Button variant="outline" onClick={reload}>{t("error.retry")}</Button><Button asChild><Link href="/investigate">{t("nav.check")}</Link></Button></div></div>}
          {items && items.length === 0 && <div className="px-5 py-14 text-center"><p className="font-medium">{t("cases.empty.title")}</p><p className="mx-auto mt-1 max-w-md text-sm text-muted">{t("cases.empty.text")}</p><div className="mt-4 flex flex-wrap justify-center gap-3"><Button asChild><Link href="/investigate">{t("nav.check")}</Link></Button><Button asChild variant="outline"><Link href="/how-it-works">{t("nav.how")}</Link></Button></div></div>}
          {items && items.length > 0 && filtered.length === 0 && <div className="px-5 py-12 text-center"><p className="font-medium">{t("cases.nomatch.title")}</p><p className="mt-1 text-sm text-muted">{t("cases.nomatch.text")}</p><Button className="mt-4" variant="outline" onClick={clear}>{t("cases.nomatch.clear")}</Button></div>}
          {filtered.length > 0 && <ul className="divide-y divide-line">{filtered.map((item, index) => <li key={item.id}><Rise index={index}><CaseRow item={item} /></Rise></li>)}</ul>}
        </Card>
        {items && items.length > 0 && <p className="mt-3 text-sm text-muted" aria-hidden>{t("cases.count", { n: filtered.length, total: items.length })}</p>}
        {items?.length === 50 && <p className="mt-1 text-sm text-muted">{t("cases.limit")}</p>}
      </WorkspacePage>
    </WorkspaceShell>
  );
}
