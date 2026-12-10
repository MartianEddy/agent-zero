"use client";

import { Languages } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { LANGS, LANG_LABEL } from "@/lib/i18n.mjs";
import { cn } from "@/lib/utils";

/** English / Kiswahili switch. Display only: the choice is stored on this device and sent nowhere.
 *  `compact` is one quiet button that names the other language, for crowded headers. */
export function LanguageToggle({ tone = "light", className, compact = false }: { tone?: "light" | "dark"; className?: string; compact?: boolean }) {
  const { lang, setLang, t } = useI18n();
  if (compact) {
    const next = (lang === "en" ? "sw" : "en") as "en" | "sw";
    return (
      <button type="button" lang={next} onClick={() => setLang(next)} aria-label={`${t("lang.switch")}: ${LANG_LABEL[next]}`}
        className={cn("inline-flex min-h-11 items-center gap-1.5 rounded-md px-2.5 text-small font-medium transition-colors duration-150",
          tone === "dark" ? "text-white/60 hover:bg-white/10 hover:text-white" : "text-ink-soft hover:bg-subtle", className)}>
        <Languages className="size-4" aria-hidden />
        <span>{LANG_LABEL[next]}</span>
      </button>
    );
  }
  return (
    <div role="group" aria-label={t("lang.switch")} className={cn("inline-flex rounded-lg border p-0.5", tone === "dark" ? "border-white/15" : "border-line-strong bg-surface", className)}>
      {LANGS.map((code) => {
        const on = lang === code;
        return (
          <button key={code} type="button" lang={code} aria-label={LANG_LABEL[code as "en" | "sw"]} aria-pressed={on} onClick={() => setLang(code as "en" | "sw")}
            className={cn("min-h-10 min-w-11 rounded-md px-3 text-small font-medium transition-colors duration-150",
              tone === "dark" ? (on ? "bg-white text-ink" : "text-white/75 hover:bg-white/10 hover:text-white") : (on ? "bg-ink text-white" : "text-ink-soft hover:bg-subtle"))}>
            <span aria-hidden>{code.toUpperCase()}</span>
          </button>
        );
      })}
    </div>
  );
}
