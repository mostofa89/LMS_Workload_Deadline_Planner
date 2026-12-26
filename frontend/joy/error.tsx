"use client";

import { useEffect } from "react";
import { StatusPage } from "./(account)/_components/status-page";

/** Shown when a page crashes in the browser. */
export default function ErrorPage({ error }: { error: unknown }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return <StatusPage code={500} />;
}
