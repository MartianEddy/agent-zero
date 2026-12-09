import { NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

export async function GET() {
  try {
    const response = await backendFetch(`/api/v1/graph`, { cache: "no-store" });
    return new NextResponse(response.body, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json({ detail: "The case graph is unavailable." }, { status: 503 });
  }
}
