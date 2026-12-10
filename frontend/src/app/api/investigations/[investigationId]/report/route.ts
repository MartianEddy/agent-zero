import { NextRequest, NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

// Citable evidence report. The API route may not exist yet: any non-success answer is passed on as is,
// and `?probe=1` returns only the status (no body), so the page can decide whether to show the button.
const CONTENT_TYPES = { html: "text/html; charset=utf-8", json: "application/json", pdf: "application/pdf" } as const;

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ investigationId: string }> },
) {
  const { investigationId } = await params;
  const asked = request.nextUrl.searchParams.get("format");
  const format = asked === "html" || asked === "pdf" ? asked : "json";
  const probe = request.nextUrl.searchParams.get("probe") === "1";
  try {
    const response = await backendFetch(
      `/api/v1/investigations/${encodeURIComponent(investigationId)}/report?format=${format}`,
      { cache: "no-store" },
    );
    if (probe) {
      void response.body?.cancel();
      return new NextResponse(null, { status: response.ok ? 204 : response.status === 404 ? 404 : 502, headers: { "cache-control": "private, no-store" } });
    }
    return new NextResponse(response.body, {
      status: response.status,
      headers: {
        "content-type": response.headers.get("content-type") ?? CONTENT_TYPES[format],
        // The API names the PDF after the case reference (agent-zero-AZ-XXXXX.pdf); keep that.
        "content-disposition": response.ok ? response.headers.get("content-disposition") ?? `attachment; filename="agent-zero-report-${investigationId.slice(0, 8)}.${format}"` : "",
        "cache-control": "private, no-store",
        "x-content-type-options": "nosniff",
        "content-security-policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:",
      },
    });
  } catch {
    return NextResponse.json({ detail: "The investigation API is unavailable." }, { status: 503 });
  }
}
