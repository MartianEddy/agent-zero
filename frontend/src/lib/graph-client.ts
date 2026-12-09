import { SAMPLE_GRAPH } from "./graph-fixtures";
import type { GraphData, Loaded, RelatedData, ReviewDecision } from "./graph-types";

function isGraph(value: unknown): value is GraphData {
  const v = value as GraphData | null;
  return !!v && Array.isArray(v.nodes) && Array.isArray(v.edges) && Array.isArray(v.clusters);
}

/**
 * Loads the case graph. Only "the API is not there" (404, 5xx, network failure, wrong shape) falls back to
 * sample data. A real empty graph is returned as is, so people never mistake samples for their own cases.
 */
export async function loadGraph(signal?: AbortSignal): Promise<Loaded<GraphData>> {
  try {
    const response = await fetch("/api/graph", { cache: "no-store", signal });
    if (response.ok) {
      const body: unknown = await response.json();
      if (isGraph(body)) return { data: body, sample: false };
    }
  } catch (reason) {
    if (reason instanceof DOMException && reason.name === "AbortError") throw reason;
  }
  return { data: structuredClone(SAMPLE_GRAPH), sample: true };
}

/** "unavailable" means the endpoint is not live yet; the caller says so instead of showing made-up cases. */
export async function loadRelated(id: string, signal?: AbortSignal): Promise<RelatedData | "unavailable"> {
  try {
    const response = await fetch(`/api/investigations/${encodeURIComponent(id)}/related`, { cache: "no-store", signal });
    if (!response.ok) return "unavailable";
    const body = (await response.json()) as RelatedData;
    return body && Array.isArray(body.items) ? body : "unavailable";
  } catch (reason) {
    if (reason instanceof DOMException && reason.name === "AbortError") throw reason;
    return "unavailable";
  }
}

export async function reviewEdge(edgeId: string, decision: ReviewDecision): Promise<void> {
  const response = await fetch(`/api/graph/edges/${encodeURIComponent(edgeId)}/review`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ decision }),
  });
  if (!response.ok) throw new Error("Your decision could not be saved. Please try again.");
}
