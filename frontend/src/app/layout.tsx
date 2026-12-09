import type { Metadata, Viewport } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { RouteFocus, SkipLink } from "@/components/site/RouteFocus";
import { Toaster } from "@/components/ui/toaster";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Agent 0: check a claim before you share it", template: "%s | Agent 0" },
  description: "Paste a claim or a link. Agent 0 finds the sources, compares what they say, and tells you plainly what holds up and what does not.",
};
export const viewport: Viewport = { themeColor: "#fafaf7", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en-KE" data-scroll-behavior="smooth" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <body>
        <SkipLink />
        <RouteFocus />
        {children}
        <Toaster />
      </body>
    </html>
  );
}
