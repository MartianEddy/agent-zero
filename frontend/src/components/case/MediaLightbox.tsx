"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Dialog } from "radix-ui";
import { ChevronLeft, ChevronRight, Maximize2, X, ZoomIn, ZoomOut } from "lucide-react";
import { clampOffset, clampZoom, formatTimestamp, MAX_ZOOM, MIN_ZOOM, ZOOM_STEP, zoomOffset } from "@/lib/media.mjs";
import { useI18n } from "@/lib/i18n";
import { useImageState } from "./media-image";

export type LightboxItem = { src: string; seconds: number | null };
type View = { scale: number; x: number; y: number };
const FIT: View = { scale: 1, x: 0, y: 0 };
const iconButton = "inline-flex size-11 items-center justify-center rounded-md border border-white/20 bg-white/5 text-white transition-[background-color,transform] duration-150 ease-out hover:bg-white/10 active:scale-[.97] disabled:pointer-events-none disabled:opacity-40 [&_svg]:size-5";

/**
 * Full-screen viewer. Radix Dialog gives the focus trap, Esc and focus return. The stage handles wheel and
 * pinch zoom, drag to pan, and double-tap. It is remounted per frame (key), so each frame starts fitted.
 */
export function MediaLightbox({ items, index, onIndexChange, onClose }: { items: LightboxItem[]; index: number | null; onIndexChange: (index: number) => void; onClose: () => void }) {
  const { t } = useI18n();
  const open = index !== null && items.length > 0;
  const current = open ? Math.min(Math.max(index, 0), items.length - 1) : 0;
  const many = items.length > 1;
  const step = useCallback((by: number) => { onIndexChange((current + by + items.length) % items.length); }, [current, items.length, onIndexChange]);
  const item = items[current];
  const label = item?.seconds === null || item === undefined ? t("media.hero.alt") : t("media.frame.at", { time: formatTimestamp(item.seconds) });

  return (
    <Dialog.Root open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-night/95 backdrop-blur-sm data-[state=open]:animate-fade-only" />
        <Dialog.Content aria-describedby="lightbox-help" className="fixed inset-0 z-50 flex flex-col text-white outline-none" onOpenAutoFocus={(event) => { event.preventDefault(); (event.currentTarget as HTMLElement).focus(); }}
          onKeyDown={(event: KeyboardEvent) => {
            if (!many) return;
            if (event.key === "ArrowRight") { event.preventDefault(); step(1); }
            if (event.key === "ArrowLeft") { event.preventDefault(); step(-1); }
          }}>
          <Dialog.Title className="sr-only">{t("media.lb.title")}</Dialog.Title>
          <Dialog.Description id="lightbox-help" className="sr-only">{t("media.lb.help")}</Dialog.Description>
          {item && <Stage key={`${current}:${item.src}`} item={item} label={label} count={many ? t("media.lb.count", { n: current + 1, total: items.length }) : null} onPrev={many ? () => step(-1) : undefined} onNext={many ? () => step(1) : undefined} />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Stage({ item, label, count, onPrev, onNext }: { item: LightboxItem; label: string; count: string | null; onPrev?: () => void; onNext?: () => void }) {
  const { t } = useI18n();
  const [view, setView] = useState<View>(FIT);
  const [moving, setMoving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [stage, setStage] = useState<HTMLDivElement | null>(null);
  const imageRef = useRef<HTMLImageElement | null>(null);
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const gesture = useRef({ distance: 0, scale: 1, lastTap: 0, tapX: 0, tapY: 0, moved: false });
  const key = `${item.src}#${attempt}`;
  const { state, imageProps } = useImageState(key);

  const zoomTo = useCallback((target: number, around?: { x: number; y: number }) => {
    setView((from) => {
      const scale = clampZoom(target);
      if (scale === MIN_ZOOM) return FIT;
      const box = stage?.getBoundingClientRect();
      const d = around && box ? { x: around.x - (box.left + box.width / 2), y: around.y - (box.top + box.height / 2) } : { x: 0, y: 0 };
      return limit({ scale, x: zoomOffset(from.x, d.x, from.scale, scale), y: zoomOffset(from.y, d.y, from.scale, scale) });
    });
    // limit reads refs only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage]);

  function limit(next: View): View {
    const box = stage?.getBoundingClientRect(); const img = imageRef.current;
    if (!box || !img) return next;
    return { scale: next.scale, x: clampOffset(next.x, img.offsetWidth, box.width, next.scale), y: clampOffset(next.y, img.offsetHeight, box.height, next.scale) };
  }

  // The wheel listener must not be passive, or the page scrolls behind the viewer.
  useEffect(() => {
    if (!stage) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const factor = Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0025));
      setView((from) => {
        const scale = clampZoom(from.scale * factor);
        if (scale === MIN_ZOOM) return FIT;
        const box = stage.getBoundingClientRect(); const img = imageRef.current;
        const dx = event.clientX - (box.left + box.width / 2); const dy = event.clientY - (box.top + box.height / 2);
        const next = { scale, x: zoomOffset(from.x, dx, from.scale, scale), y: zoomOffset(from.y, dy, from.scale, scale) };
        return img ? { scale, x: clampOffset(next.x, img.offsetWidth, box.width, scale), y: clampOffset(next.y, img.offsetHeight, box.height, scale) } : next;
      });
    };
    stage.addEventListener("wheel", onWheel, { passive: false });
    return () => stage.removeEventListener("wheel", onWheel);
  }, [stage]);

  // Keyboard zoom works anywhere in the dialog.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "+" || event.key === "=") { event.preventDefault(); setView((v) => limit({ ...v, scale: clampZoom(v.scale * ZOOM_STEP) })); }
      else if (event.key === "-" || event.key === "_") { event.preventDefault(); setView((v) => (clampZoom(v.scale / ZOOM_STEP) === MIN_ZOOM ? FIT : limit({ ...v, scale: clampZoom(v.scale / ZOOM_STEP) }))); }
      else if (event.key === "0") { setView(FIT); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
    // limit reads refs only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stage]);

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    event.currentTarget.setPointerCapture(event.pointerId);
    pointers.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    const g = gesture.current;
    g.moved = false;
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      g.distance = Math.hypot(a.x - b.x, a.y - b.y); g.scale = view.scale;
    }
    setMoving(true);
  }
  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const previous = pointers.current.get(event.pointerId);
    if (!previous) return;
    const point = { x: event.clientX, y: event.clientY };
    pointers.current.set(event.pointerId, point);
    const g = gesture.current;
    if (pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      if (g.distance > 0) {
        g.moved = true;
        const scale = clampZoom(g.scale * (distance / g.distance));
        const centre = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        setView((from) => {
          if (scale === MIN_ZOOM) return FIT;
          const box = stage?.getBoundingClientRect();
          const d = box ? { x: centre.x - (box.left + box.width / 2), y: centre.y - (box.top + box.height / 2) } : { x: 0, y: 0 };
          return limit({ scale, x: zoomOffset(from.x, d.x, from.scale, scale), y: zoomOffset(from.y, d.y, from.scale, scale) });
        });
      }
      return;
    }
    const dx = point.x - previous.x; const dy = point.y - previous.y;
    if (Math.abs(dx) + Math.abs(dy) > 0) g.moved = g.moved || Math.hypot(point.x - g.tapX, point.y - g.tapY) > 6 || view.scale > 1;
    if (view.scale > 1) setView((from) => limit({ scale: from.scale, x: from.x + dx, y: from.y + dy }));
  }
  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    const wasTracked = pointers.current.delete(event.pointerId);
    if (pointers.current.size < 2) gesture.current.distance = 0;
    if (pointers.current.size === 0) setMoving(false);
    const g = gesture.current;
    if (!wasTracked || g.moved) { g.lastTap = 0; return; }
    // A tap that did not drag. Two taps close together toggle zoom around the tapped point.
    const now = event.timeStamp;
    if (now - g.lastTap < 320 && Math.hypot(event.clientX - g.tapX, event.clientY - g.tapY) < 30) {
      g.lastTap = 0;
      if (view.scale > 1) setView(FIT); else zoomTo(2.5, { x: event.clientX, y: event.clientY });
    } else { g.lastTap = now; g.tapX = event.clientX; g.tapY = event.clientY; }
  }

  const percent = Math.round(view.scale * 100);
  return (
    <>
      <div className="flex items-center justify-between gap-3 px-3 pt-[max(0.75rem,env(safe-area-inset-top))] pb-2 sm:px-5">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-white">{label}</p>
          {count && <p className="text-xs text-white/65">{count}</p>}
        </div>
        <div className="flex items-center gap-2">
          <button type="button" className={iconButton} onClick={() => zoomTo(view.scale / ZOOM_STEP)} disabled={view.scale <= MIN_ZOOM} aria-label={t("media.lb.zout")}><ZoomOut aria-hidden /></button>
          <button type="button" className={iconButton} onClick={() => zoomTo(view.scale * ZOOM_STEP)} disabled={view.scale >= MAX_ZOOM} aria-label={t("media.lb.zin")}><ZoomIn aria-hidden /></button>
          <button type="button" className={iconButton} onClick={() => setView(FIT)} disabled={view.scale === MIN_ZOOM} aria-label={t("media.lb.fit")}><Maximize2 aria-hidden /></button>
          <Dialog.Close className={iconButton} aria-label={t("media.lb.close")}><X aria-hidden /></Dialog.Close>
        </div>
      </div>

      <div ref={setStage} className="relative min-h-0 flex-1 touch-none select-none overflow-hidden" style={{ cursor: view.scale > 1 ? (moving ? "grabbing" : "grab") : "zoom-in" }}
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}>
        {state !== "error" && (
          // eslint-disable-next-line @next/next/no-img-element
          <img key={key} {...imageProps} ref={(element) => { imageRef.current = element; imageProps.ref(element); }} src={attempt ? `${item.src}?r=${attempt}` : item.src} alt={label} draggable={false}
            className="absolute inset-0 m-auto max-h-full max-w-full object-contain will-change-transform motion-reduce:transition-none"
            style={{ transform: `translate3d(${view.x}px, ${view.y}px, 0) scale(${view.scale})`, transition: moving ? "none" : "transform 180ms var(--ease-out)", opacity: state === "loaded" ? 1 : 0 }} />
        )}
        {state === "loading" && <div className="absolute inset-0 grid place-items-center" role="status" aria-live="polite"><p className="text-sm text-white/70">{t("media.loading")}</p></div>}
        {state === "error" && (
          <div className="absolute inset-0 grid place-items-center p-6 text-center" role="alert">
            <div><p className="text-sm text-white/80">{t("media.unavailable")}</p>
              <button type="button" className="mt-4 inline-flex min-h-11 items-center justify-center rounded-md border border-white/20 bg-white/5 px-5 text-sm font-semibold text-white hover:bg-white/10" onClick={() => setAttempt((n) => n + 1)}>{t("media.retry")}</button></div>
          </div>
        )}
        {onPrev && <button type="button" className={`${iconButton} absolute left-2 top-1/2 -translate-y-1/2 bg-night/70 sm:left-4`} onClick={onPrev} aria-label={t("media.lb.prev")}><ChevronLeft aria-hidden /></button>}
        {onNext && <button type="button" className={`${iconButton} absolute right-2 top-1/2 -translate-y-1/2 bg-night/70 sm:right-4`} onClick={onNext} aria-label={t("media.lb.next")}><ChevronRight aria-hidden /></button>}
      </div>

      <div className="px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 text-center text-xs text-white/65">
        <span className="hidden sm:inline">{t("media.lb.help")}</span>
        <span className="sr-only" role="status" aria-live="polite">{view.scale > 1 ? t("media.lb.zoom", { percent }) : ""}</span>
      </div>
    </>
  );
}
