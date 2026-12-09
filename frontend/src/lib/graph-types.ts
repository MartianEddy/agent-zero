import type { FindingStatus } from "@/app/investigate/types";

// Shapes fixed by docs/architecture/algorithms/CONTRACT.md section 2.
export type EdgeReason = { kind: string; value: number; text: string };
export type GraphNode = {
  id: string;
  reference: string;
  title: string;
  status: string;
  verdict: FindingStatus | null;
  confidence_score: number | null;
  cluster_id: string | null;
  created_at: string;
};
export type EdgeStatus = "SUGGESTED" | "CONFIRMED" | "REJECTED";
export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  score: number;
  strength: "SUGGESTED" | "STRONG";
  status: EdgeStatus;
  reasons: EdgeReason[];
};
export type GraphCluster = { id: string; label: string; size: number; case_ids: string[] };
export type GraphData = { nodes: GraphNode[]; edges: GraphEdge[]; clusters: GraphCluster[] };
export type RelatedItem = { id: string; reference: string; score: number; reasons: EdgeReason[] };
export type RelatedData = { items: RelatedItem[] };
export type ReviewDecision = "CONFIRMED" | "REJECTED";

export type Loaded<T> = { data: T; sample: boolean };
