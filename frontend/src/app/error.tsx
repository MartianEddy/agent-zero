"use client";

import Link from "next/link";
import { useEffect } from "react";
import { RotateCcw } from "lucide-react";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { T } from "@/lib/i18n";

/** Shown when a page fails while rendering. The page can be retried; nothing the person typed is lost by this screen. */
export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  return (
    <main id="content" data-night className="night-wash grid min-h-screen place-items-center px-5 text-white">
      <div className="max-w-md text-center" role="alert">
        <Link href="/" aria-label="Agent Zero" className="mx-auto inline-flex"><Logo /></Link>
        <h1 className="headline mt-8 text-h2"><T k="err.500.title" /></h1>
        <p className="mt-4 text-body text-white/70"><T k="err.500.text" /></p>
        {error.digest && <p className="mt-3 font-mono text-caption text-white/55">{error.digest}</p>}
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Button onClick={reset}><RotateCcw aria-hidden /><T k="error.retry" /></Button>
          <Button asChild variant="glass"><Link href="/"><T k="err.home" /></Link></Button>
        </div>
      </div>
    </main>
  );
}
