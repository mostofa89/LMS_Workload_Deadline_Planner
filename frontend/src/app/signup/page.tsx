"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)
// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { BadgeCheck } from "lucide-react";
import { toast } from "sonner";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { authApi, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { AuthCta, AuthField, AuthShell, authStyles as a } from "@/components/features/auth/auth-shell";
import { SsoOptions } from "@/components/features/auth/sso-options";
import { useAuth } from "@/contexts/auth-context";
import { clearPendingSsoSignup, PROVIDER_NAMES, readPendingSsoSignup, type PendingSsoSignup } from "@/lib/sso-signup";

// ============================================================
// Sign-up (POST /api/v1/auth/signup). Students choose their institution (if it allows self
// sign-up) and enter its key, unless anyone may join. Parents/guardians use the code a student gave
// them, staff use a registration key from an administrator. Every account confirms its email before
// signing in, unless the site has that turned off.
//
// Sign up with Google or Apple (POST /api/v1/auth/signup/sso): after the provider verifies the person,
// they land here with the email fixed and no password to choose. The key or code is still required.
// ============================================================

const TYPES = [
  { value: "student", label: "Student", hint: "Your institution must allow student sign-up" },
  { value: "parent", label: "Parent / guardian", hint: "Needs the invite code a student created" },
  { value: "staff", label: "Staff", hint: "Needs a registration key from an administrator" },
] as const;
type AccountType = (typeof TYPES)[number]["value"];

export default function SignupPage() {
  const options = useQuery({ queryKey: ["signup-options"], queryFn: authApi.signupOptions });
  const [type, setType] = useState<AccountType>("student");
  const [form, setForm] = useState({ name: "", email: "", password: "", confirm: "", institution: "", code: "", role: "" });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const router = useRouter();
  const { completeSsoSignup } = useAuth();
  const demo = useQuery({ queryKey: ["demo-mode"], queryFn: authApi.demoMode, staleTime: Infinity });
  // A provider sign-in waiting to be finished (kept in this tab's sessionStorage by the callback page).
  const [sso, setSso] = useState<PendingSsoSignup | null>(null);
  useEffect(() => {
    const pending = readPendingSsoSignup();
    if (!pending) return;
    // sessionStorage only exists in the browser, so this can't be read during the server render.
    queueMicrotask(() => {
      setSso(pending);
      setForm((f) => ({ ...f, email: pending.email, name: f.name || pending.name }));
    });
  }, []);
  const leaveSso = () => {
    clearPendingSsoSignup();
    setSso(null);
    setForm((f) => ({ ...f, email: "" }));
    setError(null);
  };
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const institutions = (options.data?.institutions ?? []).filter((i) => (type === "student" ? i.students_open : true));

  const institution = form.institution || (institutions.length === 1 ? institutions[0].id : "");
  const needsCode = type !== "student" || (institutions.find((i) => i.id === institution)?.student_key_required ?? false);
  const confirmsEmail = options.data?.email_confirmation ?? true;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!options.data || options.isError) return setError("Registration options unavailable. Please retry.");
    if (form.name.trim().length < 2) return setError("Enter your full name.");
    if (!sso && form.password.length < 12) return setError("Use at least 12 characters for your password.");
    if (!sso && form.password !== form.confirm) return setError("The passwords don't match.");
    if (type === "student" && !institution) return setError("Choose your institution.");
    if (needsCode && !form.code.trim()) return setError(type === "staff" ? "Enter your registration key." : type === "student" ? "Enter your student signup key." : "Enter the invite code.");
    if (type === "staff" && !form.role) return setError("Choose the role assigned to your registration key.");
    setLoading(true);
    const common = {
      account_type: type,
      full_name: form.name.trim(),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      ...(type === "student" ? { institution_id: institution } : {}),
      ...(form.code.trim() && type !== "parent" ? { registration_key: form.code.trim() } : {}),
      ...(type === "staff" ? { role_key: form.role } : {}),
      ...(type === "student" ? { role_key: "student" } : {}),
      ...(type === "parent" ? { guardian_code: form.code.trim() } : {}),
    };
    try {
      if (sso) {
        // The provider already verified the email: the account is created and signed in at once.
        const status = await completeSsoSignup({ ...common, signup_token: sso.token });
        router.replace(status === "authenticated" ? "/login" : "/two-factor"); // /login forwards to the dashboard
        return;
      }
      const email = form.email.trim().toLowerCase();
      await authApi.signup({ ...common, email, password: form.password });
      if (confirmsEmail) {
        router.push(`/verify-email?email=${encodeURIComponent(email)}`); // enter the emailed code there
      } else {
        toast.success("Your account is ready", { description: "Sign in with your email and password." });
        router.push("/login");
      }
    } catch (err) {
      setError(errorMessage(err, "Sign-up failed."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell
      title="Create your account"
      subtitle={sso ? "One more step: finish your account." : `${needsCode ? "Use your signup key" : "Enter your details"}${confirmsEmail ? ", then confirm your email." : "."}`}
      back={{ href: "/login", label: "Back to sign in" }}
      footer={[{ href: "/", label: "Home" }, { href: "/#faq", label: "Help" }, { href: "/login", label: "Sign in" }]}
    >
      <form onSubmit={submit} className={a.form} noValidate>
        {sso && (
          <div role="status" className={a.notice}>
            <p className="flex items-center gap-1.5 font-semibold">
              <BadgeCheck className="h-4 w-4 text-success" aria-hidden="true" /> Verified with {PROVIDER_NAMES[sso.provider] ?? "your provider"}
            </p>
            <p className={cn(a.rowNote, "mt-1")}>
              Signing up as <span className="font-medium text-foreground">{sso.email}</span>. No password needed.{" "}
              <button type="button" onClick={leaveSso} className={a.linkStrong}>Use email and password instead</button>
            </p>
          </div>
        )}
        {options.isError && (
          <p role="alert" className={a.notice}>Could not load registration options.{" "}
            <button type="button" className={a.linkStrong} onClick={() => void options.refetch()}>Retry</button>
          </p>
        )}
        <RadioGroup value={type} onValueChange={(v) => { setType(v as AccountType); setForm((f) => ({ ...f, code: "", role: "", institution: "" })); setError(null); }} className="grid gap-2" aria-label="Account type">
          {TYPES.map((t) => (
            <Label key={t.value} htmlFor={`t-${t.value}`} className={cn("flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors", type === t.value ? "border-foreground bg-foreground/5" : "border-border")}>
              <RadioGroupItem id={`t-${t.value}`} value={t.value} className="mt-0.5" />
              <span><span className="block text-sm font-medium">{t.label}</span><span className="text-[12px] font-normal text-muted-foreground">{t.hint}</span></span>
            </Label>
          ))}
        </RadioGroup>
        <AuthField id="r-name" label="Full name" value={form.name} onChange={set("name")} autoComplete="name" />
        <AuthField
          id="r-email" label="Email" type="email" value={form.email} onChange={set("email")} autoComplete="email"
          readOnly={!!sso} aria-describedby={sso ? "r-email-note" : undefined}
        />
        {sso && <p id="r-email-note" className={a.rowNote}>This is the address your provider verified, so it can&apos;t be changed here.</p>}
        {type === "student" ? (
          <>
            <div className={a.field}>
              <label htmlFor="r-inst" className={a.label}>Institution</label>
              <div className={a.control}>
                <select id="r-inst" value={institution} onChange={set("institution")} className={cn(a.input, a.inputPlain)}>
                  <option value="">{options.isLoading ? "Loading…" : institutions.length ? "Choose…" : "No institution allows student sign-up"}</option>
                  {institutions.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
                </select>
              </div>
            </div>
            <AuthField id="r-code" type="password" label={needsCode ? "Student signup key" : "Student signup key (optional)"} value={form.code} onChange={set("code")} autoComplete="off" className="font-mono" />
          </>
        ) : (
          <>
            {type === "staff" && (
              <div className={a.field}>
                <label htmlFor="r-role" className={a.label}>Role assigned to your registration key</label>
                <div className={a.control}>
                  <select id="r-role" value={form.role} onChange={set("role")} className={cn(a.input, a.inputPlain)}>
                    <option value="">Choose a role…</option>
                    {(options.data?.staff_roles ?? []).map((role) => <option key={role} value={role}>{role.replaceAll("_", " ")}</option>)}
                  </select>
                </div>
              </div>
            )}
            <AuthField
              id="r-code" type="password" label={type === "staff" ? "Role-based registration key" : "Invite code from the student"}
              value={form.code} onChange={set("code")} autoComplete="off" className="font-mono"
            />
          </>
        )}
        {!sso && (
          <>
            <AuthField id="r-pw" label="Password (at least 12 characters)" type="password" value={form.password} onChange={set("password")} autoComplete="new-password" />
            <AuthField id="r-pw2" label="Confirm password" type="password" value={form.confirm} onChange={set("confirm")} autoComplete="new-password" />
          </>
        )}
        {error && <p role="alert" className={a.fieldError}>{error}</p>}
        <AuthCta busy={loading}>Create account</AuthCta>
      </form>
      {!sso && <SsoOptions demoMode={!!demo.data?.enabled} mode="signup" />}
      <p className={a.switch}>Already have an account? <Link href="/login">Sign in</Link></p>
    </AuthShell>
  );
}
