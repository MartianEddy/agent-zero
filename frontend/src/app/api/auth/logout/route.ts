import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { SESSION_COOKIE, backendFetch } from "@/lib/backend-fetch";

export async function POST() {
  try {
    await backendFetch(`/api/v1/auth/logout`, { method: "POST", cache: "no-store" });
  } catch {
    // The cookie is cleared either way; the server session also expires on its own.
  }
  (await cookies()).delete(SESSION_COOKIE);
  return NextResponse.json({ ok: true });
}
