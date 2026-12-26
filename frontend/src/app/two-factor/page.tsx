"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound, Loader2, Mail, Smartphone } from "lucide-react";
import { AuthCta, AuthField, AuthShell, authStyles as a } from "@/components/features/auth/auth-shell";
import { cn } from "@/lib/utils";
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
  // without an app, the code is emailed straight away
  const [method, setMethod] = useState<Method>(() =>
    pendingMfa && !pendingMfa.methods.includes("totp") && pendingMfa.methods.includes("email") ? "email" : "totp");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [enroll, setEnroll] = useState<{ secret: string; uri: string } | null>(null);
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const enrolling = useRef(false); // signing in ends `pendingMfa`, but the recovery codes must still be shown
  const emailed = useRef(false);
  const settingUpApp = !!pendingMfa?.enrollment && method !== "email";

  useEffect(() => {
    if (!pendingMfa) {
      if (!enrolling.current) router.replace("/login");
      return;
    }
    if (settingUpApp) {
      authApi.enrollStart(pendingMfa.token)
        .then((r) => setEnroll({ secret: r.secret, uri: r.otpauth_uri }))
        .catch((e) => setError(errorMessage(e)));
    } else if (method === "email" && !emailed.current) {
      emailed.current = true;
      authApi.sendCode(pendingMfa.token).catch((e) => setError(errorMessage(e, "Couldn't send a code.")));
    }
  }, [pendingMfa, router, settingUpApp, method]);

  const back = { onClick: () => router.push("/login"), label: "Back to sign in" };

  if (recovery) {
    return (
      <AuthShell title="Save your recovery codes" subtitle="Each code works once if you lose your authenticator. They won't be shown again." back={back}>
        <ul className="grid grid-cols-2 gap-2 font-mono text-sm">
          {recovery.map((c) => <li key={c} className={a.notice}>{c}</li>)}
        </ul>
        <AuthCta type="button" onClick={() => router.push("/login")}>I&apos;ve saved them, continue</AuthCta>
      </AuthShell>
    );
  }

  if (!pendingMfa) return null;

  const sendEmail = async () => {
    setError(null);
    emailed.current = true;
    setMethod("email");
    setCode("");
    try {
      await authApi.sendCode(pendingMfa.token);
      toast.success("Code sent", { description: "Check your email. The code expires in 10 minutes." });
    } catch (e) {
      setError(errorMessage(e, "Couldn't send a code."));
    }
  };

  const confirm = async () => {
    setLoading(true);
    setError(null);
    try {
      if (settingUpApp) {
        enrolling.current = true;
        setRecovery(await completeEnrollment(code));
        return;
      }
      const user = await verify2FA(code, method);
      router.push(roleDefinition(user.role).homeRoute);
    } catch (e) {
      enrolling.current = false;
      setError(errorMessage(e, "That code didn't work."));
      setCode("");
    } finally {
      setLoading(false);
    }
  };

  const otp = method !== "recovery_code";
  const subtitle = settingUpApp
    ? "Add this key to your authenticator app, then enter the 6-digit code it shows."
    : method === "totp"
      ? "Enter the 6-digit code from your authenticator app."
      : method === "email"
        ? `Enter the code we emailed to ${pendingMfa.email.replace(/^(.{2}).*(@.*)$/, "$1•••$2")}.`
        : "Enter one of your recovery codes.";
  return (
    <AuthShell title={settingUpApp ? "Set up two-step verification" : "Two-step verification"} subtitle={subtitle} back={back}>
      {settingUpApp && (
        enroll ? (
          <p className={cn(a.notice, "break-all font-mono")} aria-label="Authenticator key">{enroll.secret}</p>
        ) : (
          <Loader2 className="h-4 w-4 animate-spin" aria-label="Loading" />
        )
      )}
      <form className={a.form} onSubmit={(e) => { e.preventDefault(); void confirm(); }} noValidate>
        {otp ? (
          <div className="flex justify-center"><SixDigitCode value={code} onChange={setCode} label="Verification code" /></div>
        ) : (
          <AuthField id="recovery" label="Recovery code" value={code} onChange={(e) => setCode(e.target.value)} placeholder="xxxx-xxxx" className="text-center font-mono" />
        )}
        {error && <p role="alert" className={a.fieldError}>{error}</p>}
        <AuthCta busy={loading} disabled={otp ? code.length !== 6 : code.length < 6}>Confirm and continue</AuthCta>
      </form>

      {(!pendingMfa.enrollment || pendingMfa.methods.length > 0) && (
        <div className="flex flex-wrap items-center justify-center gap-4">
          {(pendingMfa.enrollment || pendingMfa.methods.includes("totp")) && method !== "totp" && (
            <button type="button" className={a.linkStrong} onClick={() => { setMethod("totp"); setCode(""); setError(null); }}>
              <Smartphone className="mr-1 inline h-3.5 w-3.5" aria-hidden="true" /> {pendingMfa.enrollment ? "Set up an authenticator app instead" : "Use authenticator"}
            </button>
          )}
          {pendingMfa.methods.includes("email") && (
            <button type="button" className={a.linkStrong} onClick={() => void sendEmail()}>
              <Mail className="mr-1 inline h-3.5 w-3.5" aria-hidden="true" /> {method === "email" ? "Send a new code" : settingUpApp ? "Email me a code instead" : "Email me a code"}
            </button>
          )}
          {pendingMfa.methods.includes("recovery_code") && method !== "recovery_code" && (
            <button type="button" className={a.linkStrong} onClick={() => { setMethod("recovery_code"); setCode(""); }}>
              <KeyRound className="mr-1 inline h-3.5 w-3.5" aria-hidden="true" /> Use a recovery code
            </button>
          )}
        </div>
      )}
    </AuthShell>
  );
}
