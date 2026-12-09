"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LogIn, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";
import { forgetAuth, useAuthStatus } from "@/lib/use-auth";
import { cn } from "@/lib/utils";

async function signOut(router: ReturnType<typeof useRouter>) {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => null);
  forgetAuth();
  router.push("/");
  router.refresh();
}

/** Sign-in state in the workspace sidebar. Shows what signing in gets you, or that you are in. */
export function AccountCard({ next }: { next: string }) {
  const { t } = useI18n();
  const status = useAuthStatus();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  if (status === "loading") return <div className="h-[132px] animate-pulse rounded-lg bg-subtle" aria-hidden />;
  if (status === "off") {
    return (
      <div className="rounded-lg border border-line bg-subtle/60 p-3.5">
        <p className="text-xs leading-5 text-muted">{t("auth.card.off")}</p>
      </div>
    );
  }
  if (status === "in") {
    return (
      <div className="rounded-lg border border-brand-ink/20 bg-brand-soft/60 p-3.5">
        <p className="flex items-center gap-1.5 text-xs font-semibold text-brand-ink"><ShieldCheck className="size-4" aria-hidden />{t("auth.card.in.title")}</p>
        <p className="mt-1 text-xs leading-5 text-ink-soft">{t("auth.card.in.text")}</p>
        <div className="mt-3 flex gap-2">
          <Button asChild size="sm" variant="outline" className="flex-1"><Link href="/account"><UserRound aria-hidden />{t("auth.account")}</Link></Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => { setBusy(true); void signOut(router); }}><LogOut aria-hidden />{t("auth.signout")}</Button>
        </div>
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-line bg-surface p-3.5 shadow-card">
      <p className="text-sm font-semibold">{t("auth.card.out.title")}</p>
      <p className="mt-1 text-xs leading-5 text-muted">{t("auth.card.out.text")}</p>
      <Button asChild size="sm" className="mt-3 w-full"><Link href={`/login?next=${encodeURIComponent(next)}`}><LogIn aria-hidden />{t("auth.signin")}</Link></Button>
    </div>
  );
}

/** A small sign-in or account link for headers. Renders nothing while sign-in is off. */
export function AccountLink({ tone = "light", className }: { tone?: "light" | "dark"; className?: string }) {
  const { t } = useI18n();
  const status = useAuthStatus();
  if (status === "loading" || status === "off") return null;
  const signedIn = status === "in";
  return (
    <Link
      href={signedIn ? "/account" : "/login"}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 rounded-md px-3 text-sm font-semibold transition-colors",
        tone === "dark" ? "text-white/85 hover:bg-white/10 hover:text-white" : "text-ink-soft hover:bg-subtle",
        !signedIn && (tone === "dark" ? "border border-white/25" : "border border-line-strong bg-surface"),
        className,
      )}
    >
      {signedIn ? <UserRound className="size-4" aria-hidden /> : <LogIn className="size-4" aria-hidden />}
      {signedIn ? t("auth.account") : t("auth.signin")}
    </Link>
  );
}
