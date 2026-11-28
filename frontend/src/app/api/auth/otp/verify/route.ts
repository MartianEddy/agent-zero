import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";
import { SESSION_COOKIE, backendFetch } from "@/lib/backend-fetch";
import { userAgentHeader } from "@/lib/auth-proxy";

// The session token goes straight into an httpOnly cookie and is never sent to page scripts.
export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as { phone?: unknown; code?: unknown };
  const phone = typeof body.phone === "string" && body.phone.trim() ? body.phone.slice(0, 32) : null;
  const code = typeof body.code === "string" ? body.code.slice(0, 32) : "";
  try {
    const response = await backendFetch(`/api/v1/auth/otp/verify`, {
      method: "POST",
      headers: { "content-type": "application/json", ...userAgentHeader(request) },
      body: JSON.stringify({ phone, code }),
      cache: "no-store",
    });
    if (!response.ok) {
      const data = (await response.json().catch(() => null)) as { detail?: string } | null;
      const detail = response.status === 404 ? "Sign-in is not available yet." : (data?.detail ?? "Sign-in failed. Try again.");
      return NextResponse.json({ detail }, { status: response.status });
    }
    const data = (await response.json()) as { session_token: string; expires_at: string };
    (await cookies()).set(SESSION_COOKIE, data.session_token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      expires: new Date(data.expires_at),
    });
    return NextResponse.json({ ok: true });
  } catch {
    return NextResponse.json({ detail: "Sign-in is unavailable. Try again shortly." }, { status: 503 });
  }
}
