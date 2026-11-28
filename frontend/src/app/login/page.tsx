import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/auth/LoginForm";
import { Container } from "@/components/site/Section";
import { SitePage } from "@/components/site/SitePage";
import { Alert } from "@/components/ui/alert";
import { getAuthState, safeNext } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Sign in",
  description: "Sign in to Agent 0 with a 6-digit code sent to your WhatsApp number.",
  robots: { index: false },
};

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const next = safeNext((await searchParams).next);
  const state = await getAuthState();
  if (state.status === "signed-in") redirect(next);

  return (
    <SitePage>
      <Container className="max-w-md py-14 sm:py-20">
        <h1 className="text-3xl font-semibold">Sign in to Agent 0</h1>
        <p className="mt-3 leading-7 text-muted">Enter your WhatsApp number and we’ll message you a 6-digit code to confirm it’s you. New here? Your account is created the first time you sign in.</p>
        {state.status === "unavailable" ? (
          <Alert tone="info" title="Sign-in isn’t available yet" className="mt-8">You can still check claims without an account.</Alert>
        ) : (
          <LoginForm next={next} />
        )}
      </Container>
    </SitePage>
  );
}
