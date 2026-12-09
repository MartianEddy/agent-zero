import type { GraphData, RelatedData } from "./graph-types";

// Made-up cases used only while the case graph API is unavailable. The page labels them as sample data.
const day = (n: number) => new Date(Date.UTC(2026, 10, n, 9, 0, 0)).toISOString();

export const SAMPLE_GRAPH: GraphData = {
  nodes: [
    { id: "s1", reference: "AZ-SAMP01", title: "The central bank cut its policy rate to 9 percent", status: "COMPLETE", verdict: "SUPPORTED", confidence_score: 88, cluster_id: "c-rates", created_at: day(2) },
    { id: "s2", reference: "AZ-SAMP02", title: "Interest rates were cut twice this year", status: "COMPLETE", verdict: "PARTLY_TRUE", confidence_score: 71, cluster_id: "c-rates", created_at: day(4) },
    { id: "s3", reference: "AZ-SAMP03", title: "The policy rate is now the lowest in a decade", status: "COMPLETE", verdict: "INSUFFICIENT_EVIDENCE", confidence_score: null, cluster_id: "c-rates", created_at: day(6) },
    { id: "s4", reference: "AZ-SAMP04", title: "Banks must now lend at 9 percent", status: "COMPLETE", verdict: "CONTRADICTED", confidence_score: 84, cluster_id: "c-rates", created_at: day(9) },
    { id: "s5", reference: "AZ-SAMP05", title: "Schools will stay closed for two weeks", status: "COMPLETE", verdict: "CONTRADICTED", confidence_score: 90, cluster_id: "c-schools", created_at: day(3) },
    { id: "s6", reference: "AZ-SAMP06", title: "The ministry announced a new school calendar", status: "COMPLETE", verdict: "SUPPORTED", confidence_score: 82, cluster_id: "c-schools", created_at: day(5) },
    { id: "s7", reference: "AZ-SAMP07", title: "Term two starts a week later than planned", status: "COMPLETE", verdict: "SUPPORTED", confidence_score: 79, cluster_id: "c-schools", created_at: day(8) },
    { id: "s8", reference: "AZ-SAMP08", title: "Free school meals will end next term", status: "COMPLETE", verdict: "NOT_VERIFIABLE", confidence_score: null, cluster_id: "c-schools", created_at: day(11) },
    { id: "s9", reference: "AZ-SAMP09", title: "A new vaccine drive reaches every county", status: "COMPLETE", verdict: "PARTLY_TRUE", confidence_score: 66, cluster_id: "c-health", created_at: day(7) },
    { id: "s10", reference: "AZ-SAMP10", title: "The health ministry confirmed 2 million doses delivered", status: "COMPLETE", verdict: "SUPPORTED", confidence_score: 91, cluster_id: "c-health", created_at: day(10) },
    { id: "s11", reference: "AZ-SAMP11", title: "Clinics ran out of doses in three counties", status: "COMPLETE", verdict: "INSUFFICIENT_EVIDENCE", confidence_score: null, cluster_id: "c-health", created_at: day(12) },
    { id: "s12", reference: "AZ-SAMP12", title: "A photo shows queues at a clinic last week", status: "COMPLETE", verdict: "CONTRADICTED", confidence_score: 77, cluster_id: "c-health", created_at: day(13) },
    { id: "s13", reference: "AZ-SAMP13", title: "The national football team will play in Lagos", status: "COMPLETE", verdict: "SUPPORTED", confidence_score: 85, cluster_id: null, created_at: day(1) },
    { id: "s14", reference: "AZ-SAMP14", title: "A new bridge opens next month", status: "RESEARCHING", verdict: null, confidence_score: null, cluster_id: null, created_at: day(14) },
  ],
  edges: [
    { id: "e1", source: "s1", target: "s2", score: 0.82, strength: "STRONG", status: "SUGGESTED", reasons: [{ kind: "shared_domain", value: 0.6, text: "Both cite the central bank website" }, { kind: "claim_sim", value: 0.71, text: "The wording of the claims is very similar" }] },
    { id: "e2", source: "s1", target: "s3", score: 0.74, strength: "STRONG", status: "CONFIRMED", reasons: [{ kind: "shared_url", value: 0.9, text: "Both cite the same rate announcement page" }] },
    { id: "e3", source: "s1", target: "s4", score: 0.55, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "entity_overlap", value: 0.5, text: "Both mention the central bank and commercial banks" }, { kind: "claim_sim", value: 0.4, text: "Some of the same words appear in both claims" }] },
    { id: "e4", source: "s2", target: "s3", score: 0.46, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "claim_sim", value: 0.46, text: "Both are about the direction of interest rates" }] },
    { id: "e5", source: "s5", target: "s6", score: 0.88, strength: "STRONG", status: "SUGGESTED", reasons: [{ kind: "shared_url", value: 0.9, text: "Both cite the same ministry statement" }, { kind: "entity_overlap", value: 0.7, text: "Both mention the Ministry of Education" }] },
    { id: "e6", source: "s6", target: "s7", score: 0.77, strength: "STRONG", status: "SUGGESTED", reasons: [{ kind: "claim_sim", value: 0.8, text: "Both are about the school calendar" }] },
    { id: "e7", source: "s5", target: "s7", score: 0.5, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "shared_domain", value: 0.6, text: "Both cite the same news site" }] },
    { id: "e8", source: "s7", target: "s8", score: 0.38, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "entity_overlap", value: 0.4, text: "Both mention the school system" }] },
    { id: "e9", source: "s9", target: "s10", score: 0.79, strength: "STRONG", status: "SUGGESTED", reasons: [{ kind: "shared_domain", value: 0.6, text: "Both cite the health ministry website" }, { kind: "claim_sim", value: 0.6, text: "Both are about vaccine doses delivered" }] },
    { id: "e10", source: "s10", target: "s11", score: 0.61, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "entity_overlap", value: 0.6, text: "Both mention vaccine doses and counties" }] },
    { id: "e11", source: "s11", target: "s12", score: 0.43, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "claim_sim", value: 0.43, text: "Both are about clinic queues and shortages" }] },
    { id: "e12", source: "s9", target: "s11", score: 0.52, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "claim_sim", value: 0.5, text: "Both are about reaching every county" }] },
    { id: "e13", source: "s4", target: "s9", score: 0.36, strength: "SUGGESTED", status: "SUGGESTED", reasons: [{ kind: "shared_domain", value: 0.4, text: "Both cite the same national newspaper" }] },
  ],
  clusters: [
    { id: "c-rates", label: "Interest rates", size: 4, case_ids: ["s1", "s2", "s3", "s4"] },
    { id: "c-schools", label: "School calendar", size: 4, case_ids: ["s5", "s6", "s7", "s8"] },
    { id: "c-health", label: "Vaccine drive", size: 4, case_ids: ["s9", "s10", "s11", "s12"] },
  ],
};

export const SAMPLE_RELATED: RelatedData = {
  items: [
    { id: "s2", reference: "AZ-SAMP02", score: 0.82, reasons: [{ kind: "shared_domain", value: 0.6, text: "Both cite the central bank website" }] },
    { id: "s3", reference: "AZ-SAMP03", score: 0.46, reasons: [{ kind: "claim_sim", value: 0.46, text: "Both are about the direction of interest rates" }] },
  ],
};
