"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Mail } from "lucide-react";
import { AuthCta, AuthField, AuthShell, authStyles as a } from "@/components/features/auth/auth-shell";
import { authApi, errorMessage } from "@/lib/api";

// ============================================================
// Forgotten password (/reset-password). Without a token: ask for the email with the link. With one
// (#token=… from that email): choose the new password, which signs you out on every device.
// The server answers the same way whether or not the account exists.
// ============================================================

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

// useSearchParams() needs a Suspense boundary so the route can be prerendered (Next.js 16).
export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetPasswordForm />
    </Suspense>
  );
}

function ResetPasswordForm() {
  const params = useSearchParams();
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => "");
  const token = new URLSearchParams(hash.slice(1)).get("token");
  const [email, setEmail] = useState(() => params.get("email") ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [changed, setChanged] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSent(null);
    if (!token && !email.trim()) return setError("Enter your email address.");
    if (token && password.length < 12) return setError("Use at least 12 characters for your password.");
    if (token && password !== confirm) return setError("The passwords don't match.");
    setLoading(true);
    try {
      if (token) {
        await authApi.confirmPasswordReset(token, password);
        setChanged(true);
      } else {
        setSent((await authApi.requestPasswordReset(email.trim().toLowerCase())).message);
      }
    } catch (err) {
      setError(errorMessage(err, token ? "This link is invalid or has expired." : "Couldn't send the reset link."));
    } finally {
      setLoading(false);
    }
  };

  const title = changed ? "Password changed" : token ? "Choose a new password" : "Forgot your password?";
  const subtitle = changed ? "Sign in with your new password."
    : token ? "You'll be signed out on all your devices." : "Enter your email and we'll send you a reset link.";

  return (
    <AuthShell title={title} subtitle={subtitle} back={{ href: "/login", label: "Back to sign in" }}>
      {changed ? (
        <div className={a.ctaSlot}><Link className={a.cta} href="/login">Continue to sign in</Link></div>
      ) : (
        <form onSubmit={submit} noValidate className={a.form}>
          {token ? (
            <>
              <AuthField id="p-new" label="New password (at least 12 characters)" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
              <AuthField id="p-confirm" label="Confirm new password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            </>
          ) : (
            <AuthField id="p-email" label="Institutional email" icon={Mail} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@institution.edu" />
          )}
          {error && <p role="alert" className={a.fieldError}>{error}</p>}
          {sent && <p role="status" className={a.notice}><CheckCircle2 className="mr-1.5 inline h-4 w-4 text-success" aria-hidden="true" />{sent}</p>}
          <AuthCta busy={loading}>{token ? "Change password" : "Send reset link"}</AuthCta>
          {token && (
            <div className={a.row}>
              <button type="button" className={a.linkStrong} onClick={() => { window.location.hash = ""; setError(null); }}>Request a new link</button>
            </div>
          )}
        </form>
      )}
    </AuthShell>
  );
}
