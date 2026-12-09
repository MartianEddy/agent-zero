import test from "node:test";
import assert from "node:assert/strict";
import { applyReview, filterGraph, layoutGraph, linkStrengthWords, relatedMatchWords } from "./graph-logic.mjs";

const graph = {
  nodes: [
    { id: "a", verdict: "SUPPORTED", cluster_id: "c1", created_at: "2026-11-02T09:00:00Z" },
    { id: "b", verdict: "CONTRADICTED", cluster_id: "c1", created_at: "2026-11-10T09:00:00Z" },
    { id: "c", verdict: null, cluster_id: null, created_at: "2026-11-12T09:00:00Z" },
  ],
  edges: [
    { id: "e1", source: "a", target: "b", score: 0.8, strength: "STRONG", status: "SUGGESTED" },
    { id: "e2", source: "b", target: "c", score: 0.4, strength: "SUGGESTED", status: "REJECTED" },
  ],
  clusters: [],
};

test("verdict filter keeps matching nodes and drops edges to hidden nodes", () => {
  const r = filterGraph(graph, { verdicts: new Set(["SUPPORTED"]) });
  assert.deepEqual(r.nodes.map((n) => n.id), ["a"]);
  assert.equal(r.edges.length, 0);
});

test("cases without a verdict are filterable as NONE", () => {
  assert.deepEqual(filterGraph(graph, { verdicts: new Set(["NONE"]) }).nodes.map((n) => n.id), ["c"]);
});

test("cluster and date filters combine; rejected edges are hidden", () => {
  assert.deepEqual(filterGraph(graph, { cluster: "c1" }).nodes.map((n) => n.id), ["a", "b"]);
  assert.deepEqual(filterGraph(graph, { from: "2026-11-05" }).nodes.map((n) => n.id), ["b", "c"]);
  assert.deepEqual(filterGraph(graph, { to: "2026-11-05" }).nodes.map((n) => n.id), ["a"]);
  assert.deepEqual(filterGraph(graph, {}).edges.map((e) => e.id), ["e1"]);
});

test("layout is deterministic, finite and inside the canvas", () => {
  const one = layoutGraph(graph.nodes, graph.edges);
  const two = layoutGraph(graph.nodes, graph.edges);
  assert.deepEqual(one, two);
  for (const p of Object.values(one)) {
    assert.ok(Number.isFinite(p.x) && Number.isFinite(p.y));
    assert.ok(p.x >= 0 && p.x <= 1000 && p.y >= 0 && p.y <= 680);
  }
  assert.deepEqual(layoutGraph([], []), {});
  assert.equal(Object.keys(layoutGraph([graph.nodes[0]], [])).length, 1);
});

test("review updates one edge", () => {
  const next = applyReview(graph, "e1", "CONFIRMED");
  assert.equal(next.edges[0].status, "CONFIRMED");
  assert.equal(graph.edges[0].status, "SUGGESTED");
  assert.equal(linkStrengthWords(next.edges[0]), "Confirmed link");
  assert.equal(linkStrengthWords(graph.edges[1]), "Possible link");
  assert.equal(relatedMatchWords(0.8), "Strong match");
});
