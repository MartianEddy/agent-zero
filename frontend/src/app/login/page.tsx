import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/auth/LoginForm";
import { Container } from "@/components/site/Section";
import { SitePage } from "@/components/site/SitePage";
import { Alert } from "@/components/ui/alert";
import { getAuthState, safeNext } from "@/lib/auth";
import { T } from "@/lib/i18n";

export const metadata: Metadata = {
  title: "Sign in",
  description: "Sign in to Agent 0 with a 6-digit code sent to your WhatsApp number.",
  robots: { index: false },
};
export const dynamic = "force-dynamic";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const next = safeNext((await searchParams).next);
  const state = await getAuthState();
  if (state.status === "signed-in") redirect(next);

  return (
    <SitePage>
      <Container className="max-w-md py-14 sm:py-20">
        <h1 className="text-3xl font-semibold"><T k="login.title" /></h1>
        <p className="mt-3 leading-7 text-muted"><T k="login.intro" /></p>
        {state.status === "unavailable" || state.status === "error" ? (
          <Alert tone={state.status === "error" ? "warn" : "info"} className="mt-8">
            <strong className="block font-semibold"><T k={state.status === "error" ? "login.error.title" : "login.off.title"} /></strong>
            <T k={state.status === "error" ? "login.error.text" : "login.off.text"} />
          </Alert>
        ) : (
          <LoginForm next={next} />
        )}
      </Container>
    </SitePage>
  );
}
