"use client";

import { useId } from "react";
import { CalendarCheck, Check, Landmark, MessageSquareQuote, Scale, ImageIcon, Sigma, type LucideIcon } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { ClaimType } from "@/app/investigate/types";

const ICONS: Record<ClaimType, LucideIcon> = {
  SETTLED_FACT: Landmark,
  CHECKABLE_EVENT: CalendarCheck,
  STATISTICAL: Sigma,
  MEDIA_CLAIM: ImageIcon,
  CONTESTED: Scale,
  OPINION_OR_PREDICTION: MessageSquareQuote,
};

/** Pick what kind of claim it is. Each choice says what it means, so nobody has to guess. */
export function KindPicker({ value, options, onChange }: { value: ClaimType; options: ClaimType[]; onChange: (next: ClaimType) => void }) {
  const { t } = useI18n();
  const name = useId();
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-semibold text-ink">{t("intake.claim.kind")}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((type) => {
          const Icon = ICONS[type];
          const selected = value === type;
          return (
            <label key={type} className={cn(
              "group relative flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 transition-[border-color,background-color,box-shadow] duration-150 focus-within:ring-4 focus-within:ring-brand/40",
              selected ? "border-brand-ink bg-brand-soft/60 shadow-card" : "border-line bg-surface hover:border-line-strong hover:bg-subtle/60",
            )}>
              <input type="radio" name={name} value={type} checked={selected} onChange={() => onChange(type)} className="sr-only" />
              <span className={cn("mt-0.5 grid size-8 shrink-0 place-items-center rounded-md transition-colors", selected ? "bg-brand text-ink" : "bg-subtle text-muted group-hover:text-ink")}><Icon className="size-4" aria-hidden /></span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold leading-5">{t(`claimtype.${type}`)}</span>
                <span className="mt-0.5 block text-xs leading-5 text-muted">{t(`claimdesc.${type}`)}</span>
              </span>
              {selected && <Check className="mt-1 size-4 shrink-0 text-brand-ink" aria-hidden />}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
