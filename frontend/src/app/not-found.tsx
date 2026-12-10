import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { SitePage } from "@/components/site/SitePage";
import { Button } from "@/components/ui/button";
import { Container, Eyebrow } from "@/components/site/Section";
import { T } from "@/lib/i18n";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <SitePage>
      <div data-night className="night-wash relative isolate min-h-[60vh] overflow-hidden text-white">
        <div className="bg-grid-dark pointer-events-none absolute inset-0 -z-10" />
        <Container className="py-24 sm:py-32">
          <Eyebrow dark><T k="err.404.eyebrow" /></Eyebrow>
          <h1 className="headline max-w-2xl text-h1"><T k="err.404.title" /></h1>
          <p className="mt-5 max-w-xl text-lead text-white/70"><T k="err.404.text" /></p>
          <div className="mt-9 flex flex-wrap gap-3">
            <Button asChild size="lg"><Link href="/investigate"><T k="nav.check" /> <ArrowRight aria-hidden /></Link></Button>
            <Button asChild size="lg" variant="glass"><Link href="/"><T k="err.home" /></Link></Button>
          </div>
        </Container>
      </div>
    </SitePage>
  );
}
