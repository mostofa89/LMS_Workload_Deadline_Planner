"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, KeyRound, Loader2, Mail, ShieldCheck, Smartphone } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { useAuth } from "@/contexts/auth-context";
import { authApi, errorMessage } from "@/lib/api";
import { roleDefinition } from "@/lib/constants";
import { SixDigitCode } from "@/components/common/six-digit-code";

type Method = "totp" | "email" | "recovery_code";

// Second sign-in step. Codes are checked by the server (TOTP, an emailed one-time code, or a
// recovery code); there is no "any code works" mode anywhere.
export default function TwoFactorPage() {
  const router = useRouter();
  const { pendingMfa, verify2FA, completeEnrollment } = useAuth();
  const [method, setMethod] = useState<Method>(() =>
    pendingMfa && !pendingMfa.methods.includes("totp") && pendingMfa.methods.includes("email") ? "email" : "totp");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [enroll, setEnroll] = useState<{ secret: string; uri: string } | null>(null);
  const [recovery, setRecovery] = useState<string[] | null>(null);

  useEffect(() => {
    if (!pendingMfa) {
      router.replace("/login");
      return;
    }
    if (pendingMfa.enrollment) {
      authApi.enrollStart(pendingMfa.token)
        .then((r) => setEnroll({ secret: r.secret, uri: r.otpauth_uri }))
        .catch((e) => setError(errorMessage(e)));
    }
  }, [pendingMfa, router]);

  if (!pendingMfa) return null;

  const sendEmail = async () => {
    setError(null);
    try {
      await authApi.sendCode(pendingMfa.token);
      setMethod("email");
      toast.success("Code sent", { description: "Check your email. The code expires in 10 minutes." });
    } catch (e) {
      setError(errorMessage(e, "Couldn't send a code."));
    }
  };

  const confirm = async () => {
    setLoading(true);
    setError(null);
    try {
      if (pendingMfa.enrollment) {
        setRecovery(await completeEnrollment(code));
        return;
      }
      const user = await verify2FA(code, method);
      router.push(roleDefinition(user.role).homeRoute);
    } catch (e) {
      setError(errorMessage(e, "That code didn't work."));
      setCode("");
    } finally {
      setLoading(false);
    }
  };

  if (recovery) {
    return (
      <Shell onBack={() => router.push("/login")}>
        <h1 className="mt-4 text-xl font-bold tracking-tight text-foreground">Save your recovery codes</h1>
        <p className="mt-1 text-sm text-muted-foreground">Each code works once if you lose your authenticator. They won&apos;t be shown again.</p>
        <ul className="mt-5 grid grid-cols-2 gap-2 font-mono text-sm">
          {recovery.map((c) => <li key={c} className="rounded bg-muted/50 px-2 py-1.5">{c}</li>)}
        </ul>
        <Button className="mt-6 h-10 w-full bg-brand" onClick={() => router.push("/login")}>I&apos;ve saved them, continue</Button>
      </Shell>
    );
  }

  const otp = method !== "recovery_code";
  return (
    <Shell onBack={() => router.push("/login")}>
      <h1 className="mt-4 text-xl font-bold tracking-tight text-foreground">
        {pendingMfa.enrollment ? "Set up two-step verification" : "Two-step verification"}
      </h1>
      {pendingMfa.enrollment ? (
        <div className="mt-2 space-y-2 text-left text-sm text-muted-foreground">
          <p>Your role requires an authenticator app. Add this key to the app, then enter the 6-digit code it shows.</p>
          {enroll ? (
            <p className="break-all rounded-lg bg-muted/50 p-3 font-mono text-xs text-foreground" aria-label="Authenticator key">{enroll.secret}</p>
          ) : (
            <Loader2 className="h-4 w-4 animate-spin" />
          )}
        </div>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">
          {method === "totp" && "Enter the 6-digit code from your authenticator app."}
          {method === "email" && `Enter the code we emailed to ${pendingMfa.email.replace(/^(.{2}).*(@.*)$/, "$1•••$2")}.`}
          {method === "recovery_code" && "Enter one of your recovery codes."}
        </p>
      )}

      <div className="mt-6 flex justify-center">
        {otp ? (
          <SixDigitCode value={code} onChange={setCode} label="Verification code" />
        ) : (
          <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="xxxx-xxxx" className="h-10 text-center font-mono" aria-label="Recovery code" />
        )}
      </div>
      {error && <p role="alert" className="mt-3 text-xs text-danger">{error}</p>}

      <Button onClick={confirm} disabled={loading || (otp ? code.length !== 6 : code.length < 6)} className="mt-6 h-10 w-full rounded-lg bg-brand text-sm font-semibold hover:bg-brand/90">
        {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Confirm and continue"}
      </Button>

      {!pendingMfa.enrollment && (
        <div className="mt-5 flex flex-wrap items-center justify-center gap-3 text-xs">
          {pendingMfa.methods.includes("totp") && method !== "totp" && (
            <button className="inline-flex items-center gap-1 font-medium text-brand hover:underline" onClick={() => { setMethod("totp"); setCode(""); }}>
              <Smartphone className="h-3.5 w-3.5" /> Use authenticator
            </button>
          )}
          {pendingMfa.methods.includes("email") && (
            <button className="inline-flex items-center gap-1 font-medium text-brand hover:underline" onClick={() => void sendEmail()}>
              <Mail className="h-3.5 w-3.5" /> {method === "email" ? "Send a new code" : "Email me a code"}
            </button>
          )}
          {pendingMfa.methods.includes("recovery_code") && method !== "recovery_code" && (
            <button className="inline-flex items-center gap-1 font-medium text-brand hover:underline" onClick={() => { setMethod("recovery_code"); setCode(""); }}>
              <KeyRound className="h-3.5 w-3.5" /> Use a recovery code
            </button>
          )}
        </div>
      )}
    </Shell>
  );
}

function Shell({ children, onBack }: { children: React.ReactNode; onBack: () => void }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4">
      <div className="w-full max-w-md">
        <button onClick={onBack} className="mb-6 inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to sign in
        </button>
        <div className="rounded-2xl border border-border/70 bg-card p-8 text-center shadow-card">
          <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-soft text-brand">
            <ShieldCheck className="h-7 w-7" />
          </span>
          {children}
        </div>
      </div>
    </div>
  );
}
