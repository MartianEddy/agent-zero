import type { Metadata, Viewport } from "next";
import { Instrument_Serif } from "next/font/google";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { RouteFocus, SkipLink } from "@/components/site/RouteFocus";
import { Toaster } from "@/components/ui/toaster";
import "./globals.css";

// One display face, used only for headlines. Everything operated (controls, labels, data) is Geist.
const display = Instrument_Serif({ subsets: ["latin"], weight: "400", style: ["normal", "italic"], variable: "--font-display-serif", display: "swap" });

const DESCRIPTION = "Paste a claim or a link. Agent Zero finds the sources, compares what they say, and tells you plainly what holds up and what does not. AI investigates. Humans decide.";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"),
  title: { default: "Agent Zero · Check a claim before you share it", template: "%s · Agent Zero" },
  description: DESCRIPTION,
  applicationName: "Agent Zero",
  openGraph: {
    type: "website",
    siteName: "Agent Zero",
    title: "Agent Zero · Check a claim before you share it",
    description: DESCRIPTION,
    locale: "en_KE",
    alternateLocale: ["sw_KE"],
    images: [{ url: "/brand/agent-0-mark.png", width: 512, height: 512, alt: "Agent Zero" }],
  },
  twitter: { card: "summary", title: "Agent Zero", description: DESCRIPTION, images: ["/brand/agent-0-mark.png"] },
};
export const viewport: Viewport = { themeColor: "#080b09", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en-KE" data-scroll-behavior="smooth" className={`${GeistSans.variable} ${GeistMono.variable} ${display.variable}`}>
      <body>
        <SkipLink />
        <RouteFocus />
        {children}
        <Toaster />
      </body>
    </html>
  );
}
