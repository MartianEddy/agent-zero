import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Reveal } from "@/components/motion/Reveal";

export function Container({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("mx-auto w-full max-w-6xl px-5 sm:px-8", className)}>{children}</div>;
}

type Tone = "plain" | "surface" | "subtle" | "dark" | "lime" | "mint" | "violet" | "sky";
// Public pages use paper, white and night only. The old tinted tones fall back to subtle.
const TONES: Record<Tone, string> = {
  plain: "",
  surface: "bg-surface border-y border-line",
  subtle: "bg-subtle/70 border-y border-line",
  dark: "bg-night text-white",
  lime: "bg-subtle/70 border-y border-line",
  mint: "bg-subtle/70 border-y border-line",
  violet: "bg-subtle/70 border-y border-line",
  sky: "bg-subtle/70 border-y border-line",
};

export function Section({ className, children, tone = "plain", id }: { className?: string; children: ReactNode; tone?: Tone; id?: string }) {
  return (
    <section id={id} data-night={tone === "dark" ? "" : undefined} className={cn("relative py-16 sm:py-24", TONES[tone], className)}>
      <Container>{children}</Container>
    </section>
  );
}

/** A small label above a heading. A lime dot marks it as ours; there is no pill or border. */
export function Eyebrow({ children, className, dark = false }: { children: ReactNode; className?: string; dark?: boolean }) {
  return (
    <p className={cn("eyebrow mb-4 inline-flex items-center gap-2", dark ? "text-brand" : "text-brand-ink", className)}>
      <span aria-hidden className={cn("size-1.5 rounded-full", dark ? "bg-brand" : "bg-brand-ink")} />{children}
    </p>
  );
}

export function SectionHeading({ eyebrow, title, intro, className, dark = false, center = false }: { eyebrow?: ReactNode; title: ReactNode; intro?: ReactNode; className?: string; dark?: boolean; center?: boolean }) {
  return (
    <Reveal className={cn("mb-12 max-w-2xl", center && "mx-auto text-center", className)}>
      {eyebrow && <Eyebrow dark={dark}>{eyebrow}</Eyebrow>}
      <h2 className={cn("headline text-h2", dark ? "text-white" : "text-ink")}>{title}</h2>
      {intro && <p className={cn("mt-4 text-lead", dark ? "text-white/65" : "text-muted")}>{intro}</p>}
    </Reveal>
  );
}

export function PageHero({ eyebrow, title, intro, children }: { eyebrow: ReactNode; title: ReactNode; intro: ReactNode; children?: ReactNode }) {
  return (
    <div data-night className="night-wash relative isolate overflow-hidden border-b border-night-line text-white">
      <div className="bg-grid-dark pointer-events-none absolute inset-0 -z-10" />
      <Container className="py-16 sm:py-24">
        <Reveal>
          <Eyebrow dark>{eyebrow}</Eyebrow>
          <h1 className="headline max-w-3xl text-h1">{title}</h1>
          <p className="mt-6 max-w-2xl text-lead text-white/65">{intro}</p>
          {children && <div className="mt-9 flex flex-wrap gap-3">{children}</div>}
        </Reveal>
      </Container>
    </div>
  );
}

export function CtaBand({ title, text, children }: { title: ReactNode; text: ReactNode; children: ReactNode }) {
  return (
    <section data-night className="night-wash relative isolate overflow-hidden border-t border-night-line py-20 text-white sm:py-28">
      <Container>
        <Reveal className="mx-auto max-w-2xl text-center">
          <h2 className="headline text-h2">{title}</h2>
          <p className="mt-4 text-lead text-white/65">{text}</p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">{children}</div>
        </Reveal>
      </Container>
    </section>
  );
}
