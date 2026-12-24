"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { motion } from "framer-motion";

/** Wraps a page's content so it fades and slides in on navigation. */
export function PageTransition({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }} className={className}>
      {children}
    </motion.div>
  );
}
