import { BookOpen, CircleHelp, FolderOpen, LayoutDashboard, Network, Plus, Scale, Smartphone, type LucideIcon } from "lucide-react";

export type NavItem = { label: string; labelKey: string; tabKey?: string; href: string; icon: LucideIcon; match: (path: string) => boolean };

/** The workspace. Four places, in the order people use them. Also the mobile tab bar. */
export const APP_NAV: readonly NavItem[] = [
  { label: "Check a claim", labelKey: "nav.check", tabKey: "nav.tab.check", href: "/investigate", icon: Plus, match: (path) => path === "/investigate" },
  { label: "My cases", labelKey: "nav.cases", tabKey: "nav.tab.cases", href: "/investigations", icon: FolderOpen, match: (path) => path.startsWith("/investigations") },
  { label: "Graph", labelKey: "nav.graph", tabKey: "nav.tab.graph", href: "/graph", icon: Network, match: (path) => path.startsWith("/graph") },
  { label: "Overview", labelKey: "nav.overview", tabKey: "nav.tab.overview", href: "/dashboard", icon: LayoutDashboard, match: (path) => path === "/dashboard" },
];

/** Reading material, grouped under "Learn" in the workspace and used as the public header links. */
export const LEARN_NAV: readonly NavItem[] = [
  { label: "How it works", labelKey: "nav.how", href: "/how-it-works", icon: BookOpen, match: (path) => path === "/how-it-works" },
  { label: "Methodology", labelKey: "nav.methodology", href: "/methodology", icon: Scale, match: (path) => path === "/methodology" },
  { label: "WhatsApp", labelKey: "nav.whatsapp", href: "/whatsapp", icon: Smartphone, match: (path) => path === "/whatsapp" },
  { label: "FAQ", labelKey: "nav.faq", href: "/faq", icon: CircleHelp, match: (path) => path === "/faq" },
];

type PublicLink = { label: string; labelKey: string; href: string; match: (path: string) => boolean };

/** Public header: three links only, so the row stays quiet. The rest live in the menu and footer. */
export const PUBLIC_NAV: readonly PublicLink[] = [
  LEARN_NAV[0],
  LEARN_NAV[1],
  { label: "For teams", labelKey: "nav.teams", href: "/newsrooms", match: (path) => path === "/newsrooms" },
];

/** In the mobile menu and footer, not the desktop header. */
export const PUBLIC_MORE: readonly PublicLink[] = [LEARN_NAV[2], LEARN_NAV[3]];

/** Footer and menu extras. */
export const COMPANY_LINKS = [
  { label: "About", labelKey: "nav.about", href: "/about" },
  { label: "Privacy", labelKey: "nav.privacy", href: "/privacy" },
] as const;
