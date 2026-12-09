"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Check, Maximize2, Minus, Plus, Type, X } from "lucide-react";
import { toast } from "sonner";
import type { FindingStatus } from "@/app/investigate/types";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Input, Label, Select } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { safeEvidenceText } from "@/app/investigate/presentation.mjs";
import { applyReview, cohesionLevel, filterGraph, GRAPH_H, GRAPH_W, layoutGraph, linkStrengthWords, linkedCount, maxCentrality, nodeScale, readBursts } from "@/lib/graph-logic.mjs";
import { useI18n } from "@/lib/i18n";
import { loadGraph, reviewEdge } from "@/lib/graph-client";
import type { GraphData, GraphEdge, GraphNode, ReviewDecision } from "@/lib/graph-types";
import { VERDICT_ORDER, verdictView } from "@/lib/verdict";
import { cn } from "@/lib/utils";

type Selection = { kind: "edge"; id: string } | { kind: "node"; id: string } | null;
type VerdictKey = FindingStatus | "NONE";

const COLOR: Record<VerdictKey, string> = {
  SUPPORTED: "var(--color-ok-fg)", CONTRADICTED: "var(--color-bad-fg)", PARTLY_TRUE: "var(--color-mixed-fg)",
  INSUFFICIENT_EVIDENCE: "var(--color-unknown-fg)", NOT_VERIFIABLE: "var(--color-opinion-fg)", NONE: "var(--color-faint)",
};
const VERDICT_KEYS: VerdictKey[] = [...VERDICT_ORDER, "NONE"];
const verdictName = (key: VerdictKey) => (key === "NONE" ? "In progress" : verdictView(key).short);

/** Shape plus colour, so the verdict never depends on colour alone. */
function Marker({ verdict, r, selected }: { verdict: VerdictKey; r: number; selected: boolean }) {
  const color = COLOR[verdict];
  const common = { stroke: color, strokeWidth: selected ? 5 : 3 };
  const hollow = verdict === "INSUFFICIENT_EVIDENCE" || verdict === "NONE";
  const fill = hollow ? "var(--color-surface)" : color;
  const dash = verdict === "NONE" ? "5 4" : undefined;
  if (verdict === "CONTRADICTED") return <rect x={-r} y={-r} width={2 * r} height={2 * r} rx={3} fill={fill} {...common} />;
  if (verdict === "PARTLY_TRUE") return <polygon points={`0,${-r * 1.25} ${r * 1.25},0 0,${r * 1.25} ${-r * 1.25},0`} fill={fill} {...common} />;
  if (verdict === "NOT_VERIFIABLE") return <polygon points={`0,${-r * 1.2} ${r * 1.15},${r * 0.9} ${-r * 1.15},${r * 0.9}`} fill={fill} {...common} />;
  return <circle r={r} fill={fill} strokeDasharray={dash} {...common} />;
}

function shortTitle(text: string, max = 90) {
  const clean = safeEvidenceText(text) as string;
  return clean.length > max ? `${clean.slice(0, max - 1)}...` : clean;
}

