"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Loader2, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api";

// ============================================================
// Pages the browser lands on after a provider's consent screen (?code=…&state=…).
// ============================================================

/**
 * Hands the returned `code` and `state` to `onCode` exactly once (an authorization code works once:
 * never send it twice). Returns the error to show, if the provider refused or `onCode` failed.
 */
export function useOAuthCallback(
  messages: { denied: string; missing: string; failed: string },
  onCode: (code: string, state: string) => Promise<void>,
): string | null {
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const code = params.get("code");
    const state = params.get("state");
    const denied = params.get("error");
    if (denied || !code || !state) {
      // Deferred so the message isn't set synchronously inside the effect body.
      queueMicrotask(() => setError(denied ? messages.denied : messages.missing));
      return;
    }
    onCode(code, state).catch((e) => setError(errorMessage(e, messages.failed)));
  }, [params, messages, onCode]);

  return error;
}

/** The card shown while a callback is being processed, or the error if it failed. */
export function CallbackStatus({
  error, className, errorTitle, backHref, backLabel, busyTitle, busyHint,
}: {
  error: string | null;
  className: string;
  errorTitle: string;
  backHref: string;
  backLabel: string;
  busyTitle: string;
  busyHint: string;
}) {
  return (
    <div className={className}>
      <div className="w-full max-w-sm rounded-2xl border border-border/70 bg-card p-8 text-center shadow-card">
        {error ? (
          <div role="alert">
            <span className="mx-auto flex h-11 w-11 items-center justify-center rounded-xl bg-danger-soft text-danger">
              <TriangleAlert className="h-5 w-5" />
            </span>
            <h1 className="mt-4 text-base font-semibold text-foreground">{errorTitle}</h1>
            <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{error}</p>
            <Button asChild className="mt-5 w-full bg-btn text-white hover:bg-btn-hover">
              <Link href={backHref}>{backLabel}</Link>
            </Button>
          </div>
        ) : (
          <div role="status">
            <Loader2 className="mx-auto h-6 w-6 animate-spin text-brand" />
            <h1 className="mt-4 text-base font-semibold text-foreground">{busyTitle}</h1>
            <p className="mt-1 text-xs text-muted-foreground">{busyHint}</p>
          </div>
        )}
      </div>
    </div>
  );
}
