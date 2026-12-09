import { hostOf } from "@/lib/reasons.mjs";

type T = (key: string, vars?: Record<string, string | number>) => string;

/** Translated relationship between a passage and the claim, e.g. "Challenges this". */
export function relLabel(t: T, relationship: string): string {
  const key = `rel.${relationship}`;
  const value = t(key);
  return value === key ? t("ev.f.CONTEXT") : value;
}

/** Site name shown next to a passage so it is never anonymous. */
export function siteName(url: string | null | undefined, fallback: string): string {
  return (url && hostOf(url)) || fallback;
}
