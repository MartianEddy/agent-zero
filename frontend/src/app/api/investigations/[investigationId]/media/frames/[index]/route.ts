import { NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ investigationId: string; index: string }> },
) {
  const { investigationId, index } = await params;
  if (!/^\d{1,3}$/.test(index)) return NextResponse.json({ detail: "Frame not found" }, { status: 404 });
  try {
    const response = await backendFetch(
      `/api/v1/investigations/${encodeURIComponent(investigationId)}/media/frames/${index}`,
      { cache: "no-store" },
    );
    return new NextResponse(response.body, {
      status: response.status,
      headers: {
        "content-type": response.headers.get("content-type") ?? "application/octet-stream",
        "cache-control": "private, no-store",
        "x-content-type-options": "nosniff",
      },
    });
  } catch {
    return NextResponse.json({ detail: "Frame is unavailable." }, { status: 503 });
  }
}
