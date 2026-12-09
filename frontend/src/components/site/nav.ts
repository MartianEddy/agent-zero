import { FolderOpen, Network, Plus, BookOpen, UserRound, type LucideIcon } from "lucide-react";

export type NavItem = { label: string; labelKey: string; href: string; icon: LucideIcon; match: (path: string) => boolean };

/** The one top-level structure, used by the public header, the workspace sidebar and the mobile bars. */
export const PRIMARY_NAV: readonly NavItem[] = [
  { label: "Check a claim", labelKey: "nav.check", href: "/investigate", icon: Plus, match: (path) => path === "/investigate" },
  { label: "My cases", labelKey: "nav.cases", href: "/investigations", icon: FolderOpen, match: (path) => path.startsWith("/investigations") },
  { label: "Graph", labelKey: "nav.graph", href: "/graph", icon: Network, match: (path) => path.startsWith("/graph") },
  { label: "How it works", labelKey: "nav.how", href: "/how-it-works", icon: BookOpen, match: (path) => path === "/how-it-works" },
  { label: "Account", labelKey: "nav.account", href: "/account", icon: UserRound, match: (path) => path === "/account" || path === "/login" },
];

/** Supporting pages. Reachable from the menu and footer, never competing with the main five. */
export const MORE_LINKS = [
  { label: "Overview", labelKey: "nav.overview", href: "/dashboard" },
  { label: "Methodology", labelKey: "nav.methodology", href: "/methodology" },
  { label: "WhatsApp", labelKey: "nav.whatsapp", href: "/whatsapp" },
  { label: "For teams", labelKey: "nav.teams", href: "/newsrooms" },
  { label: "FAQ", labelKey: "nav.faq", href: "/faq" },
  { label: "About", labelKey: "nav.about", href: "/about" },
] as const;
