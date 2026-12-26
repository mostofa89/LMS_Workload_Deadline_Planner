"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { motion, useReducedMotion } from "framer-motion";
import { usePathname } from "next/navigation";

export function PageTransition({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const reducedMotion = useReducedMotion();
  const duration = reducedMotion ? 0.01 : 0.24;

  return (
    // No exit animation: Next.js already shows the new page inside the leaving element, so waiting for
    // it would mount every page twice and lose what was typed in between.
    <motion.div
      key={pathname}
      initial={{ opacity: 0, y: reducedMotion ? 0 : 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration, ease: "easeOut" }}
      className="min-w-0"
    >
      {children}
    </motion.div>
  );
}
