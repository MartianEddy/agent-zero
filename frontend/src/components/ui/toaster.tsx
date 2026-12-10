"use client";

import { Toaster as Sonner } from "sonner";

export function Toaster() {
  return <Sonner position="bottom-right" toastOptions={{ classNames: { toast: "!rounded-xl !border !border-line !bg-surface !text-ink !shadow-raised !font-sans", description: "!text-muted" } }} />;
}
