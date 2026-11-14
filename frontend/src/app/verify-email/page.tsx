"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Loader2, MailCheck, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
    <main className="flex min-h-screen items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-border/70 bg-card p-7 shadow-card">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-soft text-brand"><MailCheck className="h-5 w-5" /></span>
          <div>
            <h1 className="text-lg font-bold text-foreground">Verify your email</h1>
            <p className="text-xs text-muted-foreground">Enter the 6-digit code we emailed you, then sign in.</p>
          </div>
        </div>
        {status ? (
          <div role="status" className="mt-6 space-y-4 text-sm">
            <p className="flex items-center gap-2 text-success"><CheckCircle2 className="h-4 w-4" /> {status}</p>
            <Button asChild className="w-full bg-brand text-white"><Link href="/login">Continue to sign in</Link></Button>
          </div>
        ) : (
          <form onSubmit={verify} noValidate className="mt-6 space-y-4">
            {mode === "code" ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="v-email">Email</Label>
                  <Input id="v-email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@institution.edu" />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="v-code">Confirmation code</Label>
                  <SixDigitCode id="v-code" value={code} onChange={(v) => setCode(v.replace(/\D/g, ""))} label="Confirmation code" autoFill />
                </div>
              </>
            ) : (
              <div className="space-y-1.5">
                <Label htmlFor="token">Verification token</Label>
                <Input id="token" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Paste the token from your email link" />
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="new-password">New password (only if you were invited)</Label>
              <Input id="new-password" type="password" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
            </div>
            {error && <p role="alert" className="text-xs text-danger">{error}</p>}
            {notice && !error && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
            <Button type="submit" disabled={loading || (mode === "link" && !token)} className="w-full bg-brand text-white">
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Verify email"}
            </Button>
            <button type="button" className="w-full text-center text-xs font-medium text-brand hover:underline" onClick={() => { setMode(mode === "code" ? "link" : "code"); setError(null); }}>
              {mode === "code" ? "Use the link from the email instead" : "Enter a 6-digit code instead"}
            </button>
            <div className="border-t pt-4">
              <p className="text-xs text-muted-foreground">Didn&apos;t get it, or the code expired?</p>
              <Button type="button" variant="outline" className="mt-2 w-full gap-1.5" disabled={resending} onClick={() => void resend()}>
                <RefreshCw className={resending ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} /> {resending ? "Sending…" : "Send a new code"}
              </Button>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
