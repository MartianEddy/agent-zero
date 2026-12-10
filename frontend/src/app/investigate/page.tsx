"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from "react";
import { ArrowRight, HeartHandshake, LoaderCircle, Paperclip, Plus, Trash2, UploadCloud, X } from "lucide-react";
import { inferInputType, uploadErrorMessage } from "./presentation.mjs";
import type { ClaimType, Investigation, TriageClaim, TriagePreview } from "./types";
import { IntakeGuidance } from "@/components/intake/IntakeGuidance";
import { KindPicker } from "@/components/intake/KindPicker";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Label, Textarea } from "@/components/ui/field";
import { CLAIM_TYPE_LABEL, formatBytes, readError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { classifyCreate, classifyTriage, counterState, createKeyStore, createSubmitLock } from "@/lib/intake.mjs";
import { acceptedMediaType } from "@/lib/media.mjs";
import { cn } from "@/lib/utils";

const MEDIA_TYPES = ["image/jpeg", "image/png", "image/webp", "video/mp4", "video/webm"];
const CLAIM_TYPES = Object.keys(CLAIM_TYPE_LABEL) as ClaimType[];
const MAX_CHARS = 20000;

type Notice = { type: "blocked" | "clarify"; message: string } | null;

function focusHeading() {
  window.setTimeout(() => {
    const heading = document.querySelector<HTMLElement>("main h1");
    if (heading) { heading.setAttribute("tabindex", "-1"); heading.focus(); }
  }, 30);
}

function StepBar({ step, label }: { step: 1 | 2; label: string }) {
  return (
    <div className="mb-6 max-w-3xl" role="group" aria-label={label}>
      <div className="flex gap-2" aria-hidden>
        {[1, 2].map((n) => <span key={n} className={cn("h-1.5 flex-1 rounded-full transition-colors duration-300", n <= step ? "bg-brand-ink" : "bg-line")} />)}
      </div>
      <p className="mt-2 text-xs font-medium text-muted">{label}</p>
    </div>
  );
}

export default function InvestigatePage() {
  const router = useRouter();
  const { t } = useI18n();
  const textId = useId();
  const fileRef = useRef<HTMLInputElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const previewRef = useRef<string | null>(null);
  const lock = useRef(createSubmitLock());
  const keys = useRef(createKeyStore());
  const [content, setContent] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState<Notice>(null);
  const [triage, setTriage] = useState<TriagePreview | null>(null);
  const [claims, setClaims] = useState<TriageClaim[]>([]);

  useEffect(() => {
    const prefill = new URLSearchParams(window.location.search).get("q");
    if (!prefill) return;
    const timer = window.setTimeout(() => setContent(prefill.slice(0, MAX_CHARS)), 0);
    return () => window.clearTimeout(timer);
  }, []);
  useEffect(() => () => { if (previewRef.current) URL.revokeObjectURL(previewRef.current); }, []);
  useEffect(() => { if (notice) noticeRef.current?.focus(); }, [notice]);

  function chooseFile(next: File | null) {
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    const inferred = next ? acceptedMediaType(next) : null;
    // Some browsers give an empty type. Name it from the extension so the upload carries a real media type.
    const safe = next && inferred ? (next.type ? next : new File([next], next.name, { type: inferred, lastModified: next.lastModified })) : null;
    previewRef.current = safe ? URL.createObjectURL(safe) : null;
    setPreviewUrl(previewRef.current ?? "");
    setFile(safe);
    setNotice(null);
    if (next && !safe) setError(t("intake.file.badtype"));
    else setError("");
    if (!safe && fileRef.current) fileRef.current.value = "";
  }

  function onDrop(event: DragEvent<HTMLFormElement>) {
    event.preventDefault(); setDragging(false);
    const dropped = event.dataTransfer.files?.[0];
    if (dropped) chooseFile(dropped);
  }

  const failureText = (reason: unknown, fallbackKey: string) =>
    reason instanceof TypeError ? t("error.network") : reason instanceof Error && reason.message ? reason.message : t(fallbackKey);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!lock.current.tryAcquire()) return; // a second tap or click while the first is running
    setBusy(true); setError(""); setNotice(null);
    try {
      if (file && !content.trim()) throw new Error(t("intake.file.needclaim"));
      const response = await fetch("/api/investigations/triage", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ input_type: file ? "TEXT" : inferInputType(content), content: content.trim() }),
      });
      const body = (await response.json().catch(() => null)) as (TriagePreview & { blocked?: { kind?: string } }) | null;
      const result = classifyTriage(response.status, body) as { type: "preview" | "blocked" | "clarify" | "error"; message?: string };
      if (result.type === "blocked") { setNotice({ type: "blocked", message: result.message || t("intake.blocked.title") }); return; }
      if (result.type === "clarify") { setNotice({ type: "clarify", message: result.message || t("intake.clarify.default") }); return; }
      if (result.type === "error" || !body) throw new Error(body && "detail" in body ? (uploadErrorMessage((body as { detail?: unknown }).detail) as string) : t("intake.error.start"));
      setTriage(body); setClaims(body.claims); keys.current.reset(); focusHeading();
    } catch (reason) {
      setError(failureText(reason, "intake.error.start"));
    } finally { lock.current.release(); setBusy(false); }
  }

  async function confirm() {
    if (!triage?.draft_id || claims.length === 0) return;
    if (!lock.current.tryAcquire()) return;
    setBusy(true); setError("");
    // One key per submit action. If this fails and the person presses the button again with the same
    // claims, the same key is sent, so the server returns the same case instead of making a second.
    const idempotencyKey = keys.current.keyFor({ draft: triage.draft_id, claims, content, file: file ? [file.name, file.size] : null }) as string;
    let navigating = false;
    try {
      let response: Response;
      if (file) {
        const form = new FormData();
        form.set("file", file); form.set("prompt", content.trim()); form.set("triage_id", triage.draft_id); form.set("claims_json", JSON.stringify(claims));
        response = await fetch("/api/investigations/media", { method: "POST", headers: { "idempotency-key": idempotencyKey }, body: form });
      } else {
        response = await fetch(`/api/investigations/${triage.draft_id}/continue`, { method: "POST", headers: { "content-type": "application/json", "idempotency-key": idempotencyKey }, body: JSON.stringify({ claims }) });
      }
      if (!response.ok) {
        const body = (await response.clone().json().catch(() => null)) as { detail?: unknown } | null;
        const verdict = classifyCreate(response.status, body) as { type: string; message?: string };
        if (verdict.type === "blocked") { setTriage(null); setNotice({ type: "blocked", message: verdict.message ?? "" }); keys.current.reset(); return; }
        throw new Error(await readError(response));
      }
      const created = (await response.json()) as Investigation;
      navigating = true;
      router.push(`/investigations/${encodeURIComponent(created.id)}`);
    } catch (reason) {
      setError(failureText(reason, "intake.error.continue"));
    } finally { if (!navigating) { lock.current.release(); setBusy(false); } }
  }

  const updateClaim = (index: number, patch: Partial<TriageClaim>) => setClaims((items) => items.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  const counter = counterState(content.length, MAX_CHARS) as { n: number; max: number; long: boolean; full: boolean };
  const numbered = (items: string[]) => items.map((text, index) => <li key={text} className="flex gap-3"><span className="font-mono text-xs leading-6 text-muted" aria-hidden>0{index + 1}</span>{text}</li>);

  return (
    <WorkspaceShell>
      <WorkspacePage>
        {!triage ? (
          <>
            <StepBar step={1} label={t("intake.step", { n: 1 })} />
            <PageHeader eyebrow={t("intake.eyebrow.1")} title={t("intake.title.1")} description={t("intake.desc.1")} />
            {notice && (
              <div ref={noticeRef} tabIndex={-1} role="status" className="mb-6 rounded-lg border border-info-fg/25 bg-info-bg p-5 text-info-fg outline-none focus-visible:ring-4 focus-visible:ring-brand/40" data-notice={notice.type}>
                <h2 className="flex items-center gap-2 text-base font-semibold"><HeartHandshake className="size-5 shrink-0" aria-hidden />{notice.type === "blocked" ? t("intake.blocked.title") : t("intake.clarify.title")}</h2>
                <p className="mt-2 max-w-2xl whitespace-pre-line leading-7 text-ink">{notice.message}</p>
                <Button type="button" variant="outline" className="mt-4" onClick={() => { setNotice(null); textRef.current?.focus(); }}>{t("intake.blocked.again")}</Button>
              </div>
            )}
            <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
              <form onSubmit={submit} onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop} aria-busy={busy}
                onPaste={(event) => { const pasted = Array.from(event.clipboardData.items).find((item) => item.kind === "file" && MEDIA_TYPES.includes(item.type))?.getAsFile(); if (pasted) { event.preventDefault(); chooseFile(pasted); } }}
                className={cn("rounded-xl border bg-surface p-5 shadow-card transition-colors sm:p-6 lg:order-first", dragging ? "border-brand-ink bg-brand-soft/40" : "border-line")}>
                <Label htmlFor={textId}>{t("intake.label")}</Label>
                <Textarea ref={textRef} id={textId} rows={6} maxLength={MAX_CHARS} value={content} onChange={(event) => { setContent(event.target.value); if (notice) setNotice(null); }} placeholder={t("intake.placeholder")} aria-describedby={`${textId}-help ${textId}-count`} />
                <div className="mt-2 flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                  <p id={`${textId}-help`} className="text-sm text-muted">{t("intake.inline")} {t("intake.help")}</p>
                  <p id={`${textId}-count`} className={cn("text-sm tabular-nums", counter.long ? "font-medium text-mixed-fg" : "text-muted")}>{t(counter.long ? "intake.counter.long" : "intake.counter", { n: counter.n.toLocaleString("en-KE"), max: counter.max.toLocaleString("en-KE") })}</p>
                </div>

                <input ref={fileRef} type="file" className="sr-only" tabIndex={-1} aria-label={t("intake.file.choose")} accept="image/jpeg,image/png,image/webp,video/mp4,video/webm,.jpg,.jpeg,.png,.webp,.mp4,.webm" onChange={(event) => chooseFile(event.target.files?.[0] ?? null)} />
                {file && (
                  <div className="mt-4 flex items-center gap-4 rounded-lg border border-line bg-bg p-3">
                    <div className="size-20 shrink-0 overflow-hidden rounded-md bg-subtle">
                      {previewUrl && ((acceptedMediaType(file) ?? "").startsWith("video/") ? <video src={previewUrl} preload="metadata" className="size-full object-cover" aria-label={t("intake.file.preview.video")} /> : <Image src={previewUrl} alt={t("intake.file.preview.image")} width={160} height={160} unoptimized loading="lazy" className="size-full object-cover" />)}
                    </div>
                    <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{file.name || "File"}</p><p className="text-xs text-muted">{acceptedMediaType(file) ?? file.type} · {formatBytes(file.size)}</p></div>
                    <Button type="button" variant="ghost" size="icon" aria-label={t("intake.file.remove")} onClick={() => chooseFile(null)}><X aria-hidden /></Button>
                  </div>
                )}

                <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <Button type="button" variant="outline" onClick={() => fileRef.current?.click()}><Paperclip aria-hidden /> {t("intake.attach")}</Button>
                    <span className="hidden items-center gap-1.5 text-xs text-muted sm:inline-flex"><UploadCloud className="size-3.5" aria-hidden /> {t("intake.drop")}</span>
                  </div>
                  <Button type="submit" size="lg" disabled={busy || (!file && !content.trim())} aria-disabled={busy}>{busy ? <LoaderCircle className="animate-spin" aria-hidden /> : null}{busy ? t("intake.submit.busy") : t("intake.submit")}{!busy && <ArrowRight aria-hidden />}</Button>
                </div>
                {error && <Alert tone="error" className="mt-4">{error}</Alert>}
                <p className="mt-4 text-sm text-muted">{t("intake.note.demo")}</p>
              </form>

              <aside aria-label={t("intake.guide.title")} className="grid content-start gap-4">
                <IntakeGuidance onExample={(text) => { setContent(text); chooseFile(null); setNotice(null); textRef.current?.focus(); }} />
                <Card><CardBody>
                  <h2 className="text-base font-semibold">{t("intake.next.title")}</h2>
                  <ol className="mt-3 grid gap-3 text-sm leading-6 text-muted">{numbered([t("intake.next.1"), t("intake.next.2"), t("intake.next.3"), t("intake.next.4")])}</ol>
                </CardBody></Card>
              </aside>
            </div>
          </>
        ) : (
          <>
            <StepBar step={2} label={t("intake.step", { n: 2 })} />
            <PageHeader eyebrow={t("intake.eyebrow.2")} title={t("intake.title.2")} description={t("intake.desc.2")} />
            <div className="grid max-w-3xl gap-4">
              {claims.map((claim, index) => (
                <Card key={index}><CardBody className="grid gap-4">
                  <div className="flex items-center justify-between"><p className="text-sm font-semibold">{t("intake.claim.n", { n: index + 1 })}</p>{claims.length > 1 && <Button type="button" variant="ghost" size="sm" onClick={() => setClaims((items) => items.filter((_, i) => i !== index))}><Trash2 aria-hidden /> {t("intake.claim.remove")}</Button>}</div>
                  <div><Label htmlFor={`claim-${index}`}>{t("intake.claim.what")}</Label><Textarea id={`claim-${index}`} rows={2} value={claim.text} onChange={(event) => updateClaim(index, { text: event.target.value })} className="min-h-20" aria-invalid={claim.text.trim().length < 5} />{claim.text.trim().length < 5 && <p className="mt-1.5 text-xs text-mixed-fg">{t("intake.claim.short")}</p>}</div>
                  <KindPicker value={claim.claim_type} options={CLAIM_TYPES} onChange={(claim_type) => updateClaim(index, { claim_type, needs_deep_investigation: claim_type !== "SETTLED_FACT" })} />
                </CardBody></Card>
              ))}
              <div><Button type="button" variant="outline" disabled={claims.length >= 3} onClick={() => setClaims((items) => [...items, { text: "", claim_type: "CHECKABLE_EVENT", needs_deep_investigation: true }])}><Plus aria-hidden /> {t("intake.claim.add")}</Button>{claims.length >= 3 && <span className="ml-3 text-sm text-muted">{t("intake.claim.max")}</span>}</div>
              {error && <Alert tone="error">{error}</Alert>}
              <Card className="bg-subtle/60"><CardBody>
                <h2 className="text-base font-semibold">{t("intake.after.title")}</h2>
                <ol className="mt-3 grid gap-2 text-sm leading-6 text-muted sm:grid-cols-2">{numbered([t("intake.after.1"), t("intake.after.2"), t("intake.after.3"), t("intake.after.4")])}</ol>
                <p className="mt-3 text-sm text-muted">{t("intake.after.note")}</p>
              </CardBody></Card>
              <div className="flex flex-wrap justify-between gap-3 border-t border-line pt-5">
                <Button type="button" variant="ghost" disabled={busy} onClick={() => { setTriage(null); setError(""); keys.current.reset(); }}>{t("intake.back")}</Button>
                <Button type="button" size="lg" disabled={busy || claims.some((claim) => claim.text.trim().length < 5)} aria-disabled={busy} onClick={() => void confirm()}>{busy ? <LoaderCircle className="animate-spin" aria-hidden /> : null}{busy ? t("intake.confirm.busy") : t("intake.confirm")}{!busy && <ArrowRight aria-hidden />}</Button>
              </div>
            </div>
          </>
        )}
      </WorkspacePage>
    </WorkspaceShell>
  );
}
