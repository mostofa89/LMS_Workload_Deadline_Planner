"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useEffect } from "react";
import { StatusPage } from "@/components/common/status-page";

/** Shown when a page crashes in the browser. */
export default function ErrorPage({ error }: { error: unknown }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return <StatusPage code={500} fullScreen />;
}
