import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { SESSION_COOKIE, backendFetch } from "@/lib/backend-fetch";

export async function DELETE() {
  try {
    const response = await backendFetch(`/api/v1/auth/account`, { method: "DELETE", cache: "no-store" });
    if (!response.ok) return NextResponse.json({ detail: "Could not delete the account." }, { status: response.status });
  } catch {
    return NextResponse.json({ detail: "Could not delete the account. Try again shortly." }, { status: 503 });
  }
  (await cookies()).delete(SESSION_COOKIE);
  return NextResponse.json({ ok: true });
}
