import { NextRequest, NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";
import { withIdempotencyKey } from "@/lib/idempotency";

export async function POST(request: NextRequest) {
  try {
    const form = await request.formData();
    const headers = withIdempotencyKey(request);
    const response = await backendFetch(`/api/v1/investigations/media`, {
      method: "POST",
      headers,
      body: form,
      cache: "no-store",
    });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json(
      { detail: "The investigation API is unavailable. Start the backend and try again." },
      { status: 503 },
    );
  }
}
