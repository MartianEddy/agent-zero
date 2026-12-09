"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Menu, X } from "lucide-react";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/lib/i18n";
import { AccountLink } from "@/components/auth/AccountChip";
import { LanguageToggle } from "./LanguageToggle";
import { cn } from "@/lib/utils";
import { MORE_LINKS, PRIMARY_NAV } from "./nav";

export function SiteHeader() {
  const pathname = usePathname();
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
    <header className={cn("sticky top-0 z-40 border-b transition-colors duration-300", scrolled || open ? "border-night-line bg-night/90 backdrop-blur-md" : "border-transparent bg-night")}>
      <div className="mx-auto flex h-16 w-full max-w-6xl items-center gap-6 px-5 sm:px-8">
        <Link href="/" aria-label={t("nav.home")} className="shrink-0"><Logo /></Link>
        <nav aria-label={t("nav.main")} className="ml-auto hidden items-center gap-1 lg:flex">
          {PRIMARY_NAV.map((link) => (
            <Link key={link.href} href={link.href} aria-current={link.match(pathname ?? "") ? "page" : undefined}
              className={cn("rounded-md px-3 py-2 text-sm font-medium text-white/65 transition-colors hover:text-white", link.match(pathname ?? "") && "bg-white/10 text-white")}>
              {t(link.labelKey)}
            </Link>
          ))}
        </nav>
        <LanguageToggle tone="dark" className="hidden lg:inline-flex" />
        <AccountLink tone="dark" className="hidden lg:inline-flex" />
        <div className="ml-auto flex items-center gap-2 lg:hidden">
          <LanguageToggle tone="dark" />
          <AccountLink tone="dark" className="px-2" />
          <Button variant="ghost" size="icon" className="text-white hover:bg-white/10 lg:hidden" aria-expanded={open} aria-controls="mobile-nav" aria-label={open ? t("nav.menu.close") : t("nav.menu.open")} onClick={() => setOpen((value) => !value)}>
            {open ? <X /> : <Menu />}
          </Button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label={t("nav.mobile")} className="animate-fade-in max-h-[calc(100dvh-4rem)] overflow-y-auto border-t border-night-line bg-night px-5 pb-6 pt-3 lg:hidden">
          <ul className="grid gap-1">
            {PRIMARY_NAV.map((link) => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} aria-current={link.match(pathname ?? "") ? "page" : undefined} className={cn("flex min-h-12 items-center gap-3 rounded-md px-3 text-[15px] font-medium text-white/85 hover:bg-white/10", link.match(pathname ?? "") && "bg-white/10 text-white")}><link.icon className="size-4" aria-hidden />{t(link.labelKey)}</Link></li>
            ))}
          </ul>
          <p className="mb-1 mt-5 px-3 text-[11px] font-semibold uppercase tracking-wider text-white/55">{t("nav.more")}</p>
          <ul className="grid gap-1">
            {MORE_LINKS.map((link) => (
              <li key={link.href}><Link href={link.href} onClick={() => setOpen(false)} className="flex min-h-11 items-center rounded-md px-3 text-sm text-white/65 hover:bg-white/10 hover:text-white">{t(link.labelKey)}</Link></li>
            ))}
          </ul>
        </nav>
      )}
    </header>
  );
}
