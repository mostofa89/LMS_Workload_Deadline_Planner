"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useAuth } from "@/contexts/auth-context";
import { PROVIDER_NAMES } from "@/lib/sso-signup";
import { useOAuthCallback, CallbackStatus } from "@/components/common/oauth-callback";

// ============================================================
// Where Google and Apple send the browser back after their consent screen
// (/sso/callback/google?code=…&state=…). The code and state go to the server, which checks them
// against this browser's sign-in attempt. Outcomes: signed in, two-step verification, or — for a
// verified identity with no account yet — the sign-up form.
// ============================================================

function Callback() {
  const router = useRouter();
  const { provider } = useParams<{ provider: string }>();
  const params = useSearchParams();
  const { loginWithSso } = useAuth();
  const name = PROVIDER_NAMES[provider] ?? "the provider";

  const error = useOAuthCallback(
    {
      denied: `Sign-in with ${name} was cancelled.`,
      missing: `${name} didn't return a sign-in code. Start again.`,
      failed: `Sign-in with ${name} couldn't be completed.`,
    },
    async (code, state) => {
      const status = await loginWithSso(provider, code, state, params.get("name") ?? undefined);
      if (status === "signup_required") router.replace("/register");
      else if (status === "authenticated") router.replace("/login"); // forwards signed-in users to their dashboard
      else router.replace("/two-factor");
    },
  );

  return (
    <CallbackStatus
      error={error}
      className="flex min-h-screen items-center justify-center bg-background px-4"
      errorTitle="Sign-in didn't finish"
      backHref="/login"
      backLabel="Back to sign in"
      busyTitle={`Finishing sign-in with ${name}…`}
      busyHint="This only takes a moment."
    />
  );
}

export default function SsoCallbackPage() {
  return (
    <Suspense fallback={null}>
      <Callback />
    </Suspense>
  );
}
