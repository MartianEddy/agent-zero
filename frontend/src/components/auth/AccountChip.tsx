"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LogIn, LogOut, UserRound } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { forgetAuth, useAuthStatus } from "@/lib/use-auth";
import { cn } from "@/lib/utils";

async function signOut(router: ReturnType<typeof useRouter>) {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => null);
  forgetAuth();
  router.push("/");
  router.refresh();
}

/**
 * Account block at the bottom of the workspace sidebar (night surface). Signed in: who you are, a link to
 * the account page and a sign-out button. Signed out: one sentence about what signing in keeps, and a button.
 */
export function AccountCard({ next }: { next: string }) {
  const { t } = useI18n();
  const status = useAuthStatus();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  if (status === "loading") return <div className="h-14 animate-pulse rounded-lg bg-white/5 motion-reduce:animate-none" aria-hidden />;
  if (status === "off") return <p className="rounded-lg border border-white/10 px-3 py-2.5 text-caption text-white/60">{t("auth.card.off")}</p>;
  if (status === "in") {
    return (
      <div className="flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.04] p-1.5">
        <Link href="/account" className="flex min-h-11 min-w-0 flex-1 items-center gap-2.5 rounded-md px-2 text-white/85 transition-colors hover:bg-white/10 hover:text-white">
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-brand/15 text-brand"><UserRound className="size-4" aria-hidden /></span>
          <span className="min-w-0"><span className="block truncate text-small font-medium leading-5">{t("auth.account")}</span><span className="block truncate text-caption leading-4 text-white/60">{t("auth.card.in.short")}</span></span>
        </Link>
        <button type="button" disabled={busy} aria-label={t("auth.signout")} title={t("auth.signout")} onClick={() => { setBusy(true); void signOut(router); }}
          className="grid size-11 shrink-0 place-items-center rounded-md text-white/65 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-50"><LogOut className="size-4" aria-hidden /></button>
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.04] p-3.5">
      <p className="text-small font-medium text-white">{t("auth.card.out.title")}</p>
      <p className="mt-1 text-caption text-white/60">{t("auth.card.out.text")}</p>
      <Link href={`/login?next=${encodeURIComponent(next)}`} className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-md bg-brand text-small font-semibold text-ink transition-[background-color,transform] duration-150 hover:bg-brand-strong active:scale-[.97]"><LogIn className="size-4" aria-hidden />{t("auth.signin")}</Link>
    </div>
  );
}

/** Sign-in or account link for headers. Renders nothing while sign-in is off. */
export function AccountLink({ tone = "light", className, plain = false }: { tone?: "light" | "dark"; className?: string; plain?: boolean }) {
  const { t } = useI18n();
  const status = useAuthStatus();
  if (status === "loading" || status === "off") return null;
  const signedIn = status === "in";
  return (
    <Link
      href={signedIn ? "/account" : "/login"}
      className={cn(
        "inline-flex min-h-11 items-center gap-1.5 rounded-md px-3 text-small font-medium transition-colors",
        tone === "dark" ? (plain ? "text-white/60 hover:bg-white/10 hover:text-white" : "text-white/80 hover:bg-white/10 hover:text-white") : "text-ink-soft hover:bg-subtle",
        className,
      )}
    >
      {!plain && (signedIn ? <UserRound className="size-4" aria-hidden /> : <LogIn className="size-4" aria-hidden />)}
      {signedIn ? t("auth.account") : t("auth.signin")}
    </Link>
  );
}
