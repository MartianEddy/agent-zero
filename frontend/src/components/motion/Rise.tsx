"use client";

import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";

/**
 * A small lift-and-fade for content that appears after data loads (never for server-rendered
 * content, so nothing can stay hidden). With reduced motion it renders a plain element.
 */
export function Rise({ children, index = 0, className }: { children: ReactNode; index?: number; className?: string }) {
  const reduce = useReducedMotion();
  if (reduce) return <div className={className}>{children}</div>;
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: Math.min(index, 8) * 0.04, ease: [0.23, 1, 0.32, 1] }}
    >
      {children}
    </motion.div>
  );
}
