"use client";

import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { Logo } from "@/components/brand/Logo";
import { useI18n } from "@/lib/i18n";
import { WHATSAPP_CONTACT_URL } from "@/lib/contact";
import { COMPANY_LINKS, LEARN_NAV } from "./nav";

export function SiteFooter() {
  const { t } = useI18n();
  const product = [
    { label: t("nav.check"), href: "/investigate" },
    { label: t("nav.cases"), href: "/investigations" },
    { label: t("nav.graph"), href: "/graph" },
    { label: t("nav.account"), href: "/account" },
  ];
  const learn = [...LEARN_NAV.map((l) => ({ label: t(l.labelKey), href: l.href })), { label: t("nav.teams"), href: "/newsrooms" }, ...COMPANY_LINKS.map((l) => ({ label: t(l.labelKey), href: l.href }))];
  const columns = [{ title: t("foot.product"), links: product }, { title: t("foot.learn"), links: learn }];
  return (
    <footer data-night className="relative bg-night text-white">
      <div className="mx-auto grid w-full max-w-6xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-[1.5fr_1fr_1fr_1fr]">
        <div>
          <Link href="/" aria-label={t("nav.home")} className="inline-flex"><Logo /></Link>
          <p className="headline mt-5 max-w-xs text-h3 text-white/90">{t("foot.tagline")}</p>
          <p className="mt-3 text-caption text-white/60">{t("foot.company")}</p>
        </div>
        {columns.map((column) => (
          <nav key={column.title} aria-label={column.title}>
            <p className="eyebrow mb-3 text-white/60">{column.title}</p>
            <ul className="grid gap-0.5">
              {column.links.map((link) => <li key={link.href}><Link href={link.href} className="inline-flex min-h-11 items-center text-small text-white/70 transition-colors hover:text-white">{link.label}</Link></li>)}
            </ul>
          </nav>
        ))}
        <div>
          <p className="eyebrow mb-3 text-white/60">{t("nav.contact")}</p>
          <a href={WHATSAPP_CONTACT_URL} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 text-small text-white/70 transition-colors hover:text-white">{t("foot.whatsapp")} <ArrowUpRight className="size-3.5" aria-hidden /></a>
        </div>
      </div>
      <div className="border-t border-night-line">
        <p className="mx-auto w-full max-w-6xl px-5 py-5 text-caption text-white/60 sm:px-8">{t("foot.rights")}</p>
      </div>
    </footer>
  );
}
