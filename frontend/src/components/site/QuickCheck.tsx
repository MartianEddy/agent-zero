"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { useI18n } from "@/lib/i18n";
import { EXAMPLES } from "@/lib/i18n.mjs";
import { cn } from "@/lib/utils";

/** The one input on the home page. It hands the text to /investigate, where the claim is reviewed before anything runs. */
export function QuickCheck({ className, autoFocus = false }: { className?: string; autoFocus?: boolean }) {
  const router = useRouter();
  const id = useId();
  const { t, lang } = useI18n();
  const [text, setText] = useState("");
  const examples: string[] = EXAMPLES[lang] ?? EXAMPLES.en;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = text.trim();
    router.push(value ? `/investigate?q=${encodeURIComponent(value)}` : "/investigate");
  }
  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); }
  }

  return (
    <div className={className}>
      <form onSubmit={submit} className="rounded-2xl border border-line bg-surface p-3 text-ink shadow-pop transition-shadow focus-within:ring-4 focus-within:ring-brand/40">
        <label htmlFor={id} className="sr-only">{t("qc.label")}</label>
        <Textarea id={id} rows={3} maxLength={20000} autoFocus={autoFocus} value={text} onChange={(event) => setText(event.target.value)} onKeyDown={onKey} placeholder={t("qc.ph")} className="border-0 bg-transparent px-2 text-lead shadow-none focus:ring-0" />
        <div className="flex flex-wrap items-center justify-between gap-3 px-1 pb-0.5 pt-1">
          <p className="text-caption text-faint">{t("qc.note")}</p>
          <Button type="submit">{t("qc.submit")} <ArrowRight aria-hidden /></Button>
        </div>
      </form>
      <div role="group" aria-label={t("qc.examples")} className="mt-4 flex flex-wrap items-center gap-2">
        <span className="text-caption text-white/60">{t("qc.examples")}</span>
        {examples.map((example) => (
          <button key={example} type="button" onClick={() => setText(example)} className={cn("min-h-11 max-w-full rounded-full border border-white/15 px-3.5 py-2 text-left text-small text-white/80 transition-[background-color,transform] duration-150 hover:bg-white/10 hover:text-white active:scale-[.97]")}>
            <span className="line-clamp-1">{example}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
