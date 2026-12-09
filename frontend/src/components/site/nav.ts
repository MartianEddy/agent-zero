import { FolderOpen, Network, Plus, BookOpen, UserRound, type LucideIcon } from "lucide-react";

export type NavItem = { label: string; href: string; icon: LucideIcon; match: (path: string) => boolean };

/** The one top-level structure, used by the public header, the workspace sidebar and the mobile bars. */
export const PRIMARY_NAV: readonly NavItem[] = [
  { label: "Check a claim", href: "/investigate", icon: Plus, match: (path) => path === "/investigate" },
  { label: "My cases", href: "/investigations", icon: FolderOpen, match: (path) => path.startsWith("/investigations") },
  { label: "Graph", href: "/graph", icon: Network, match: (path) => path.startsWith("/graph") },
  { label: "How it works", href: "/how-it-works", icon: BookOpen, match: (path) => path === "/how-it-works" },
  { label: "Account", href: "/account", icon: UserRound, match: (path) => path === "/account" || path === "/login" },
];

/** Supporting pages. Reachable from the menu and footer, never competing with the main five. */
export const MORE_LINKS = [
  { label: "Overview", href: "/dashboard" },
  { label: "Methodology", href: "/methodology" },
  { label: "WhatsApp", href: "/whatsapp" },
  { label: "For teams", href: "/newsrooms" },
  { label: "FAQ", href: "/faq" },
  { label: "About", href: "/about" },
] as const;
