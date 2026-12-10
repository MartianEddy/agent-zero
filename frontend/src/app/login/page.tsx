import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { CircleCheck } from "lucide-react";
import { LoginForm } from "@/components/auth/LoginForm";
import { Logo } from "@/components/brand/Logo";
import { LanguageToggle } from "@/components/site/LanguageToggle";
import { Alert } from "@/components/ui/alert";
import { getAuthState, safeNext } from "@/lib/auth";
import { T } from "@/lib/i18n";

export const metadata: Metadata = {
  title: "Sign in",
  description: "Sign in to Agent Zero with a 6-digit code sent to your WhatsApp number.",
  robots: { index: false },
};
export const dynamic = "force-dynamic";

const POINTS = ["login.panel.1", "login.panel.2", "login.panel.3"];

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const next = safeNext((await searchParams).next);
  const state = await getAuthState();
  if (state.status === "signed-in") redirect(next);

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[5fr_6fr]">
      <aside data-night className="night-wash relative hidden flex-col justify-between overflow-hidden border-r border-night-line p-12 text-white lg:flex">
        <div className="bg-grid-dark pointer-events-none absolute inset-0" aria-hidden />
        <Link href="/" className="relative inline-flex w-fit" aria-label="Agent Zero"><Logo /></Link>
        <div className="relative max-w-md">
          <h2 className="headline text-h1"><T k="login.panel.title" /></h2>
          <ul className="mt-8 grid gap-4">
            {POINTS.map((key) => <li key={key} className="flex gap-3 text-body text-white/75"><CircleCheck className="mt-1 size-5 shrink-0 text-brand" aria-hidden /><span><T k={key} /></span></li>)}
          </ul>
        </div>
        <p className="relative text-caption text-white/55"><T k="foot.company" /></p>
      </aside>

      <main id="content" className="flex min-h-screen flex-col">
        <div className="flex items-center justify-between px-5 py-4 sm:px-8">
          <Link href="/" className="lg:invisible" aria-label="Agent Zero"><Logo /></Link>
          <LanguageToggle />
        </div>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center px-5 pb-16 pt-6 sm:px-0">
          <h1 className="headline text-h2"><T k="login.title" /></h1>
          <p className="mt-3 text-body text-muted"><T k="login.intro" /></p>
          {state.status === "unavailable" || state.status === "error" ? (
            <Alert tone={state.status === "error" ? "warn" : "info"} className="mt-8">
              <strong className="block font-semibold"><T k={state.status === "error" ? "login.error.title" : "login.off.title"} /></strong>
              <T k={state.status === "error" ? "login.error.text" : "login.off.text"} />
            </Alert>
          ) : (
            <LoginForm next={next} />
          )}
          <p className="mt-10 text-caption text-faint"><Link href="/privacy" className="underline underline-offset-4 hover:text-ink"><T k="nav.privacy" /></Link></p>
        </div>
      </main>
    </div>
  );
}
