"use client";

import { useState } from "react";
import { Expand, ImageOff, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useI18n } from "@/lib/i18n";
import { formatTimestamp, previewUrl } from "@/lib/media.mjs";
import { cn } from "@/lib/utils";
import { useImageState } from "./media-image";

/**
 * The submitted image in three distinct states: preparing (skeleton), not available (with Try again),
 * and loaded. `signal` changes whenever the case update could matter (preview became ready, case
 * finished), which starts a fresh request, so polling brings the image in without a reload.
 */
export function PreviewImage({ id, enabled, signal, ratio, onOpen, compact = false }: { id: string; enabled: boolean; signal: string; ratio?: number | null; onOpen?: () => void; compact?: boolean }) {
  const { t } = useI18n();
  const [attempt, setAttempt] = useState(0);
  const key = `${id}|${signal}|${attempt}`;
  const { state, imageProps } = useImageState(key);
  const aspect = ratio && ratio > 0 ? ratio : 4 / 3;

  if (!enabled) {
    return (
      <div className={cn("relative w-full overflow-hidden rounded-lg bg-night-2", compact ? "size-24" : "")} style={compact ? undefined : { aspectRatio: String(aspect), maxHeight: "70vh", minHeight: "14rem" }}>
        <Skeleton className="absolute inset-0 rounded-none bg-white/10" />
        <p className="absolute inset-0 grid place-items-center p-3 text-center text-sm text-white/75" role="status" aria-live="polite">{compact ? "" : t("media.preparing")}</p>
        {compact && <span className="sr-only" role="status" aria-live="polite">{t("media.preparing")}</span>}
      </div>
    );
  }
  if (state === "error") {
    return (
      <div className={cn("grid place-items-center rounded-lg bg-night-2 p-3 text-center", compact ? "size-24" : "min-h-56 p-6")} role="alert">
        <div className="grid justify-items-center gap-2">
          <ImageOff className="size-5 text-white/65" aria-hidden />
          {!compact && <p className="text-sm text-white/80">{t("media.unavailable")}</p>}
          <Button type="button" variant="glass" size="sm" onClick={() => setAttempt((n) => n + 1)} aria-label={compact ? `${t("media.unavailable")} ${t("media.retry")}` : undefined}><RotateCcw aria-hidden />{!compact && t("media.retry")}</Button>
        </div>
      </div>
    );
  }
  const image = (
    // eslint-disable-next-line @next/next/no-img-element
    <img key={key} {...imageProps} src={attempt ? `${previewUrl(id)}?r=${attempt}` : previewUrl(id)} alt={t("media.hero.alt")} decoding="async"
      className={cn("size-full object-contain transition-opacity duration-200 motion-reduce:transition-none", state === "loaded" ? "opacity-100" : "opacity-0")} />
  );
  return (
    <div className={cn("relative w-full overflow-hidden rounded-lg bg-night-2", compact ? "size-24" : "")} style={compact ? undefined : { aspectRatio: String(aspect), maxHeight: "70vh", minHeight: "14rem" }} aria-busy={state === "loading"}>
      {state === "loading" && <><Skeleton className="absolute inset-0 rounded-none bg-white/10" /><span className="sr-only" role="status" aria-live="polite">{t("media.loading")}</span></>}
      {onOpen ? (
        <button type="button" onClick={onOpen} disabled={state !== "loaded"} aria-label={t("media.fullscreen")} className="group absolute inset-0 block cursor-zoom-in focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-brand">
          {image}
          {!compact && state === "loaded" && <span aria-hidden className="absolute bottom-3 right-3 inline-flex size-11 items-center justify-center rounded-md border border-white/20 bg-night/70 text-white"><Expand className="size-4" /></span>}
        </button>
      ) : image}
    </div>
  );
}

/** One keyframe in the strip, labelled with its timestamp. */
export function FrameThumb({ src, seconds, onOpen }: { src: string; seconds: number | null; onOpen: () => void }) {
  const { t } = useI18n();
  const { state, imageProps } = useImageState(src);
  const time = formatTimestamp(seconds);
  return (
    <li className="w-40 shrink-0 snap-start">
      <button type="button" onClick={onOpen} disabled={state === "error"} aria-label={t("media.frame.open", { time })}
        className="group block w-full min-h-11 overflow-hidden rounded-lg border border-line bg-night-2 text-left transition-transform duration-150 ease-out active:scale-[.97]">
        <span className="relative block aspect-video w-full">
          {state === "loading" && <Skeleton className="absolute inset-0 rounded-none bg-white/10" />}
          {state === "error" ? <span className="absolute inset-0 grid place-items-center p-2 text-center text-xs text-white/75">{t("media.frame.missing")}</span>
            // eslint-disable-next-line @next/next/no-img-element
            : <img {...imageProps} src={src} alt={t("media.frame.at", { time })} loading="lazy" decoding="async" className={cn("size-full object-cover transition-opacity duration-200 motion-reduce:transition-none", state === "loaded" ? "opacity-100" : "opacity-0")} />}
        </span>
        <span className="block bg-surface px-2.5 py-1.5 text-xs font-medium tabular-nums text-ink-soft">{time}</span>
      </button>
    </li>
  );
}
