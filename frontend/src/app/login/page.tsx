"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Loader2, Lock, Mail } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "@/contexts/auth-context";
import { ROLES, roleDefinition, roleLabel } from "@/lib/constants";
import { safeNextPath } from "@/lib/access";
import { authApi, errorMessage } from "@/lib/api";
import type { Role } from "@/types";
import { SsoOptions } from "@/components/features/auth/sso-options";
import { AuthCta, AuthDivider, AuthField, AuthShell, FingerprintIcon, authStyles as a } from "@/components/features/auth/auth-shell";
import { passkeyErrorMessage, passkeysSupported } from "@/lib/passkeys";
import { cn, isEmail } from "@/lib/utils";

// ============================================================
// Login — split screen (brand panel | form): passkey first, then password, then Google / Apple.
// Demo shortcut chips appear only when the server reports demo mode (development/test).
// ============================================================

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, loading: restoring, login, loginAsRole, loginWithPasskey } = useAuth();
  const demo = useQuery({ queryKey: ["demo-mode"], queryFn: authApi.demoMode, enabled: process.env.NEXT_PUBLIC_FULL_LMS === "true", staleTime: Infinity });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [passkeyBusy, setPasskeyBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});

  useEffect(() => {
    if (!restoring && user) router.replace(safeNextPath(params.get("next")) ?? roleDefinition(user.role).homeRoute);
  }, [restoring, user, router, params]);
  useEffect(() => {
    if (params.get("expired")) toast.info("Your session ended", { description: "Sign in again to continue." });
  }, [params]);

  const forgot = async () => {
    if (!isEmail(email)) {
      setErrors({ email: "Enter your email first, then choose “Forgot password?”." });
      return;
    }
    try {
      const r = await authApi.requestPasswordReset(email.trim().toLowerCase());
      toast.success("Check your inbox", { description: r.message });
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't send a reset link."));
    }
  };

  const validate = (): boolean => {
    const next: typeof errors = {};
    if (!isEmail(email)) next.email = "Enter a valid email address.";
    if (!password) next.password = "Enter your password.";
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    setLoading(true);
    try {
      const status = await login(email, password);
      if (status !== "authenticated") {
        router.push("/two-factor");
      }
    } catch (err) {
      const message = errorMessage(err, "Sign-in failed");
      toast.error("Sign-in failed", { description: message });
      setErrors({ password: message });
    } finally {
      setLoading(false);
    }
  };

  const quickRole = (role: Role) => {
    loginAsRole(role)
      .then(() => {
        toast.success(`Signed in as ${roleLabel(role)}`, {
          description: "Demo persona loaded — explore the full workspace.",
        });
      })
      .catch((e) => {
        toast.error("Could not sign in", { description: errorMessage(e) });
      });
  };

  const passkey = async () => {
    if (!passkeysSupported()) {
      toast.error("Passkeys aren't available here", { description: "This browser can't use passkeys. Sign in with your password." });
      return;
    }
    setPasskeyBusy(true);
    try {
      const status = await loginWithPasskey();
      if (status !== "authenticated") router.push("/two-factor");
    } catch (err) {
      const message = err instanceof DOMException ? passkeyErrorMessage(err) : errorMessage(err, "Passkey sign-in failed.");
      if (message) toast.error("Passkey sign-in didn't work", { description: message });
    } finally {
      setPasskeyBusy(false);
    }
  };

  return (
    <AuthShell
      title="Hello again!"
      subtitle="Sign in to carry on."
      footer={[{ href: "/", label: "Home" }, { href: "/#faq", label: "Help" }, { href: "/verify-email", label: "Confirm email" }]}
    >
      <div className={a.passkeySlot}>
        <button className={a.passkey} type="button" onClick={() => void passkey()} disabled={passkeyBusy}>
          {passkeyBusy ? <Loader2 className={cn(a.passkeyIcon, "animate-spin")} aria-hidden="true" /> : <FingerprintIcon className={a.passkeyIcon} />}
          <span className={a.passkeyLabel}>Unlock using a passkey</span>
          <span className={a.pill}>Most secure</span>
        </button>
      </div>

      <AuthDivider>Or use your password</AuthDivider>

      <form onSubmit={submit} className={a.form} noValidate>
        <AuthField
          id="email" label="Institutional email" icon={Mail} type="email" autoComplete="username"
          placeholder="name@institution.edu" value={email} onChange={(e) => setEmail(e.target.value)} error={errors.email}
        />
        <AuthField
          id="password" label="Password" icon={Lock} type="password" autoComplete="current-password"
          placeholder="Enter your password" value={password} onChange={(e) => setPassword(e.target.value)} error={errors.password}
        />
        <div className={a.row}>
          <Link className={a.rowNote} href="/verify-email">Have a confirmation code?</Link>
          <button type="button" className={a.linkStrong} onClick={() => void forgot()}>Forgot password?</button>
        </div>
        <AuthCta busy={loading}>Sign in</AuthCta>
      </form>

      <SsoOptions demoMode={!!demo.data?.enabled} />

      {demo.data?.enabled && (
        <div className={a.demo}>
          <p className={a.demoTitle}>Development demo: sign in as a seeded persona</p>
          <div className={a.chips}>
            {ROLES.filter((r) => demo.data?.roles.includes(r.role)).map((r) => (
              <button key={r.role} type="button" className={a.chip} onClick={() => quickRole(r.role)}>{r.label}</button>
            ))}
          </div>
        </div>
      )}

      <p className={a.switch}>New to WorkloadHub? <Link href="/register">Create an account</Link></p>
    </AuthShell>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginInner />
    </Suspense>
  );
}
