import Link from "next/link";
import { ArrowRight, Building2, GraduationCap, Newspaper, Users } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { ChatMock } from "@/components/site/ChatMock";
import { FlowDemo } from "@/components/site/FlowDemo";
import { QuickCheck } from "@/components/site/QuickCheck";
import { ResultPreview } from "@/components/site/ResultPreview";
import { Container, CtaBand, Eyebrow, Section, SectionHeading } from "@/components/site/Section";
import { SitePage } from "@/components/site/SitePage";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { WHATSAPP_CONTACT_URL } from "@/lib/contact";
import { T } from "@/lib/i18n";
import { VERDICT_ORDER, verdictView } from "@/lib/verdict";

const PRINCIPLES = ["h.p1", "h.p2", "h.p3"];
const TRUST = ["h.t1", "h.t2", "h.t3"];
const AUDIENCES = [{ key: "h.aud1", icon: Newspaper }, { key: "h.aud2", icon: Building2 }, { key: "h.aud3", icon: Users }, { key: "h.aud4", icon: GraduationCap }];

export default function HomePage() {
  return (
    <SitePage>
      {/* Hero: one job, check a claim. The composer is the hero. */}
      <div data-night className="night-wash relative isolate overflow-hidden text-white">
        <div className="bg-grid-dark pointer-events-none absolute inset-0 -z-10" />
        <Container className="pb-20 pt-16 sm:pb-28 sm:pt-24">
          <Reveal>
            <Eyebrow dark><T k="home.eyebrow" /></Eyebrow>
            <h1 className="headline max-w-3xl text-display">
              <T k="home.title.a" /> <em className="text-brand"><T k="home.title.b" /></em>
            </h1>
            <p className="mt-6 max-w-xl text-lead text-white/70"><T k="home.sub" /></p>
          </Reveal>
          <Reveal delay={0.08} className="mt-10 max-w-3xl"><QuickCheck /></Reveal>
          <ul className="mt-10 flex flex-wrap gap-x-8 gap-y-2 text-small text-white/65">
            {["home.point.1", "home.point.2", "home.point.3"].map((item) => <li key={item} className="flex items-center gap-2"><span aria-hidden className="size-1 rounded-full bg-brand" /><T k={item} /></li>)}
          </ul>
        </Container>
      </div>

      {/* Principles: three plain promises, separated by hairlines, no cards. */}
      <Section className="py-14 sm:py-20">
        <ul className="grid gap-px overflow-hidden rounded-2xl border border-line bg-line md:grid-cols-3">
          {PRINCIPLES.map((key, index) => (
            <li key={key} className="bg-surface p-6 sm:p-8">
              <span className="font-mono text-caption text-faint">0{index + 1}</span>
              <h2 className="mt-3 text-h3 font-semibold tracking-tight"><T k={`${key}.t`} /></h2>
              <p className="mt-2 text-small text-muted"><T k={`${key}.x`} /></p>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="how-it-works" tone="subtle">
        <SectionHeading eyebrow={<T k="h.flow.eyebrow" />} title={<T k="h.flow.title" />} intro={<T k="h.flow.intro" />} className="mb-10" />
        <FlowDemo />
        <p className="mt-8 text-small"><Link href="/methodology" className="inline-flex min-h-11 items-center gap-1.5 font-medium text-brand-ink underline-offset-4 hover:underline"><T k="h.flow.link" /> <ArrowRight className="size-4" aria-hidden /></Link></p>
      </Section>

      {/* Result: product proof, not decoration. */}
      <Section>
        <div className="grid gap-12 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] lg:items-center">
          <Reveal>
            <Eyebrow><T k="h.res.eyebrow" /></Eyebrow>
            <h2 className="headline text-h2"><T k="h.res.title" /></h2>
            <p className="mt-4 text-lead text-muted"><T k="h.res.intro" /></p>
            <ul className="mt-8 grid gap-3">
              {VERDICT_ORDER.map((status) => { const view = verdictView(status); const Icon = view.icon; return (
                <li key={status} className="flex flex-wrap items-start gap-x-3 gap-y-1">
                  <Badge tone={view.tone} className="shrink-0"><Icon aria-hidden />{view.short}</Badge>
                  <span className="min-w-0 flex-1 basis-56 text-small text-muted">{view.meaning}</span>
                </li>
              ); })}
            </ul>
          </Reveal>
          <Reveal delay={0.08}><ResultPreview /></Reveal>
        </div>
      </Section>

      {/* Trust */}
      <section data-night className="night-wash relative isolate overflow-hidden border-y border-night-line py-20 text-white sm:py-28">
        <Container>
          <SectionHeading dark eyebrow={<T k="h.trust.eyebrow" />} title={<T k="h.trust.title" />} intro={<T k="h.trust.intro" />} className="mb-10" />
          <ol className="grid gap-px overflow-hidden rounded-2xl border border-night-line bg-night-line md:grid-cols-3">
            {TRUST.map((key, index) => (
              <li key={key} className="bg-night-2 p-6 sm:p-8"><span className="font-mono text-caption text-brand">0{index + 1}</span><h3 className="headline mt-3 text-h3"><T k={`${key}.t`} /></h3><p className="mt-2 text-small text-white/70"><T k={`${key}.x`} /></p></li>
            ))}
          </ol>
          <div className="mt-10"><Button asChild variant="glass" size="lg"><Link href="/methodology"><T k="h.trust.cta" /> <ArrowRight aria-hidden /></Link></Button></div>
        </Container>
      </section>

      <Section>
        <Reveal className="mb-10 max-w-2xl"><Eyebrow><T k="h.aud.eyebrow" /></Eyebrow><h2 className="headline text-h2"><T k="h.aud.title" /></h2></Reveal>
        <ul className="grid gap-x-8 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
          {AUDIENCES.map(({ key, icon: Icon }, index) => (
            <li key={key}>
              <Reveal delay={index * 0.05}>
                <Icon className="mb-3 size-5 text-brand-ink" aria-hidden />
                <h3 className="text-[15px] font-semibold"><T k={`${key}.t`} /></h3>
                <p className="mt-1.5 text-small text-muted"><T k={`${key}.x`} /></p>
              </Reveal>
            </li>
          ))}
        </ul>
      </Section>

      {/* WhatsApp */}
      <Section tone="subtle">
        <div className="grid gap-12 lg:grid-cols-2 lg:items-center">
          <Reveal className="flex justify-center lg:order-last"><ChatMock /></Reveal>
          <Reveal delay={0.08}>
            <Eyebrow><T k="h.wa.eyebrow" /></Eyebrow>
            <h2 className="headline text-h2"><T k="h.wa.title" /></h2>
            <p className="mt-5 text-lead text-muted"><T k="h.wa.text" /></p>
            <div className="mt-8 flex flex-wrap gap-3"><Button asChild size="lg"><a href={WHATSAPP_CONTACT_URL} target="_blank" rel="noopener noreferrer"><T k="h.wa.open" /> <ArrowRight aria-hidden /></a></Button><Button asChild size="lg" variant="outline"><Link href="/whatsapp"><T k="h.wa.how" /></Link></Button></div>
          </Reveal>
        </div>
      </Section>

      <CtaBand title={<T k="h.cta.title" />} text={<T k="h.cta.text" />}>
        <Button asChild size="lg"><Link href="/investigate"><T k="home.cta.start" /> <ArrowRight aria-hidden /></Link></Button>
        <Button asChild size="lg" variant="glass"><Link href="/faq"><T k="h.cta.faq" /></Link></Button>
      </CtaBand>
    </SitePage>
  );
}
