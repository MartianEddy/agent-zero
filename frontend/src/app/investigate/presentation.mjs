const STATUS_COPY = {
  SUPPORTED: {
    icon: "✓",
    label: "Evidence supports this claim",
    explanation: "Available reliable evidence supports this claim.",
  },
  CONTRADICTED: {
    icon: "×",
    label: "Evidence challenges this claim",
    explanation: "Reliable evidence conflicts with this claim.",
  },
  INSUFFICIENT_EVIDENCE: {
    icon: "○",
    label: "Not enough evidence yet",
    explanation: "We couldn’t confirm or challenge this claim from the material we were able to review. That does not mean the claim is false.",
  },
  PARTLY_TRUE: {
    icon: "?",
    label: "Some parts or meanings are supported",
    explanation: "The evidence supports some parts or interpretations of the claim, while others need context or differ.",
  },
  NOT_VERIFIABLE: {
    icon: "—",
    label: "Not verifiable as a factual claim",
    explanation: "This is an opinion, prediction or claim that cannot be checked as framed.",
  },
};

const PROVENANCE_COPY = {
  VALID: {
    label: "Content credentials found",
    explanation: "Attached content credentials were found and checked on the uploaded file.",
    limitation: "These details do not establish whether the event shown or the claim is true.",
  },
  NOT_PRESENT: {
    label: "No content credentials found",
    explanation: "No supported origin credentials were attached to this image.",
    limitation: "Their absence does not mean an image is fake or manipulated.",
  },
  INVALID: {
    label: "Credentials could not be checked",
    explanation: "Content credentials were present, but Agent 0 could not confirm their details.",
    limitation: "Failed validation does not establish that the image or depicted event is false.",
  },
  INDETERMINATE: {
    label: "Couldn’t confirm the credentials",
    explanation: "Some details about these content credentials could not be confirmed.",
    limitation: "An incomplete validation does not establish authenticity or manipulation.",
  },
  UNSUPPORTED: {
    label: "Couldn’t read these credentials",
    explanation: "Agent 0 could not read this credential format.",
    limitation: "Unsupported credentials do not establish authenticity or manipulation.",
  },
  ERROR: {
    label: "Image origin check unavailable",
    explanation: "Agent 0 could not complete the image origin check.",
    limitation: "No authenticity conclusion was drawn.",
  },
};

const STAGE_COPY = {
  RECEIVED: "Understanding what you shared",
  PROCESSING: "Preparing the investigation",
  ANALYZING: "Examining what you shared",
  RESEARCHING: "Searching for sources",
  CORROBORATING: "Comparing what the evidence says",
  GENERATING_BRIEF: "Preparing the result",
  COMPLETE: "Review complete",
  NEEDS_REVIEW: "Part of the investigation needs review",
  FAILED: "Part of the investigation could not be completed",
  CANCELLED: "Investigation stopped",
};

const PROGRESS_STEP_BY_STAGE = {
  RECEIVED: 0,
  PROCESSING: 0,
  ANALYZING: 0,
  RESEARCHING: 1,
  CORROBORATING: 2,
  GENERATING_BRIEF: 3,
};

