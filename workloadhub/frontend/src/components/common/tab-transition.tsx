"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { AnimatePresence, motion } from "framer-motion";

/** Fades the active tab's content in when `tabKey` changes. */
export function TabTransition({ tabKey, children }: { tabKey: string; children: React.ReactNode }) {
  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={tabKey}
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -8 }}
        transition={{ duration: 0.22, ease: "easeOut" }}
        className="mt-4"
      >
        {children}
      </motion.div>
    </AnimatePresence>
  );
}
