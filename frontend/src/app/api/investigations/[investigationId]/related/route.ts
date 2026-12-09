import { NextRequest, NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

export async function GET(_request: NextRequest, { params }: { params: Promise<{ investigationId: string }> }) {
  const { investigationId } = await params;
  try {
    const response = await backendFetch(`/api/v1/investigations/${encodeURIComponent(investigationId)}/related`, { cache: "no-store" });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json({ detail: "Related cases are unavailable." }, { status: 503 });
  }
}
