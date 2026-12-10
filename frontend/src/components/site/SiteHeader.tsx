"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Menu, X } from "lucide-react";
import { Logo } from "@/components/brand/Logo";
import { useI18n } from "@/lib/i18n";
import { AccountLink } from "@/components/auth/AccountChip";
import { LanguageToggle } from "./LanguageToggle";
import { cn } from "@/lib/utils";
import { COMPANY_LINKS, PUBLIC_MORE, PUBLIC_NAV } from "./nav";

const cta = "inline-flex min-h-11 items-center justify-center gap-1.5 rounded-md bg-brand px-4 text-small font-semibold text-ink transition-[background-color,transform] duration-150 ease-out hover:bg-brand-strong active:scale-[.97]";

/** Public header: night, one row. Learn links on the left of centre, account and one primary action on the right. */
export function SiteHeader() {
  const pathname = usePathname() ?? "";
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header data-night className={cn("sticky top-0 z-40 border-b transition-[background-color,border-color] duration-200", scrolled || open ? "border-night-line bg-night/90 backdrop-blur-md" : "border-transparent bg-night")}>
      <div className="mx-auto flex h-16 w-full max-w-6xl items-center gap-4 px-5 sm:px-8">
        <Link href="/" aria-label={t("nav.home")} className="shrink-0"><Logo /></Link>
        <nav aria-label={t("nav.main")} className="ml-8 hidden items-center gap-1 lg:flex">
          {PUBLIC_NAV.map((link) => {
            const active = link.match(pathname);
            return (
              <Link key={link.href} href={link.href} aria-current={active ? "page" : undefined}
                className={cn("relative rounded-md px-3 py-2 text-small font-medium text-white/65 transition-colors duration-150 hover:text-white", active && "text-white")}>
                {t(link.labelKey)}
                {active && <span aria-hidden className="absolute inset-x-3 -bottom-[13px] h-px bg-brand" />}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto hidden items-center gap-1 lg:flex">
          <LanguageToggle tone="dark" compact />
          <AccountLink tone="dark" plain />
          <span aria-hidden className="mx-2 h-5 w-px bg-white/10" />
          <Link href="/investigate" className={cta}>{t("nav.check")}</Link>
        </div>
        <div className="ml-auto flex items-center gap-2 lg:hidden">
          <Link href="/investigate" className={cta}>{t("nav.check")}</Link>
          <button type="button" aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? t("nav.menu.close") : t("nav.menu.open")} onClick={() => setOpen((value) => !value)}
            className="grid size-11 place-items-center rounded-md text-white transition-colors hover:bg-white/10">
            {open ? <X className="size-5" aria-hidden /> : <Menu className="size-5" aria-hidden />}
          </button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label={t("nav.mobile")} className="animate-fade-in max-h-[calc(100dvh-4rem)] overflow-y-auto border-t border-night-line bg-night px-5 pb-6 pt-3 lg:hidden">
          <ul className="grid gap-0.5">
            {PUBLIC_NAV.map((link) => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} aria-current={link.match(pathname) ? "page" : undefined} className={cn("flex min-h-12 items-center rounded-md px-3 text-[15px] font-medium text-white/80 hover:bg-white/10", link.match(pathname) && "bg-white/10 text-white")}>{t(link.labelKey)}</Link></li>
            ))}
            {PUBLIC_MORE.map((link) => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} aria-current={link.match(pathname) ? "page" : undefined} className={cn("flex min-h-12 items-center rounded-md px-3 text-[15px] font-medium text-white/80 hover:bg-white/10", link.match(pathname) && "bg-white/10 text-white")}>{t(link.labelKey)}</Link></li>
            ))}
            {COMPANY_LINKS.map((link) => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} className="flex min-h-12 items-center rounded-md px-3 text-[15px] text-white/60 hover:bg-white/10 hover:text-white">{t(link.labelKey)}</Link></li>
            ))}
          </ul>
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-night-line pt-4">
            <LanguageToggle tone="dark" />
            <AccountLink tone="dark" />
          </div>
        </nav>
      )}
    </header>
  );
}
