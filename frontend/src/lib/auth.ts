import { redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend-fetch";
export { safeNext } from "@/lib/safe-next";

export type AccountInfo = { account_id: string; phone_hint: string | null; created_at: string };

export type AuthState =
  | { status: "signed-in"; account: AccountInfo }
  | { status: "signed-out" }
  | { status: "unavailable" };

/** Where the API stands for this browser. "unavailable" means sign-in is switched off. */
export async function getAuthState(): Promise<AuthState> {
  try {
    const response = await backendFetch(`/api/v1/auth/me`, { cache: "no-store" });
    if (response.ok) return { status: "signed-in", account: (await response.json()) as AccountInfo };
    if (response.status === 401) return { status: "signed-out" };
    return { status: "unavailable" };
  } catch {
    return { status: "unavailable" };
  }
}

export async function requireAccount(returnTo: string): Promise<AccountInfo> {
  const state = await getAuthState();
  if (state.status === "signed-in") return state.account;
  redirect(state.status === "signed-out" ? `/login?next=${encodeURIComponent(returnTo)}` : "/");
}
