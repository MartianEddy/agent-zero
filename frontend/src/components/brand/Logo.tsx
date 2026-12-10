import Image from "next/image";
import { cn } from "@/lib/utils";

/** The wordmark. The artwork is white on transparent, so it always sits on its own night backing. */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("relative inline-flex h-9 w-[110px] items-center justify-center overflow-hidden rounded-lg border border-white/10 bg-[#0b0d0e] align-middle", className)}>
      <Image className="block h-[55px] w-[110px] max-w-none flex-none object-cover" src="/brand/agent-0-logo.png" alt="Agent Zero" width={1774} height={887} priority />
    </span>
  );
}

/** The ring mark on its own, for tight spaces. */
export function LogoMark({ className }: { className?: string }) {
  return <Image src="/brand/agent-0-mark.png" alt="" aria-hidden width={64} height={64} className={cn("size-8 rounded-lg", className)} />;
}
