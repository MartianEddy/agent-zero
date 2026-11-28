import { NextRequest } from "next/server";
import { relay } from "@/lib/auth-proxy";

export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as { phone?: unknown; turnstile_token?: unknown };
  return relay("/otp/request", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      phone: typeof body.phone === "string" ? body.phone.slice(0, 32) : "",
      turnstile_token: typeof body.turnstile_token === "string" ? body.turnstile_token.slice(0, 2048) : null,
    }),
  });
}
