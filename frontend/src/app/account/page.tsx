import type { Metadata } from "next";
import { AccountPanel, type SessionRow } from "@/components/auth/AccountPanel";
import { Container } from "@/components/site/Section";
import { SitePage } from "@/components/site/SitePage";
import { backendFetch } from "@/lib/backend-fetch";
import { getAuthState } from "@/lib/auth";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

export const metadata: Metadata = { title: "Your account", robots: { index: false } };
export const dynamic = "force-dynamic";

export default async function AccountPage() {
  const state = await getAuthState();
  if (state.status === "signed-out") redirect("/login?next=%2Faccount");
  if (state.status === "unavailable") {
    return (
      <SitePage>
        <Container className="max-w-2xl py-12 sm:py-16">
          <h1 className="text-3xl font-semibold">Your account</h1>
          <Alert tone="info" title="Accounts are not switched on yet" className="mt-6">You can check claims and open your cases without signing in. Cases made in this browser stay in My cases.</Alert>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button asChild><Link href="/investigate">Check a claim</Link></Button>
            <Button asChild variant="outline"><Link href="/investigations">My cases</Link></Button>
          </div>
        </Container>
      </SitePage>
    );
  }
  const account = state.account;
  const response = await backendFetch(`/api/v1/auth/sessions`, { cache: "no-store" }).catch(() => null);
  const sessions = response?.ok ? ((await response.json()) as SessionRow[]) : [];
  const since = new Date(account.created_at).toLocaleDateString(undefined, { dateStyle: "long" });

  return (
    <SitePage>
      <Container className="max-w-2xl py-12 sm:py-16">
        <h1 className="text-3xl font-semibold">Your account</h1>
        <dl className="mt-6 grid gap-4 rounded-xl border border-line bg-surface p-5 sm:grid-cols-2">
          <div><dt className="text-xs font-medium uppercase tracking-wide text-faint">WhatsApp number</dt><dd className="mt-1 font-mono">{account.phone_hint ? `••••••${account.phone_hint.replace(/•/g, "")}` : "Linked through WhatsApp"}</dd></div>
          <div><dt className="text-xs font-medium uppercase tracking-wide text-faint">Member since</dt><dd className="mt-1">{since}</dd></div>
        </dl>
        <div className="mt-8"><AccountPanel initialSessions={sessions} /></div>
      </Container>
    </SitePage>
  );
}