const PRIVATE_TEXT_PATTERNS = [
  /-----BEGIN [^-]+-----[\s\S]*?-----END [^-]+-----/gi,
  /(?:https?:\/\/|www\.)\S+/gi,
  /[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g,
  /(?:private|private-derived)\/[\w./-]+/gi,
  /\/(?:home|tmp|var|mnt|Users|Volumes)\/[^\s"'<>]+/gi,
  /\b[A-Z]:\\(?:Users|Temp|Windows)\\[^\s"'<>]+/gi,
  /(?<!\w)[+-]?\d{1,3}\.\d{4,}\s*[,/]\s*[+-]?\d{1,3}\.\d{4,}(?!\w)/g,
];

/** @param {string} value */
export function safeEvidenceText(value) {
  return PRIVATE_TEXT_PATTERNS.reduce((text, pattern) => text.replace(pattern, "[redacted]"), value);
}

/** @param {string} status */
export function statusPresentation(status) {
  return STATUS_COPY[status] ?? {
    icon: "?",
    label: "Under review",
    explanation: "Review the linked evidence and limitations before drawing a conclusion.",
  };
}

/** @param {string} content */
export function inferInputType(content) {
  return /^https?:\/\//i.test(content.trim()) ? "URL" : "TEXT";
}

/** @param {string | null | undefined} status */
export function provenancePresentation(status) {
  return PROVENANCE_COPY[status] ?? PROVENANCE_COPY.ERROR;
}

/** @param {string[]} declarations */
export function aiDeclarationCopy(declarations) {
  return declarations.some((item) => item === "GENERATIVE_AI_CREATION_DECLARED" || item === "GENERATIVE_AI_CONTRIBUTION_DECLARED")
    ? "AI use was declared. The image’s attached origin information states that generative AI was used during its creation or editing."
    : null;
}

/** A cautious direct answer for AI-origin questions when no factual claim was extracted. */
export function imageOriginAnswer(question, provenanceStatus, declarations = []) {
  if (!/\b(ai[- ]?generated|synthetic|deepfake|made by ai|created with ai|ai[- ]?made)\b/i.test(question)) return null;
  const declaration = aiDeclarationCopy(declarations);
  if (declaration) return `${declaration} This reports the attached declaration; it does not independently prove how the image was made.`;
  if (provenanceStatus === "NOT_PRESENT") {
    return "I can’t determine whether this image was AI-generated from its appearance. No supported Content Credentials were found; that absence does not mean the image is AI-generated. An original upload or source page is needed to investigate its origin.";
  }
  if (["INVALID", "INDETERMINATE", "UNSUPPORTED", "ERROR"].includes(provenanceStatus)) {
    return "I can’t determine whether this image was AI-generated from its appearance. Agent 0 could not confirm its Content Credentials in this run, and no reverse-image search was performed. Share the original post or source page to investigate where it came from.";
  }
  return "I can’t determine whether this image was AI-generated from its appearance alone. A source page, original upload, or verifiable Content Credentials could provide useful origin information.";
}

/** @param {import('./types').Finding} finding @param {import('./types').Evidence[]} evidence */
export function findingEvidenceReferences(finding, evidence) {
  return finding.evidence_ids.flatMap((id) => {
    const item = evidence.find((candidate) => candidate.id === id);
    return item ? [item] : [];
  });
}

/** @param {import('./types').Results} results @param {boolean} reviewComplete */
export function unknownsFromResults(results, reviewComplete = true) {
  if (!reviewComplete) return [];
  const unknowns = [];
  if (results.claims.length === 0) {
    unknowns.push("We couldn’t identify a specific, checkable claim in the submitted request yet.");
  }
  const findingsWithoutEvidence = results.findings.some((finding) => (finding.evidence_ids ?? []).length === 0);
  if (results.evidence_coverage.claims_without_linked_evidence > 0 || findingsWithoutEvidence) {
    unknowns.push("No evidence is linked to one or more claims, so those claims could not be assessed from source content.");
  }
  if (results.sources.length > 0 && results.evidence_coverage.sources_retrieved === 0) {
    unknowns.push(`${results.sources.length} source candidate${results.sources.length === 1 ? " was" : "s were"} found, but no page content could be retrieved. Candidate titles are leads, not evidence.`);
  }
  const provenance = results.evidence.find((item) => item.provenance)?.provenance;
  if (provenance?.status === "NOT_PRESENT") {
    unknowns.push("No supported Content Credentials were present; this does not indicate synthetic or manipulated media.");
  }
  if (results.findings.some((item) => item.status === "PARTLY_TRUE")) {
    unknowns.push("Retrieved evidence conflicts or leaves a material question unresolved.");
  }
  if (unknowns.length === 0 && results.findings.length > 0) {
    unknowns.push("No additional unknowns were recorded in this brief.");
  }
  return [...new Set(unknowns)];
}

/** @param {import('./types').Results} results @param {boolean} reviewComplete */
export function recommendedNextSteps(results, reviewComplete = true) {
  if (!reviewComplete) return [];
  const hasImageContext = results.media_assets?.some((asset) => asset.media_type === "IMAGE")
    || results.evidence.some((item) => Boolean(item.provenance));
  if (results.claims.length === 0) {
    const steps = [];
    if (hasImageContext) {
      steps.push("Share the original post or source page where you found the image.");
      steps.push("An external reverse-image search may help trace earlier appearances; Agent 0 did not perform one.");
    } else {
      steps.push("Share the exact statement you want checked, including who or what it concerns and any relevant date or place.");
    }
    return steps;
  }
  if (results.findings.every((item) => item.status === "SUPPORTED" || item.status === "CONTRADICTED") && results.evidence.length > 0) {
    return [];
  }
  const steps = [];
  if (results.sources.length === 0 || results.evidence_coverage.sources_retrieved === 0) {
    steps.push("Open a source candidate and provide an accessible primary source or article with the relevant passage.");
  }
  steps.push("Check for an official statement and compare it with an independent source.");
  if (hasImageContext) {
    steps.push("Share the original media upload and consider an external reverse-image search; Agent 0 did not perform one.");
  }
  return steps;
}

/** @param {import('./types').Results} results */
export function visualAnalysisNotice(results) {
  const failed = results.usage_summary?.limitations.some((item) => item.toLowerCase().includes("visual interpretation was unavailable"));
  return failed
    ? "We couldn’t examine what is visible in the image, but origin details, file information, and source information remain available."
    : null;
}

/** @param {string} stage @param {import('./types').Results | null} [results] */
export function stagePresentation(stage, results = null) {
  if (stage === "RESEARCHING" && results?.search_traces?.length) {
    const queries = results.search_traces.map((trace) => trace.query ?? "").join(" ").toLowerCase();
    const recent = queries.includes("prioritize current information and dated sources");
    const historical = queries.includes("prioritize historical context and original records");
    if (recent && historical) return "Searching recent coverage and historical context";
    if (recent) return "Searching recent coverage";
    if (historical) return "Finding historical context";
  }
  return STAGE_COPY[stage] ?? "Preparing investigation";
}

/** @param {import('./types').Source} source @param {import('./types').Results['search_traces']} traces */
export function sourceResearchLane(source, traces) {
  const query = traces.find((trace) => trace.id === source.discovery_trace_id)?.query?.toLowerCase() ?? "";
  if (query.includes("prioritize current information and dated sources")) return "RECENT";
  if (query.includes("prioritize historical context and original records")) return "HISTORICAL";
  return "OTHER";
}

/** @param {string} submittedText @param {string} receivedAt */
export function relativeDateBasis(submittedText, receivedAt) {
  if (!/\b(today|yesterday|last week|\d{1,2}\s+days?\s+ago)\b/i.test(submittedText)) return null;
  const received = new Date(receivedAt);
  if (!Number.isFinite(received.getTime())) return null;
  const date = new Date(Date.UTC(received.getUTCFullYear(), received.getUTCMonth(), received.getUTCDate()));
  const receivedLabel = new Intl.DateTimeFormat("en", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(received);
  const values = [];
  if (/\btoday\b/i.test(submittedText)) values.push(`today = ${date.toISOString().slice(0, 10)}`);
  if (/\byesterday\b/i.test(submittedText)) {
    const yesterday = new Date(date);
    yesterday.setUTCDate(yesterday.getUTCDate() - 1);
    values.push(`yesterday = ${yesterday.toISOString().slice(0, 10)}`);
  }
  const ago = [...submittedText.matchAll(/\b(\d{1,2})\s+days?\s+ago\b/gi)];
  for (const match of ago) {
    const resolved = new Date(date);
    resolved.setUTCDate(resolved.getUTCDate() - Number(match[1]));
    values.push(`${match[0]} = ${resolved.toISOString().slice(0, 10)}`);
  }
  if (/\blast week\b/i.test(submittedText)) {
    const weekdayOffset = (date.getUTCDay() + 6) % 7;
    const monday = new Date(date);
    monday.setUTCDate(monday.getUTCDate() - weekdayOffset - 7);
    const sunday = new Date(monday);
    sunday.setUTCDate(sunday.getUTCDate() + 6);
    values.push(`last week = ${monday.toISOString().slice(0, 10)} to ${sunday.toISOString().slice(0, 10)}`);
  }
  return `Date basis: submitted ${receivedLabel} UTC; ${values.join("; ")}. The submitter’s timezone was not recorded.`;
}

/** @param {string | null | undefined} value */
export function publicationDateLabel(value) {
  if (typeof value !== "string") return null;
  const datePart = value.match(/^\d{4}-\d{2}-\d{2}/)?.[0];
  if (!datePart) return null;
  const date = new Date(`${datePart}T00:00:00Z`);
  if (!Number.isFinite(date.getTime())) return null;
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" }).format(date);
}

/** @param {string} stage */
export function progressStepForStage(stage) {
  return PROGRESS_STEP_BY_STAGE[stage] ?? 0;
}

/** @param {string} relationship */
export function relationshipPresentation(relationship) {
  const labels = {
    SUPPORTS: "Supports this",
    CONTRADICTS: "Challenges this",
    CONTEXTUALIZES: "Adds context",
    MENTIONS: "Mentions",
    UNKNOWN: "Not yet assessed",
    DERIVES_FROM: "Shares an origin with",
    DUPLICATES: "Similar reporting",
    UNRELATED: "Unrelated",
    CITES: "Cites",
  };
  return labels[relationship] ?? "Context";
}

/** @param {string} content */
export function technicalMetadata(content) {
  const marker = "Safe decoded fields: ";
  const start = content.indexOf(marker);
  if (start < 0) return [];
  const end = content.indexOf(". Analyzed", start);
  if (end < 0) return [];
  try {
    const data = JSON.parse(content.slice(start + marker.length, end));
    return [
      ["Format", data.format],
      ["Dimensions", Number.isFinite(data.width) && Number.isFinite(data.height) ? `${data.width} × ${data.height}` : null],
      ["Transparency", data.alpha_present === true ? "Present" : data.alpha_present === false ? "Not detected" : null],
      ["Orientation metadata", data.orientation_present === true ? "Present" : data.orientation_present === false ? "Not detected" : null],
    ].filter((item) => item[1]);
  } catch {
    return [];
  }
}

const NORMALIZATION_LIMITATION = "EXIF and C2PA provenance were not analyzed in this pass.";

/**
 * Plain wording for a media limitation. Specific mappings come first, so each failure says which check
 * did not finish. Only an unrecognised media message falls through to the general sentence.
 * @param {string} value
 */
export function humanizeLimitation(value) {
  if (/C2PA|content credentials?.*(failed|error|did not complete|could not)|(?:failed|error|did not complete).*content credentials?/i.test(value)) {
    return "Agent 0 couldn’t check the content credentials attached to this image.";
  }
  if (/FILE_METADATA|file details could not be read/i.test(value)) return "The file details could not be read.";
  if (/PERCEPTUAL_HASH|image fingerprint could not/i.test(value)) {
    return "The image fingerprint could not be made, so it was not compared with earlier checks.";
  }
  if (/EXIF/i.test(value)) return "Some information stored in the image file was unavailable.";
  if (/visual interpretation|visual analysis|VISUAL_(REVIEW|OBSERVATION)|VISION/i.test(value)) return "Agent 0 couldn’t examine what is visible in the image.";
  if (/No video keyframes could be extracted|KEYFRAME.*(failed|error)/i.test(value)) return "No still frames could be taken from the video.";
  if (/Could not extract the video frame/i.test(value)) return "Some frames could not be taken from the video.";
  if (/provider|pipeline|analyzer|MEDIA_|MediaAnalysisRun|analysis failed|media check could not/i.test(value)) {
    return "One of the image checks could not be finished.";
  }
  return safeEvidenceText(value);
}

/** @param {{ evidence?: { method?: string; limitations?: string | null; provenance?: { limitations?: string[] } | null }[]; brief?: { limitations?: string[] } | null }} results */
export function presentedLimitations(results) {
  const metadataWasAnalyzed = results.evidence?.some((item) => item.method === "MEDIA_TECHNICAL_METADATA") ?? false;
  const limitations = [
    ...(results.brief?.limitations ?? []),
    ...(results.evidence ?? []).map((item) => item.limitations).filter(Boolean),
    ...(results.evidence ?? []).flatMap((item) => item.provenance?.limitations ?? []),
  ];
  return limitations
    .filter((item) => !(metadataWasAnalyzed && item === NORMALIZATION_LIMITATION))
    // Per-passage notes are shown on each passage in plain words, so they are not repeated here.
    .filter((item) => !/Deterministically selected|Localization does not establish/i.test(item))
    .map(humanizeLimitation)
    .filter((item, index, all) => all.indexOf(item) === index)
    .slice(0, 8);
}

/** @param {string} content */
export function visualObservations(content) {
  const marker = "Structured visual observations (not forensic findings): ";
  const start = content.indexOf(marker);
  if (start < 0) return [];
  try {
    const values = JSON.parse(content.slice(start + marker.length));
    if (!Array.isArray(values)) return [];
    return values.slice(0, 12).flatMap((item) => {
      if (!item || typeof item.observation !== "string") return [];
      return [{
        observation: safeEvidenceText(item.observation),
        relevance: typeof item.relevance === "string" ? safeEvidenceText(item.relevance) : "",
        limitations: Array.isArray(item.limitations)
          ? item.limitations.filter((value) => typeof value === "string").slice(0, 5).map(safeEvidenceText)
          : [],
      }];
    });
  } catch {
    return [];
  }
}

/** @param {unknown} error */
export function uploadErrorMessage(error) {
  const value = typeof error === "object" && error !== null ? error : {};
  const code = "code" in value && typeof value.code === "string" ? value.code : "";
  const messages = {
    REQUIRED_DEPENDENCY_UNAVAILABLE: "Agent 0’s investigation service is temporarily unavailable. Try again shortly.",
    UPLOAD_TOO_LARGE: "This file exceeds the 25 MB upload limit.",
    UNSUPPORTED_MEDIA_TYPE: "Choose a JPEG, PNG or WebP image, or an MP4 or WebM video.",
    IMAGE_PIXEL_LIMIT_EXCEEDED: "This image is too large to process safely.",
    INVALID_MEDIA: "Agent 0 could not read this media file.",
    IMAGE_DECODE_FAILED: "Agent 0 could not safely decode this image.",
  };
  if (messages[code]) return messages[code];
  if ("message" in value && typeof value.message === "string") return value.message;
  if (typeof error === "string") return error;
  return "The request could not be completed. Try again.";
}
