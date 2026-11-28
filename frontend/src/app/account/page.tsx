import type { Metadata } from "next";
import { AccountPanel, type SessionRow } from "@/components/auth/AccountPanel";
import { Container } from "@/components/site/Section";
import { SitePage } from "@/components/site/SitePage";
import { backendFetch } from "@/lib/backend-fetch";
import { requireAccount } from "@/lib/auth";

export const metadata: Metadata = { title: "Your account", robots: { index: false } };
export const dynamic = "force-dynamic";

export default async function AccountPage() {
  const account = await requireAccount("/account");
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
