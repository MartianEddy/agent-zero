import { NextRequest, NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

export async function POST(request: NextRequest, { params }: { params: Promise<{ edgeId: string }> }) {
  const { edgeId } = await params;
  const body = (await request.json().catch(() => null)) as { decision?: unknown } | null;
  if (body?.decision !== "CONFIRMED" && body?.decision !== "REJECTED") {
    return NextResponse.json({ detail: "Choose confirm or reject." }, { status: 400 });
  }
  try {
    const response = await backendFetch(`/api/v1/graph/edges/${encodeURIComponent(edgeId)}/review`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ decision: body.decision }), cache: "no-store",
    });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json({ detail: "The case graph is unavailable." }, { status: 503 });
  }
}
