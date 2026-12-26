"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { motion } from "framer-motion";

/** A div that fades and slides in once when it mounts. */
export function FadeIn({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, ease: "easeOut" }}
      className={className}
    >
      {children}
    </motion.div>
  );
}
