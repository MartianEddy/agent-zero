import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { AccountPanel, type SessionRow } from "@/components/auth/AccountPanel";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { getAuthState } from "@/lib/auth";
import { backendFetch } from "@/lib/backend-fetch";
import { T } from "@/lib/i18n";

export const metadata: Metadata = { title: "Your account", robots: { index: false } };
export const dynamic = "force-dynamic";

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <WorkspaceShell>
      <WorkspacePage className="max-w-3xl">
        <PageHeader eyebrow={<T k="nav.account" />} title={<T k="account.title" />} description={<T k="account.desc" />} />
        {children}
      </WorkspacePage>
    </WorkspaceShell>
  );
}

export default async function AccountPage() {
  const state = await getAuthState();
  if (state.status === "signed-out") redirect("/login?next=%2Faccount");
  if (state.status === "unavailable" || state.status === "error") {
    const off = state.status === "unavailable";
    return (
      <Shell>
        <Alert tone={off ? "info" : "warn"}>
          <strong className="block font-semibold"><T k={off ? "account.off.title" : "account.error.title"} /></strong>
          <T k={off ? "account.off.text" : "account.error.text"} />
        </Alert>
        <div className="mt-6 flex flex-wrap gap-3">
          <Button asChild><Link href="/investigate"><T k="nav.check" /></Link></Button>
          <Button asChild variant="outline"><Link href="/investigations"><T k="nav.cases" /></Link></Button>
        </div>
      </Shell>
    );
  }
  const account = state.account;
  const response = await backendFetch(`/api/v1/auth/sessions`, { cache: "no-store" }).catch(() => null);
  const sessions = response?.ok ? ((await response.json()) as SessionRow[]) : [];
  const since = new Date(account.created_at).toLocaleDateString(undefined, { dateStyle: "long" });

  return (
    <Shell>
      <dl className="mb-8 grid gap-4 rounded-xl border border-line bg-surface p-5 shadow-card sm:grid-cols-2">
        <div><dt className="text-xs font-medium uppercase tracking-wide text-faint"><T k="account.phone" /></dt><dd className="mt-1 font-mono">{account.phone_hint ? `••••••${account.phone_hint.replace(/•/g, "")}` : <T k="account.phone.linked" />}</dd></div>
        <div><dt className="text-xs font-medium uppercase tracking-wide text-faint"><T k="account.since" /></dt><dd className="mt-1">{since}</dd></div>
      </dl>
      <AccountPanel initialSessions={sessions} />
    </Shell>
  );
}
