"use client";

import { useEffect, useState } from "react";

/** "off" means sign-in is switched off on the server; the interface then says nothing about it. */
export type AuthStatus = "loading" | "off" | "out" | "in";

let known: AuthStatus | null = null;
let pending: Promise<AuthStatus> | null = null;

function ask(): Promise<AuthStatus> {
  pending ??= fetch("/api/auth/me", { cache: "no-store" })
    .then((response) => (response.ok ? (response.json() as Promise<{ enabled: boolean; signedIn: boolean }>) : { enabled: false, signedIn: false }))
    .then((data): AuthStatus => (!data.enabled ? "off" : data.signedIn ? "in" : "out"))
    .catch((): AuthStatus => "off")
    .finally(() => { pending = null; });
  return pending;
}

export function forgetAuth() { known = null; }

export function useAuthStatus(): AuthStatus {
  const [status, setStatus] = useState<AuthStatus>(known ?? "loading");
  useEffect(() => {
    let live = true;
    void ask().then((value) => { known = value; if (live) setStatus(value); });
    return () => { live = false; };
  }, []);
  return status;
}
