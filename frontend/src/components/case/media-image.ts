"use client";

import { useState } from "react";

export type LoadState = "loading" | "loaded" | "error";

/**
 * Tracks one image request. The key names the request (address plus a retry counter), so a retry or a new
 * address starts again without an effect. A cached image that finished before React attached is caught by
 * the ref check.
 */
export function useImageState(key: string) {
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const state: LoadState = failedKey === key ? "error" : loadedKey === key ? "loaded" : "loading";
  return {
    state,
    imageProps: {
      ref: (element: HTMLImageElement | null) => { if (element?.complete && element.naturalWidth > 0) setLoadedKey(key); },
      onLoad: () => setLoadedKey(key),
      onError: () => setFailedKey(key),
    },
  };
}
