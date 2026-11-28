import { NextResponse } from "next/server";
import { backendFetch } from "@/lib/backend-fetch";

/** Forward an auth call to the API and pass back its status and JSON body. */
export async function relay(path: string, init: RequestInit = {}) {
  try {
    const response = await backendFetch(`/api/v1/auth${path}`, { cache: "no-store", ...init });
    if (response.status === 204) return new NextResponse(null, { status: 204 });
    const body = await response.text();
    return new NextResponse(body || null, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json({ detail: "Sign-in is unavailable. Try again shortly." }, { status: 503 });
  }
}

export function userAgentHeader(request: Request): Record<string, string> {
  const agent = request.headers.get("user-agent");
  return agent ? { "x-agent-zero-user-agent": agent.slice(0, 200) } : {};
}
