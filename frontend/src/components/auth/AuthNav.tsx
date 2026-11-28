"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { UserRound } from "lucide-react";
import { cn } from "@/lib/utils";

type State = "loading" | "hidden" | "signed-in" | "signed-out";

/** "Sign in" or "Account" in the header. Hidden entirely while sign-in is switched off. */
export function AuthNav({ className, onNavigate }: { className?: string; onNavigate?: () => void }) {
  const [state, setState] = useState<State>("loading");

  useEffect(() => {
    let live = true;
    fetch("/api/auth/me", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : { enabled: false }))
      .then((d: { enabled?: boolean; signedIn?: boolean }) => live && setState(!d.enabled ? "hidden" : d.signedIn ? "signed-in" : "signed-out"))
      .catch(() => live && setState("hidden"));
    return () => { live = false; };
  }, []);

  if (state === "loading" || state === "hidden") return null;
  const signedIn = state === "signed-in";
  return (
    <Link href={signedIn ? "/account" : "/login"} onClick={onNavigate} className={cn("inline-flex items-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium text-white/80 transition-colors hover:bg-white/10 hover:text-white", className)}>
      <UserRound className="size-4" aria-hidden /> {signedIn ? "Account" : "Sign in"}
    </Link>
  );
}
