import { NextResponse } from "next/server";
import { getAuthState } from "@/lib/auth";

// "enabled: false" lets the header hide the sign-in link while the feature is switched off.
export async function GET() {
  const state = await getAuthState();
  if (state.status === "unavailable" || state.status === "error") return NextResponse.json({ enabled: false, signedIn: false });
  return NextResponse.json({ enabled: true, signedIn: state.status === "signed-in" });
}