export function CaseGraph() {
  const { t } = useI18n();
  const [graph, setGraph] = useState<GraphData | null>(null);
  const [sample, setSample] = useState(false);
  const [selection, setSelection] = useState<Selection>(null);
  const [verdicts, setVerdicts] = useState<Set<VerdictKey>>(new Set());
  const [cluster, setCluster] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [large, setLarge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState({ x: 0, y: 0, w: GRAPH_W, h: GRAPH_H });
  const drag = useRef<{ px: number; py: number; vx: number; vy: number; moved: boolean } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadGraph(controller.signal).then(({ data, sample: isSample }) => { setGraph(data); setSample(isSample); }).catch(() => undefined);
    return () => controller.abort();
  }, []);

  const positions = useMemo(() => (graph ? (layoutGraph(graph.nodes, graph.edges) as Record<string, { x: number; y: number }>) : {}), [graph]);
  const filtered = useMemo(() => (graph ? (filterGraph(graph, { verdicts: verdicts as Set<string>, cluster, from, to }) as { nodes: GraphNode[]; edges: GraphEdge[] }) : { nodes: [], edges: [] }), [graph, verdicts, cluster, from, to]);
  const nodeById = useMemo(() => new Map((graph?.nodes ?? []).map((node) => [node.id, node])), [graph]);
  const maxC = useMemo(() => (maxCentrality(graph?.nodes) as number), [graph]);
  const bursts = useMemo(() => (graph ? (readBursts(graph) as { claim: string; count: number; span: { unit: "minutes" | "hours"; n: number } }[]) : []), [graph]);
  const selectedCluster = graph?.clusters.find((c) => c.id === cluster) ?? null;
  const cohesion = selectedCluster ? (cohesionLevel(selectedCluster.cohesion) as "high" | "mid" | "low" | null) : null;
  const filtersOn = verdicts.size > 0 || cluster !== "" || from !== "" || to !== "";

  const hulls = useMemo(() => (graph?.clusters ?? []).flatMap((c) => {
    const pts = filtered.nodes.filter((node) => node.cluster_id === c.id).map((node) => positions[node.id]).filter(Boolean);
    if (pts.length < 2) return [];
    const x = pts.reduce((s, p) => s + p.x, 0) / pts.length, y = pts.reduce((s, p) => s + p.y, 0) / pts.length;
    return [{ id: c.id, label: c.label, x, y, r: Math.max(...pts.map((p) => Math.hypot(p.x - x, p.y - y))) + 55 }];
  }), [graph, filtered.nodes, positions]);

  const selectedEdge = selection?.kind === "edge" ? graph?.edges.find((edge) => edge.id === selection.id) ?? null : null;
  const selectedNode = selection?.kind === "node" ? nodeById.get(selection.id) ?? null : null;

  const zoom = useCallback((factor: number) => setView((v) => {
    const w = Math.min(GRAPH_W * 1.5, Math.max(GRAPH_W / 4, v.w * factor));
    const h = (w * GRAPH_H) / GRAPH_W;
    return { x: v.x + (v.w - w) / 2, y: v.y + (v.h - h) / 2, w, h };
  }), []);
  const resetView = () => setView({ x: 0, y: 0, w: GRAPH_W, h: GRAPH_H });

  function onPointerDown(event: PointerEvent<SVGSVGElement>) {
    if ((event.target as Element).closest("[data-hit]")) return;
    drag.current = { px: event.clientX, py: event.clientY, vx: view.x, vy: view.y, moved: false };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function onPointerMove(event: PointerEvent<SVGSVGElement>) {
    const d = drag.current; if (!d) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const dx = ((event.clientX - d.px) / rect.width) * view.w, dy = ((event.clientY - d.py) / rect.height) * view.h;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    setView((v) => ({ ...v, x: d.vx - dx, y: d.vy - dy }));
  }
  function onPointerUp(event: PointerEvent<SVGSVGElement>) {
    const d = drag.current; drag.current = null;
    if (d && !d.moved && !(event.target as Element).closest("[data-hit]")) setSelection(null);
  }
  const activate = (next: Selection) => (event: KeyboardEvent) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setSelection(next); } };

  function toggleVerdict(key: VerdictKey) {
    setVerdicts((current) => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; });
  }
  function resetFilters() { setVerdicts(new Set()); setCluster(""); setFrom(""); setTo(""); }

  async function review(edge: GraphEdge, decision: ReviewDecision) {
    setBusy(true);
    try {
      if (!sample) await reviewEdge(edge.id, decision);
      setGraph((current) => (current ? (applyReview(current, edge.id, decision) as GraphData) : current));
      if (decision === "REJECTED") setSelection(null);
      toast.success(decision === "CONFIRMED" ? "Link confirmed" : "Link removed", { description: sample ? "Sample data: this is not saved." : decision === "CONFIRMED" ? "Thanks. You said these cases belong together." : "These cases will not be suggested together again." });
    } catch (reason) {
      toast.error("Could not save your decision", { description: reason instanceof Error ? reason.message : "Please try again." });
    } finally { setBusy(false); }
  }

  if (!graph) return <div className="grid gap-4"><Skeleton className="h-12 w-full" /><Skeleton className="h-[420px] w-full" /></div>;

  if (graph.nodes.length < 2) {
    return (
      <Card><CardBody className="py-14 text-center">
        <h2 className="text-lg font-semibold">No links to show yet</h2>
        <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-muted">{graph.nodes.length === 0 ? "You have no cases yet." : "You have one case so far."} Once you have checked a few claims, cases that share sources or wording are joined here so you can see how they connect.</p>
        <Button asChild className="mt-6"><Link href="/investigate">Check a claim</Link></Button>
      </CardBody></Card>
    );
  }

  const fs = large ? 1.5 : 1;
  const r = 15 * fs;
  const verdictCounts = new Map<VerdictKey, number>();
  for (const node of graph.nodes) verdictCounts.set(node.verdict ?? "NONE", (verdictCounts.get(node.verdict ?? "NONE") ?? 0) + 1);

  return (
    <div className="grid gap-5">
      {sample && (
        <Alert tone="warn" title="Sample data">
          <span className="mr-2 inline-block align-middle"><Badge tone="mixed">Sample data</Badge></span>
          The case network is not available yet, so you are seeing made-up example cases. Your own cases will appear here once it is.
        </Alert>
      )}

      {bursts.length > 0 && (
        <Alert tone="info" title={t("graph.banner.title")}>
          <ul className="grid gap-1">
            {bursts.map((burst) => <li key={burst.claim}>{t("graph.banner.item", { claim: burst.claim, count: burst.count, span: t(`graph.span.${burst.span.unit}`, { n: burst.span.n }) })}</li>)}
          </ul>
          <p className="mt-1.5">{t("graph.banner.note")}</p>
        </Alert>
      )}

      <Card><CardBody className="grid gap-4">
        <div role="group" aria-label="Filter by result" className="flex flex-wrap gap-2">
          {VERDICT_KEYS.filter((key) => verdictCounts.has(key)).map((key) => {
            const on = verdicts.has(key);
            return (
              <button key={key} type="button" aria-pressed={on} onClick={() => toggleVerdict(key)}
                className={cn("inline-flex min-h-10 items-center gap-2 rounded-full border border-line-strong bg-surface px-3.5 text-sm font-medium text-muted transition-colors hover:bg-subtle", on && "border-ink bg-ink text-white hover:bg-ink")}>
                <svg width="16" height="16" viewBox="-12 -12 24 24" aria-hidden><g style={{ color: on ? "#fff" : undefined }}><Marker verdict={key} r={7} selected={false} /></g></svg>
                {verdictName(key)} <span className="font-mono text-xs opacity-70">{verdictCounts.get(key)}</span>
              </button>
            );
          })}
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_auto] lg:items-end">
          <div><Label htmlFor="graph-cluster">Group</Label>
            <Select id="graph-cluster" value={cluster} onChange={(event) => setCluster(event.target.value)}>
              <option value="">All groups</option>
              {graph.clusters.map((c) => <option key={c.id} value={c.id}>{c.label} ({c.size})</option>)}
              <option value="__none__">Not in a group</option>
            </Select></div>
          <div><Label htmlFor="graph-from">Checked from</Label><Input id="graph-from" type="date" value={from} max={to || undefined} onChange={(event) => setFrom(event.target.value)} /></div>
          <div><Label htmlFor="graph-to">Checked until</Label><Input id="graph-to" type="date" value={to} min={from || undefined} onChange={(event) => setTo(event.target.value)} /></div>
          <Button type="button" variant="outline" onClick={resetFilters} disabled={!filtersOn}><X /> Clear filters</Button>
        </div>
        {cohesion && <p className="text-sm text-muted">{t(`graph.cohesion.${cohesion}`)}</p>}
        <p className="text-sm text-muted" role="status">Showing {filtered.nodes.length} of {graph.nodes.length} cases and {filtered.edges.length} link{filtered.edges.length === 1 ? "" : "s"}.</p>
      </CardBody></Card>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
            <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted" aria-label="Key">
              <li>Shape and colour show the result.{maxC > 0 && <> {t("graph.size.note")}</>}</li><li className="inline-flex items-center gap-1.5"><span className="h-0.5 w-5 bg-ink-soft" aria-hidden />Confirmed link</li><li className="inline-flex items-center gap-1.5"><span className="w-5 border-t-2 border-dashed border-ink-soft" aria-hidden />Suggested link</li>
            </ul>
            <div className="flex items-center gap-1">
              <Button type="button" size="icon" variant="ghost" aria-label="Zoom out" onClick={() => zoom(1.3)}><Minus /></Button>
              <Button type="button" size="icon" variant="ghost" aria-label="Zoom in" onClick={() => zoom(1 / 1.3)}><Plus /></Button>
              <Button type="button" size="icon" variant="ghost" aria-label="Reset view" onClick={resetView}><Maximize2 /></Button>
              <Button type="button" size="sm" variant={large ? "dark" : "outline"} aria-pressed={large} onClick={() => setLarge((v) => !v)}><Type /> Large labels</Button>
            </div>
          </div>
          {filtered.nodes.length === 0 ? (
            <div className="px-5 py-16 text-center"><p className="font-medium">No cases match these filters</p><Button className="mt-4" variant="outline" onClick={resetFilters}>Clear filters</Button></div>
          ) : (
            <svg role="group" aria-label="Case network. Tab to move between cases and links, Enter to open details." viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
              className="block h-[62vh] min-h-[360px] w-full touch-none select-none bg-bg lg:h-[640px]" onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}>
              {hulls.map((h) => (
                <g key={h.id} aria-hidden>
                  <circle cx={h.x} cy={h.y} r={h.r} fill="var(--color-subtle)" stroke="var(--color-line-strong)" strokeDasharray="3 6" />
                  <text x={h.x} y={h.y - h.r - 8} textAnchor="middle" fontSize={17 * fs} fontWeight={600} fill="var(--color-muted)" stroke="var(--color-bg)" strokeWidth={4} paintOrder="stroke">{h.label}</text>
                </g>
              ))}
              {filtered.edges.map((edge) => {
                const a = positions[edge.source], b = positions[edge.target];
                if (!a || !b) return null;
                const on = selection?.kind === "edge" && selection.id === edge.id;
                const confirmed = edge.status === "CONFIRMED";
                const label = `Link between ${nodeById.get(edge.source)?.reference} and ${nodeById.get(edge.target)?.reference}: ${linkStrengthWords(edge)}. Press Enter to see why.`;
                return (
                  <g key={edge.id} data-hit role="button" tabIndex={0} aria-label={label} aria-pressed={on} className="cursor-pointer" onClick={() => setSelection({ kind: "edge", id: edge.id })} onKeyDown={activate({ kind: "edge", id: edge.id })}>
                    <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={26} />
                    <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={on ? "var(--color-brand-ink)" : "var(--color-ink-soft)"} strokeWidth={(on ? 5 : confirmed ? 4 : edge.strength === "STRONG" ? 3 : 2) * (large ? 1.3 : 1)} strokeDasharray={confirmed ? undefined : "8 6"} opacity={on ? 1 : 0.65} />
                  </g>
                );
              })}
              {filtered.nodes.map((node) => {
                const p = positions[node.id]; if (!p) return null;
                const key: VerdictKey = node.verdict ?? "NONE";
                const on = selection?.kind === "node" && selection.id === node.id;
                const nr = r * (nodeScale(node, maxC) as number);
                return (
                  <g key={node.id} data-hit role="button" tabIndex={0} aria-pressed={on} aria-label={`Case ${node.reference}: ${verdictName(key)}. ${shortTitle(node.title, 70)}`} transform={`translate(${p.x} ${p.y})`} className="cursor-pointer" onClick={() => setSelection({ kind: "node", id: node.id })} onKeyDown={activate({ kind: "node", id: node.id })}>
                    <circle r={nr + 14} fill="transparent" />
                    <Marker verdict={key} r={nr} selected={on} />
                    <text y={nr + 22 * fs} textAnchor="middle" fontSize={16 * fs} fontWeight={600} fill="var(--color-ink)" stroke="var(--color-bg)" strokeWidth={4} paintOrder="stroke">{node.reference}</text>
                  </g>
                );
              })}
            </svg>
          )}
        </Card>

        <aside aria-label="Details" aria-live="polite" className="grid content-start gap-4">
          {selectedEdge ? (
            <Card><CardBody>
              <p className="text-xs font-semibold uppercase tracking-wider text-faint">{linkStrengthWords(selectedEdge)}</p>
              <h2 className="mt-1 text-lg font-semibold">Why these cases are linked</h2>
              <ul className="mt-3 grid gap-2">
                {[selectedEdge.source, selectedEdge.target].map((id) => { const n = nodeById.get(id); return n && (
                  <li key={id} className="rounded-md border border-line p-3"><Link href={`/investigations/${encodeURIComponent(n.id)}`} className="font-mono text-xs font-semibold text-brand-ink hover:underline">{n.reference}</Link><p className="mt-1 text-sm leading-6 text-ink-soft">{shortTitle(n.title)}</p></li>
                ); })}
              </ul>
              <h3 className="mt-4 text-sm font-semibold">What they have in common</h3>
              {selectedEdge.reasons.length > 0 ? <ul className="mt-2 grid list-disc gap-1.5 pl-5 text-sm leading-6 text-muted">{selectedEdge.reasons.map((reason, index) => <li key={`${reason.kind}-${index}`}>{safeEvidenceText(reason.text)}</li>)}</ul> : <p className="mt-2 text-sm text-muted">No reason was recorded for this link.</p>}
              <p className="mt-3 text-xs leading-5 text-faint">Links are suggestions based on shared sources and wording. They do not mean one case proves or disproves the other.</p>
              <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                <Button type="button" disabled={busy || selectedEdge.status === "CONFIRMED"} onClick={() => void review(selectedEdge, "CONFIRMED")}><Check /> {selectedEdge.status === "CONFIRMED" ? "Confirmed" : "Confirm link"}</Button>
                <Button type="button" variant="outline" disabled={busy} onClick={() => void review(selectedEdge, "REJECTED")}><X /> Reject link</Button>
              </div>
            </CardBody></Card>
          ) : selectedNode ? (
            <Card><CardBody>
              <p className="font-mono text-xs font-semibold text-faint">{selectedNode.reference}</p>
              <h2 className="mt-1 text-lg font-semibold leading-snug">{shortTitle(selectedNode.title, 160)}</h2>
              <p className="mt-3 text-sm text-muted">Result: <strong className="text-ink">{selectedNode.verdict ? verdictView(selectedNode.verdict).label : "Still being checked"}</strong></p>
              {selectedNode.confidence_score !== null && <p className="mt-1 text-sm text-muted">Evidence strength score: <span className="font-mono text-ink">{selectedNode.confidence_score}</span> out of 100. This is not proof.</p>}
              <p className="mt-1 text-sm text-muted">Checked on {new Date(selectedNode.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}</p>
              {(nodeScale(selectedNode, maxC) as number) >= 1.5 && <p className="mt-1 text-sm text-muted">{t("graph.central")}</p>}
              <p className="mt-3 text-sm text-muted">{filtered.edges.filter((e) => e.source === selectedNode.id || e.target === selectedNode.id).length} link(s) shown. Select a line to see why it is there.</p>
              {sample ? <p className="mt-4 text-sm text-faint">Sample case, so there is no page to open.</p> : <Button asChild className="mt-4"><Link href={`/investigations/${encodeURIComponent(selectedNode.id)}`}>Open case</Link></Button>}
            </CardBody></Card>
          ) : (
            <Card><CardBody>
              <h2 className="text-lg font-semibold">How to read this</h2>
              <ul className="mt-3 grid list-disc gap-2 pl-5 text-sm leading-6 text-muted">
                <li>Each shape is one of your cases. Cases about the same topic sit inside a dotted group.</li>
                <li>A line means two cases share sources or wording. Select a line to see why, then confirm or reject it.</li>
                <li>On a keyboard, press Tab to move and Enter to select.</li>
              </ul>
              {linkedCount(filtered.edges) === 0 && filtered.nodes.length > 0 && <p className="mt-3 text-sm text-muted">No links are visible with the current filters.</p>}
            </CardBody></Card>
          )}
        </aside>
      </div>

      {filtered.edges.length > 0 && (
        <details className="rounded-lg border border-line bg-surface">
          <summary className="flex min-h-12 cursor-pointer items-center px-5 text-sm font-semibold">All links as a list ({filtered.edges.length})</summary>
          <ul className="divide-y divide-line border-t border-line">
            {filtered.edges.map((edge) => (
              <li key={edge.id}><button type="button" onClick={() => setSelection({ kind: "edge", id: edge.id })} className="flex min-h-12 w-full flex-wrap items-center justify-between gap-2 px-5 py-2 text-left text-sm hover:bg-subtle">
                <span className="font-mono">{nodeById.get(edge.source)?.reference} and {nodeById.get(edge.target)?.reference}</span><span className="text-muted">{linkStrengthWords(edge)}</span>
              </button></li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
