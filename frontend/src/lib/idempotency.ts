import type { NextRequest } from "next/server";
import { safeIdempotencyKey } from "@/lib/intake.mjs";

/** Copies a valid Idempotency-Key from the browser request onto the request sent to the API. */
export function withIdempotencyKey(request: NextRequest, headers: Headers = new Headers()): Headers {
  const key = safeIdempotencyKey(request.headers.get("idempotency-key"));
  if (key) headers.set("idempotency-key", key);
  return headers;
}
