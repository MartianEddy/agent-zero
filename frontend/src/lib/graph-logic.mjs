// Pure helpers for the case network: filtering, a deterministic force layout and link wording.
// No dependencies, so the page stays small and these can be tested with node alone.

export const GRAPH_W = 1000;
export const GRAPH_H = 680;

/** @param {string} text */
function hash(text) {
  let h = 2166136261;
  for (let i = 0; i < text.length; i += 1) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0) / 4294967295;
}

/**
 * Deterministic force layout (same input, same picture, so filters never reshuffle the map).
 * Nodes of one cluster start together, linked cases pull closer, all cases push apart.
 * @returns {Record<string, {x: number, y: number}>}
 */
export function layoutGraph(nodes, edges, width = GRAPH_W, height = GRAPH_H) {
  const n = nodes.length;
  if (n === 0) return {};
  const clusterIds = [...new Set(nodes.map((node) => node.cluster_id ?? `solo:${node.id}`))].sort();
  const cx = width / 2, cy = height / 2;
  const ringX = width * 0.3, ringY = height * 0.3;
  const centers = new Map(clusterIds.map((id, i) => {
    const angle = (2 * Math.PI * i) / clusterIds.length - Math.PI / 2;
    return [id, clusterIds.length === 1 ? { x: cx, y: cy } : { x: cx + ringX * Math.cos(angle), y: cy + ringY * Math.sin(angle) }];
  }));
  const pts = nodes.map((node) => {
    const c = centers.get(node.cluster_id ?? `solo:${node.id}`);
    return { id: node.id, cluster: node.cluster_id ?? `solo:${node.id}`, x: c.x + (hash(`${node.id}x`) - 0.5) * 120, y: c.y + (hash(`${node.id}y`) - 0.5) * 120, vx: 0, vy: 0 };
  });
  const index = new Map(pts.map((p, i) => [p.id, i]));
  const links = edges.flatMap((edge) => {
    const a = index.get(edge.source), b = index.get(edge.target);
    return a === undefined || b === undefined || a === b ? [] : [{ a, b, w: edge.score }];
  });
  const rounds = n > 400 ? 80 : 220;
  for (let step = 0; step < rounds; step += 1) {
    const cool = 1 - step / rounds;
    for (let i = 0; i < n; i += 1) {
      for (let j = i + 1; j < n; j += 1) {
        let dx = pts[i].x - pts[j].x, dy = pts[i].y - pts[j].y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 0.01) { dx = hash(`${i}-${j}`) - 0.5; dy = 0.5 - hash(`${j}-${i}`); d2 = 0.5; }
        if (d2 > 90000) continue;
        const f = 5200 / d2, d = Math.sqrt(d2);
        pts[i].vx += (dx / d) * f; pts[i].vy += (dy / d) * f;
        pts[j].vx -= (dx / d) * f; pts[j].vy -= (dy / d) * f;
      }
    }
    for (const { a, b, w } of links) {
      const dx = pts[b].x - pts[a].x, dy = pts[b].y - pts[a].y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - 110) * 0.02 * (0.5 + w);
      pts[a].vx += (dx / d) * f; pts[a].vy += (dy / d) * f;
      pts[b].vx -= (dx / d) * f; pts[b].vy -= (dy / d) * f;
    }
    for (const p of pts) {
      const c = centers.get(p.cluster);
      p.vx += (c.x - p.x) * 0.012; p.vy += (c.y - p.y) * 0.012;
      p.x += Math.max(-24, Math.min(24, p.vx)) * cool; p.y += Math.max(-24, Math.min(24, p.vy)) * cool;
      p.vx *= 0.5; p.vy *= 0.5;
    }
  }
  const margin = 70;
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const sx = maxX - minX > 1 ? (width - 2 * margin) / (maxX - minX) : 1;
  const sy = maxY - minY > 1 ? (height - 2 * margin) / (maxY - minY) : 1;
  const s = Math.min(sx, sy, 2.2);
  const offX = (width - (maxX - minX) * s) / 2, offY = (height - (maxY - minY) * s) / 2;
  return Object.fromEntries(pts.map((p) => [p.id, { x: offX + (p.x - minX) * s, y: offY + (p.y - minY) * s }]));
}

/**
 * @param {{nodes: any[], edges: any[], clusters: any[]}} graph
 * @param {{verdicts?: Set<string>|null, cluster?: string, from?: string, to?: string}} filters
 *   verdicts: allowed verdict keys ("NONE" = no verdict yet); null or empty means all.
 */
