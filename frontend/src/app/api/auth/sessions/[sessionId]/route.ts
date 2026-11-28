import { NextRequest } from "next/server";
import { relay } from "@/lib/auth-proxy";

const ID = /^[0-9a-f-]{32,36}$/i;

export async function DELETE(_: NextRequest, context: { params: Promise<{ sessionId: string }> }) {
  const { sessionId } = await context.params;
  if (!ID.test(sessionId)) return new Response(null, { status: 404 });
  return relay(`/sessions/${sessionId}`, { method: "DELETE" });
}
