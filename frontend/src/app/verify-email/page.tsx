"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Mail, RefreshCw } from "lucide-react";
import { AuthCta, AuthField, AuthShell, authStyles as a } from "@/components/features/auth/auth-shell";
import { cn } from "@/lib/utils";
import { authApi, errorMessage } from "@/lib/api";
import { SixDigitCode } from "@/components/common/six-digit-code";

// ============================================================
// Email confirmation (/verify-email). The confirmation email carries a 6-digit code and a link.
// Default: enter your email and the code. Opening the link (#token=…) confirms with the token instead.
// The server allows five wrong tries per code, throttles guessing, and answers the same way for
// unknown emails and wrong codes.
// ============================================================

// useSearchParams() needs a Suspense boundary so the route can be prerendered (Next.js 16).
export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <VerifyEmailForm />
    </Suspense>
  );
}

function VerifyEmailForm() {
  const params = useSearchParams();
  const [token, setToken] = useState(() => params.get("token") || (typeof window !== "undefined" ? window.location.hash.replace(/^#token=/, "") : ""));
  const [mode, setMode] = useState<"code" | "link">(() => (token ? "link" : "code"));
  const [email, setEmail] = useState(() => params.get("email") ?? "");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [resending, setResending] = useState(false);

  const verify = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (mode === "code") {
      if (!email.trim()) return setError("Enter the email address you signed up with.");
      if (!/^\d{6}$/.test(code)) return setError("Enter the 6-digit code from the email.");
    }
    setLoading(true);
    try {
      const result = mode === "code"
        ? await authApi.verifyEmailCode(email.trim().toLowerCase(), code, newPassword)
        : await authApi.verifyEmail(token, newPassword);
      setStatus(result.message);
    } catch (err) {
      setError(errorMessage(err, mode === "code" ? "That code is wrong or has expired." : "This verification link is invalid or expired."));
      if (mode === "code") setCode("");
    } finally {
      setLoading(false);
    }
  };

  const resend = async () => {
    setError(null);
    if (!email.trim()) return setError("Enter your email address to get a new code.");
    setResending(true);
    try {
      const result = await authApi.resendEmailVerification(email.trim().toLowerCase());
      setNotice(result.message);
      setCode("");
    } catch (err) {
      setError(errorMessage(err, "Could not resend the verification email."));
    } finally {
      setResending(false);
    }
  };

  return (
    <AuthShell
      title="Confirm your email"
      subtitle="Enter the 6-digit code we emailed you, then sign in."
      back={{ href: "/login", label: "Back to sign in" }}
      footer={[{ href: "/", label: "Home" }, { href: "/#faq", label: "Help" }, { href: "/login", label: "Sign in" }]}
    >
      {status ? (
        <div role="status" className={a.form}>
          <p className={a.notice}><CheckCircle2 className="mr-1.5 inline h-4 w-4 text-success" aria-hidden="true" />{status}</p>
          <div className={a.ctaSlot}><Link className={a.cta} href="/login">Continue to sign in</Link></div>
        </div>
      ) : (
        <form onSubmit={verify} noValidate className={a.form}>
          {mode === "code" ? (
            <>
              <AuthField id="v-email" label="Email" icon={Mail} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@institution.edu" />
              <div className={a.field}>
                <label className={a.label} htmlFor="v-code">Confirmation code</label>
                <div className={a.control}>
                  <SixDigitCode id="v-code" value={code} onChange={(v) => setCode(v.replace(/\D/g, ""))} label="Confirmation code" autoFill />
                </div>
              </div>
            </>
          ) : (
            <AuthField id="token" label="Verification token" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Paste the token from your email link" />
          )}
          {!params.get("email") && ( // the sign-up page sends the email along: that person already chose a password
            <AuthField id="new-password" label="New password (only if you were invited)" type="password" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
          )}
          {error && <p role="alert" className={a.fieldError}>{error}</p>}
          {notice && !error && <p role="status" className={a.rowNote}>{notice}</p>}
          <AuthCta busy={loading} disabled={mode === "link" && !token}>Confirm email</AuthCta>
          <div className={a.row}>
            <button type="button" className={a.linkStrong} onClick={() => { setMode(mode === "code" ? "link" : "code"); setError(null); }}>
              {mode === "code" ? "Use the email link instead" : "Enter a 6-digit code instead"}
            </button>
            <button type="button" className={a.linkStrong} disabled={resending} onClick={() => void resend()}>
              <RefreshCw className={cn("mr-1 inline h-3.5 w-3.5", resending && "animate-spin")} aria-hidden="true" />
              {resending ? "Sending…" : "Send a new code"}
            </button>
          </div>
        </form>
      )}
    </AuthShell>
  );
}