export function filterGraph(graph, filters = {}) {
  const { verdicts = null, cluster = "", from = "", to = "" } = filters;
  const fromTime = from ? new Date(`${from}T00:00:00`).getTime() : null;
  const toTime = to ? new Date(`${to}T23:59:59.999`).getTime() : null;
  const nodes = graph.nodes.filter((node) => {
    if (verdicts && verdicts.size > 0 && !verdicts.has(node.verdict ?? "NONE")) return false;
    if (cluster === "__none__" ? node.cluster_id : cluster && node.cluster_id !== cluster) return false;
    const time = new Date(node.created_at).getTime();
    if (fromTime !== null && time < fromTime) return false;
    if (toTime !== null && time > toTime) return false;
    return true;
  });
  const visible = new Set(nodes.map((node) => node.id));
  const edges = graph.edges.filter((edge) => edge.status !== "REJECTED" && visible.has(edge.source) && visible.has(edge.target));
  return { nodes, edges };
}

export function linkStrengthWords(edge) {
  if (edge.status === "CONFIRMED") return "Confirmed link";
  return edge.strength === "STRONG" ? "Strong suggested link" : "Possible link";
}

export function relatedMatchWords(score) {
  return score >= 0.7 ? "Strong match" : "Possible match";
}

export function applyReview(graph, edgeId, decision) {
  return { ...graph, edges: graph.edges.map((edge) => (edge.id === edgeId ? { ...edge, status: decision } : edge)) };
}

/** Case ids that have no link left after rejecting, used for the "no links" note. */
export function linkedCount(edges) {
  const ids = new Set();
  for (const edge of edges) { ids.add(edge.source); ids.add(edge.target); }
  return ids.size;
}

// ---- Optional fields added by the case-graph backend (all may be absent on older servers) ----

/** Highest centrality in the data, or 0 when none is present. */
export function maxCentrality(nodes) {
  let max = 0;
  for (const node of nodes ?? []) if (typeof node?.centrality === "number" && Number.isFinite(node.centrality) && node.centrality > max) max = node.centrality;
  return max;
}

/**
 * Size multiplier for a case: 1 when centrality is absent, up to 1.8 for the most connected case.
 * Relative to the busiest case, so it works whatever scale the server uses.
 */
export function nodeScale(node, max) {
  const c = node?.centrality;
  if (typeof c !== "number" || !Number.isFinite(c) || c <= 0 || !(max > 0)) return 1;
  return 1 + 0.8 * Math.min(1, c / max);
}

/** "high" | "mid" | "low" from a 0..1 cohesion, or null when the server did not send one. */
export function cohesionLevel(cohesion) {
  if (typeof cohesion !== "number" || !Number.isFinite(cohesion)) return null;
  return cohesion >= 0.6 ? "high" : cohesion >= 0.35 ? "mid" : "low";
}

/** Whole span of a burst as { unit: "minutes" | "hours", n }. */
export function burstSpan(startedAt, endedAt) {
  const a = new Date(startedAt).getTime();
  const b = new Date(endedAt).getTime();
  const minutes = Number.isFinite(a) && Number.isFinite(b) ? Math.max(1, Math.round(Math.abs(b - a) / 60000)) : 1;
  return minutes < 90 ? { unit: "minutes", n: minutes } : { unit: "hours", n: Math.round(minutes / 60) };
}

/**
 * Claim bursts for the banner: the same claim submitted several times in a short window.
 * Reads graph.bursts, or the per-group lists when that is missing. Returns [] when absent.
 * @returns {{claim: string, count: number, span: {unit: string, n: number}}[]}
 */
export function readBursts(graph) {
  const raw = Array.isArray(graph?.bursts) ? graph.bursts : (graph?.clusters ?? []).flatMap((c) => (Array.isArray(c?.bursts) ? c.bursts : []));
  const seen = new Set();
  const out = [];
  for (const b of raw) {
    if (!b || typeof b.claim !== "string" || !b.claim.trim()) continue;
    const ids = Array.isArray(b.case_ids) ? b.case_ids.length : 0;
    const count = typeof b.count === "number" ? b.count : ids;
    if (count < 2) continue;
    const key = b.claim.trim().toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ claim: b.claim.trim().slice(0, 140), count, span: burstSpan(b.started_at, b.ended_at) });
  }
  return out.sort((x, y) => y.count - x.count).slice(0, 3);
}
