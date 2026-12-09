"use client";

import { useCallback, useEffect, useSyncExternalStore } from "react";
import { cookieFor, HTML_LANG, langFromCookie, langFromNavigator, LANG_STORAGE_KEY, normalizeLang, translate } from "./i18n.mjs";

export type Lang = "en" | "sw";
type Vars = Record<string, string | number>;

// A tiny external store, so any component can read the language without a provider and the server
// render (always English) matches the first client render. The stored choice is applied right after.
let current: Lang = "en";
let loaded = false;
const listeners = new Set<() => void>();

function load(): Lang {
  try {
    const fromCookie = langFromCookie(document.cookie);
    if (fromCookie) return fromCookie as Lang;
    const stored = window.localStorage.getItem(LANG_STORAGE_KEY);
    if (stored) return normalizeLang(stored) as Lang;
    return langFromNavigator(navigator.languages ?? [navigator.language]) as Lang;
  } catch {
    return "en";
  }
}

function snapshot(): Lang {
  if (!loaded && typeof document !== "undefined") { current = load(); loaded = true; }
  return current;
}
function subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener); }; }

export function setLanguage(next: Lang) {
  current = normalizeLang(next) as Lang;
  loaded = true;
  try {
    document.cookie = cookieFor(current);
    window.localStorage.setItem(LANG_STORAGE_KEY, current);
  } catch { /* storage can be blocked; the choice then lasts for this visit only */ }
  document.documentElement.lang = HTML_LANG[current];
  listeners.forEach((listener) => listener());
}

export function useI18n() {
  const lang = useSyncExternalStore(subscribe, snapshot, () => "en" as Lang);
  useEffect(() => { document.documentElement.lang = HTML_LANG[lang]; }, [lang]);
  const t = useCallback((key: string, vars?: Vars) => translate(lang, key, vars) as string, [lang]);
  return { lang, t, setLang: setLanguage };
}

/** For server-rendered pages: `<T k="home.sub" />` renders the string in the visitor's language. */
export function T({ k, vars }: { k: string; vars?: Vars }) {
  const { t } = useI18n();
  return <>{t(k, vars)}</>;
}
