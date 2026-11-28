"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Laptop, LogOut, ShieldAlert, Smartphone } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/field";
import { describeDevice } from "@/lib/device";

export type SessionRow = { id: string; created_at: string; last_used_at: string | null; user_agent: string | null; current: boolean };

const when = (value: string | null) => (value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "Never");

export function AccountPanel({ initialSessions }: { initialSessions: SessionRow[] }) {
  const router = useRouter();
  const [sessions, setSessions] = useState(initialSessions);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");

  async function reload() {
    const response = await fetch("/api/auth/sessions", { cache: "no-store" });
    if (response.ok) setSessions((await response.json()) as SessionRow[]);
  }

  async function run(key: string, action: () => Promise<Response>, success: string, after?: () => void) {
    setBusy(key);
    setMessage(null);
    try {
      const response = await action();
      if (!response.ok) throw new Error();
      setMessage({ tone: "info", text: success });
      if (after) after();
      else await reload();
    } catch {
      setMessage({ tone: "error", text: "That did not work. Try again." });
    } finally {
      setBusy(null);
    }
  }

  const goHome = () => {
    router.push("/");
    router.refresh();
  };
  const others = sessions.filter((s) => !s.current).length;

  return (
    <div className="space-y-8">
      {message && <Alert tone={message.tone}>{message.text}</Alert>}

      <section aria-labelledby="devices" className="rounded-xl border border-line bg-surface p-5">
        <h2 id="devices" className="text-lg font-semibold">Where you are signed in</h2>
        <ul className="mt-4 divide-y divide-line">
          {sessions.map((s) => {
            const Icon = /Android|iOS/.test(describeDevice(s.user_agent)) ? Smartphone : Laptop;
            return (
              <li key={s.id} className="flex items-center gap-3 py-3">
                <Icon className="size-5 shrink-0 text-muted" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">{describeDevice(s.user_agent)}{s.current && <span className="ml-2 rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand-ink">This device</span>}</p>
                  <p className="text-xs text-faint">Signed in {when(s.created_at)} · Last active {when(s.last_used_at)}</p>
                </div>
                {!s.current && <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => run(s.id, () => fetch(`/api/auth/sessions/${s.id}`, { method: "DELETE" }), "That device was signed out.")}>Sign out</Button>}
              </li>
            );
          })}
        </ul>
        <div className="mt-4 flex flex-wrap gap-3">
          <Button variant="outline" disabled={busy !== null} onClick={() => run("out", () => fetch("/api/auth/logout", { method: "POST" }), "You are signed out.", goHome)}><LogOut /> Sign out</Button>
          {others > 0 && <Button variant="ghost" disabled={busy !== null} onClick={() => run("others", () => fetch("/api/auth/logout-others", { method: "POST" }), "Other devices were signed out.")}>Sign out all other devices</Button>}
        </div>
      </section>

      <section aria-labelledby="danger" className="rounded-xl border border-bad-fg/25 bg-surface p-5">
        <h2 id="danger" className="flex items-center gap-2 text-lg font-semibold"><ShieldAlert className="size-5 text-bad-fg" aria-hidden /> Delete account</h2>
        <p className="mt-2 text-sm leading-6 text-muted">This signs you out everywhere and removes the link between this account and your number. Checks you have already run are not deleted yet. Contact us if you need those removed.</p>
        {!confirming ? (
          <Button variant="outline" className="mt-4 border-bad-fg/40 text-bad-fg" onClick={() => setConfirming(true)}>Delete my account</Button>
        ) : (
          <div className="mt-4 max-w-sm">
            <Label htmlFor="confirm-delete">Type DELETE to confirm</Label>
            <Input id="confirm-delete" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
            <div className="mt-3 flex gap-3">
              <Button variant="outline" className="border-bad-fg/40 text-bad-fg" disabled={typed !== "DELETE" || busy !== null} onClick={() => run("delete", () => fetch("/api/auth/account", { method: "DELETE" }), "Your account was deleted.", goHome)}>Delete account</Button>
              <Button variant="ghost" onClick={() => { setConfirming(false); setTyped(""); }}>Cancel</Button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
