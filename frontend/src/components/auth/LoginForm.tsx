"use client";

import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import { AsYouType, parsePhoneNumberFromString, type CountryCode } from "libphonenumber-js";
import { ArrowRight, MessageCircle } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input, Label, Select } from "@/components/ui/field";
import { Turnstile, turnstileEnabled } from "@/components/auth/Turnstile";
import { WHATSAPP_CONTACT_URL } from "@/lib/contact";
import { useI18n } from "@/lib/i18n";

const COUNTRIES: { code: CountryCode; label: string; dial: string }[] = [
  { code: "KE", label: "Kenya", dial: "+254" },
  { code: "UG", label: "Uganda", dial: "+256" },
  { code: "TZ", label: "Tanzania", dial: "+255" },
  { code: "RW", label: "Rwanda", dial: "+250" },
  { code: "ET", label: "Ethiopia", dial: "+251" },
  { code: "NG", label: "Nigeria", dial: "+234" },
  { code: "GH", label: "Ghana", dial: "+233" },
  { code: "ZA", label: "South Africa", dial: "+27" },
  { code: "GB", label: "United Kingdom", dial: "+44" },
  { code: "US", label: "United States", dial: "+1" },
];

type Step = "phone" | "code" | "chat";

async function post(path: string, body: unknown): Promise<{ ok: boolean; status: number; detail?: string }> {
  try {
    const response = await fetch(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    if (response.ok) return { ok: true, status: response.status };
    const data = (await response.json().catch(() => null)) as { detail?: string } | null;
    return { ok: false, status: response.status, detail: data?.detail };
  } catch {
    return { ok: false, status: 0 };
  }
}

export function LoginForm({ next }: { next: string }) {
  const { t } = useI18n();
  const id = useId();
  const [step, setStep] = useState<Step>("phone");
  const [country, setCountry] = useState<CountryCode>("KE");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [resetSignal, setResetSignal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wait, setWait] = useState(0);

  const parsed = useMemo(() => parsePhoneNumberFromString(phone, country), [phone, country]);
  const phoneValid = Boolean(parsed?.isValid());
  const dial = COUNTRIES.find((c) => c.code === country)?.dial ?? "";

  useEffect(() => {
    if (wait <= 0) return;
    const timer = setTimeout(() => setWait((value) => value - 1), 1000);
    return () => clearTimeout(timer);
  }, [wait]);

  function onPhoneChange(value: string) {
    setPhone(value.startsWith("+") ? new AsYouType().input(value) : new AsYouType(country).input(value));
  }

  async function sendCode(event?: FormEvent) {
    event?.preventDefault();
    if (!phoneValid || busy || (turnstileEnabled && !token)) return;
    setBusy(true);
    setError(null);
    const result = await post("/api/auth/otp/request", { phone: parsed?.number, turnstile_token: token });
    setBusy(false);
    setResetSignal((value) => value + 1);
    if (result.ok) {
      setStep("code");
      setCode("");
      setWait(60);
    } else {
      setError(result.status === 0 ? t("login.err.network") : result.detail ?? t("login.err.send"));
    }
  }

  async function finish(body: { phone?: string; code: string }) {
    setBusy(true);
    setError(null);
    const result = await post("/api/auth/otp/verify", body);
    if (result.ok) {
      window.location.assign(next);
      return;
    }
    setBusy(false);
    setError(result.status === 0 ? t("login.err.network") : result.detail ?? t("login.err.verify"));
  }

  function onCodeChange(value: string) {
    const cleaned = step === "code" ? value.replace(/\D/g, "").slice(0, 6) : value.toUpperCase().replace(/[^A-Z2-9-]/g, "").slice(0, 9);
    setCode(cleaned);
    if (step === "code" && cleaned.length === 6 && !busy) void finish({ phone: parsed?.number, code: cleaned });
  }

  function verify(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    void finish(step === "chat" ? { code } : { phone: parsed?.number, code });
  }

  const errorId = `${id}-error`;
  const errorBox = error ? <Alert tone="error" className="mt-4"><span id={errorId}>{error}</span></Alert> : null;

  if (step === "phone") {
    return (
      <form onSubmit={sendCode} className="mt-8 rounded-xl border border-line bg-surface p-5 shadow-card" noValidate>
        <Label htmlFor={`${id}-phone`}>{t("login.phone")}</Label>
        <div className="flex gap-2">
          <Select aria-label={t("login.country")} value={country} onChange={(e) => { setCountry(e.target.value as CountryCode); setPhone(""); }} className="w-32 shrink-0">
            {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.code} {c.dial}</option>)}
          </Select>
          <Input id={`${id}-phone`} type="tel" inputMode="tel" autoComplete="tel-national" autoFocus value={phone} onChange={(e) => onPhoneChange(e.target.value)} placeholder={country === "KE" ? "0712 345 678" : `${dial} …`} aria-invalid={phone.length > 0 && !phoneValid} aria-describedby={error ? errorId : undefined} />
        </div>
        <p className="mt-2 text-xs text-faint">
          {phone && !phoneValid ? t("login.phone.invalid") : t("login.phone.help")}
        </p>
        <div className="mt-4"><Turnstile onToken={setToken} resetSignal={resetSignal} /></div>
        {errorBox}
        <Button type="submit" className="mt-5 w-full" disabled={!phoneValid || busy || (turnstileEnabled && !token)}>
          {busy ? t("login.sending") : t("login.send")} <ArrowRight aria-hidden />
        </Button>
        <button type="button" onClick={() => { setStep("chat"); setError(null); setCode(""); }} className="mt-4 block min-h-11 w-full text-center text-sm text-muted underline-offset-4 hover:text-ink hover:underline">
          {t("login.chat.link")}
        </button>
      </form>
    );
  }

  if (step === "code") {
    return (
      <form onSubmit={verify} className="mt-8 rounded-xl border border-line bg-surface p-5 shadow-card" noValidate>
        <p className="text-sm leading-6 text-muted">{t("login.code.sent", { phone: parsed?.formatInternational() ?? "" })}</p>
        <Label htmlFor={`${id}-code`} className="mt-5">{t("login.code.label")}</Label>
        <Input id={`${id}-code`} value={code} onChange={(e) => onCodeChange(e.target.value)} autoComplete="one-time-code" inputMode="numeric" autoFocus spellCheck={false} maxLength={6} placeholder="123456" className="font-mono text-lg tracking-[0.4em]" aria-describedby={error ? errorId : undefined} />
        {errorBox}
        <Button type="submit" className="mt-5 w-full" disabled={busy || code.length !== 6}>{busy ? t("login.checking") : t("login.signin")} <ArrowRight aria-hidden /></Button>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm">
          <button type="button" onClick={() => void sendCode()} disabled={wait > 0 || busy || (turnstileEnabled && !token)} className="min-h-11 text-brand-ink underline-offset-4 hover:underline disabled:text-faint disabled:no-underline">
            {wait > 0 ? t("login.resend.in", { s: wait }) : t("login.resend")}
          </button>
          <button type="button" onClick={() => { setStep("phone"); setError(null); }} className="min-h-11 text-muted underline-offset-4 hover:text-ink hover:underline">{t("login.wrong")}</button>
        </div>
        {turnstileEnabled && <div className="mt-3"><Turnstile onToken={setToken} resetSignal={resetSignal} /></div>}
        <p className="mt-4 text-sm leading-6 text-muted">{t("login.nothing")} <button type="button" onClick={() => { setStep("chat"); setError(null); setCode(""); }} className="text-brand-ink underline underline-offset-4">{t("login.nothing.link")}</button>.</p>
        <p className="mt-3 text-xs text-faint">{t("login.never")}</p>
      </form>
    );
  }

  return (
    <form onSubmit={verify} className="mt-8 rounded-xl border border-line bg-surface p-5 shadow-card" noValidate>
      <h2 className="text-base font-semibold">{t("login.chat.title")}</h2>
      <ol className="mt-3 space-y-3 text-sm leading-6 text-muted">
        <li><span className="font-semibold text-ink">1.</span> {t("login.chat.1.pre")} <code className="rounded bg-brand-soft px-1.5 py-0.5 font-mono text-xs font-semibold text-brand-ink">LOGIN</code> {t("login.chat.1.post")}</li>
        <li><span className="font-semibold text-ink">2.</span> {t("login.chat.2")}</li>
      </ol>
      <Button asChild variant="outline" className="mt-4 w-full"><a href={`${WHATSAPP_CONTACT_URL}?text=LOGIN`} target="_blank" rel="noopener noreferrer"><MessageCircle aria-hidden /> {t("login.chat.open")}</a></Button>
      <Label htmlFor={`${id}-chat`} className="mt-5">{t("login.chat.code")}</Label>
      <Input id={`${id}-chat`} value={code} onChange={(e) => onCodeChange(e.target.value)} autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false} maxLength={9} placeholder="ABCD-EFGH" className="font-mono tracking-widest" aria-describedby={error ? errorId : undefined} />
      {errorBox}
      <Button type="submit" className="mt-5 w-full" disabled={busy || code.replace("-", "").length !== 8}>{busy ? t("login.checking") : t("login.signin")} <ArrowRight aria-hidden /></Button>
      <button type="button" onClick={() => { setStep("phone"); setError(null); setCode(""); }} className="mt-4 block min-h-11 w-full text-center text-sm text-muted underline-offset-4 hover:text-ink hover:underline">{t("login.back")}</button>
    </form>
  );
}
