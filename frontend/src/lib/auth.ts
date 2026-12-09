import { redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend-fetch";
export { safeNext } from "@/lib/safe-next";

export type AccountInfo = { account_id: string; phone_hint: string | null; created_at: string };

export type AuthState =
  | { status: "signed-in"; account: AccountInfo }
  | { status: "signed-out" }
  | { status: "unavailable" }
  | { status: "error" };

/** Where the API stands for this browser. "unavailable" means sign-in is switched off; "error" means the API did not answer properly. */
export async function getAuthState(): Promise<AuthState> {
  try {
    const response = await backendFetch(`/api/v1/auth/me`, { cache: "no-store" });
    if (response.ok) return { status: "signed-in", account: (await response.json()) as AccountInfo };
    if (response.status === 401) return { status: "signed-out" };
    // The API answers 404 when accounts are switched off. Anything else is a fault, not a setting.
    if (response.status === 404) return { status: "unavailable" };
    return { status: "error" };
  } catch {
    return { status: "error" };
  }
}

export async function requireAccount(returnTo: string): Promise<AccountInfo> {
  const state = await getAuthState();
  if (state.status === "signed-in") return state.account;
  redirect(state.status === "signed-out" ? `/login?next=${encodeURIComponent(returnTo)}` : "/");
}
