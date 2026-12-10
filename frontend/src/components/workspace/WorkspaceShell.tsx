"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ArrowUpRight, Ellipsis, type LucideIcon } from "lucide-react";
import { APP_NAV, LEARN_NAV } from "@/components/site/nav";
import { Logo, LogoMark } from "@/components/brand/Logo";
import { AccountCard } from "@/components/auth/AccountChip";
import { LanguageToggle } from "@/components/site/LanguageToggle";
import { WHATSAPP_CONTACT_URL } from "@/lib/contact";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";

function NavLink({ href, label, icon: Icon, active, quiet }: { href: string; label: string; icon: LucideIcon; active?: boolean; quiet?: boolean }) {
  return (
    <Link href={href} aria-current={active ? "page" : undefined}
      className={cn("relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-small font-medium transition-colors duration-150",
        quiet ? "text-white/60 hover:bg-white/[0.06] hover:text-white" : "text-white/70 hover:bg-white/[0.06] hover:text-white",
        active && "bg-white/[0.09] text-white")}>
      {active && <span aria-hidden className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-brand" />}
      <Icon className={cn("size-4", active && "text-brand")} aria-hidden />{label}
    </Link>
  );
}

/**
 * The workspace. Desktop: a night sidebar (Check a claim, My cases, Graph, Overview; Learn below; account at the
 * bottom) beside a paper canvas. Mobile: a compact night bar on top and a four-tab bar below.
 */
export function WorkspaceShell({ children }: { children: ReactNode }) {
  const pathname = usePathname() ?? "";
  const { t } = useI18n();
  const next = pathname || "/investigations";
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[248px_minmax(0,1fr)]">
      <aside aria-label="Agent Zero" data-night className="sticky top-0 hidden h-screen flex-col gap-1 overflow-y-auto bg-night px-3 py-5 text-white lg:flex">
        <Link href="/" aria-label={t("nav.home")} className="mb-6 ml-1 inline-flex w-fit"><Logo /></Link>
        <nav aria-label={t("nav.main")} className="grid gap-0.5">
          {APP_NAV.map(({ href, labelKey, icon, match }) => <NavLink key={href} href={href} label={t(labelKey)} icon={icon} active={match(pathname)} />)}
        </nav>
        <p className="eyebrow mb-1 mt-7 px-3 text-white/55">{t("nav.learn")}</p>
        <nav aria-label={t("nav.learn")} className="grid gap-0.5">
          {LEARN_NAV.map((item) => <NavLink key={item.href} href={item.href} icon={item.icon} label={t(item.labelKey)} active={item.match(pathname)} quiet />)}
        </nav>
        <div className="mt-auto grid gap-3 pt-6">
          <LanguageToggle tone="dark" className="w-fit" />
          <AccountCard next={next} />
          <div className="flex items-center justify-between px-1 text-caption text-white/55">
            <a href={WHATSAPP_CONTACT_URL} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 hover:text-white">{t("nav.contact")} <ArrowUpRight className="size-3" aria-hidden /></a>
            <Link href="/privacy" className="inline-flex min-h-11 items-center hover:text-white">{t("nav.privacy")}</Link>
          </div>
        </div>
      </aside>

      <div className="min-w-0 pb-20 lg:pb-0">
        <header data-night className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-night-line bg-night/95 px-3 text-white backdrop-blur-md lg:hidden">
          <Link href="/" aria-label={t("nav.home")} className="flex min-h-11 items-center gap-2 pl-1"><LogoMark /><span className="text-small font-semibold tracking-tight">Agent Zero</span></Link>
          <div className="flex items-center gap-1.5">
            <LanguageToggle tone="dark" />
            <details className="group relative">
              <summary aria-label={t("nav.more.pages")} className="grid size-11 cursor-pointer list-none place-items-center rounded-md text-white/80 hover:bg-white/10 [&::-webkit-details-marker]:hidden">
                <Ellipsis className="size-5" aria-hidden />
              </summary>
              <div className="animate-pop-in absolute right-0 top-12 z-40 grid w-[min(20rem,calc(100vw-1.5rem))] origin-top-right gap-1 rounded-xl border border-night-line bg-night-2 p-3 shadow-pop">
                <nav aria-label={t("nav.learn")} className="grid gap-0.5">{LEARN_NAV.map((item) => <NavLink key={item.href} href={item.href} icon={item.icon} label={t(item.labelKey)} active={item.match(pathname)} quiet />)}</nav>
                <div className="mt-2"><AccountCard next={next} /></div>
                <div className="mt-1 flex items-center justify-between px-1 text-caption text-white/60">
                  <a href={WHATSAPP_CONTACT_URL} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center hover:text-white">{t("nav.contact")}</a>
                  <Link href="/privacy" className="inline-flex min-h-11 items-center hover:text-white">{t("nav.privacy")}</Link>
                </div>
              </div>
            </details>
          </div>
        </header>
        <main id="content">{children}</main>
      </div>

      <nav aria-label={t("nav.main")} className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-4 border-t border-line bg-surface/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md lg:hidden">
        {APP_NAV.map(({ href, labelKey, tabKey, icon: Icon, match }) => (
          <Link key={href} href={href} aria-current={match(pathname) ? "page" : undefined} className={cn("relative flex min-h-14 flex-col items-center justify-center gap-0.5 text-caption font-medium text-muted transition-colors", match(pathname) && "text-ink")}>
            {match(pathname) && <span aria-hidden className="absolute inset-x-6 top-0 h-0.5 rounded-b-full bg-brand-ink" />}
            <Icon className="size-5" aria-hidden /><span className="max-w-full truncate px-0.5">{t(tabKey ?? labelKey)}</span>
          </Link>
        ))}
      </nav>
    </div>
  );
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: ReactNode; title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 max-w-2xl">
        {eyebrow && <p className="eyebrow mb-2 text-brand-ink">{eyebrow}</p>}
        <h1 className="headline break-words text-h2">{title}</h1>
        {description && <p className="mt-3 text-body text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function WorkspacePage({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto w-full max-w-5xl px-4 py-8 sm:px-8 sm:py-12", className)}>{children}</div>;
}
