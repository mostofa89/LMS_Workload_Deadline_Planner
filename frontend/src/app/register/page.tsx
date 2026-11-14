"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)
// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, BadgeCheck, CheckCircle2, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { authApi, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { BrandPanel } from "@/components/features/auth/brand-panel";
import { SsoOptions } from "@/components/features/auth/sso-options";
import { useAuth } from "@/contexts/auth-context";
import { clearPendingSsoSignup, PROVIDER_NAMES, readPendingSsoSignup, type PendingSsoSignup } from "@/lib/sso-signup";

// ============================================================
// Sign-up (POST /api/v1/auth/signup). Students choose their institution (if it allows self
// sign-up), parents/guardians use the code a student gave them, staff use a registration key
// from an administrator. Every account confirms its email before signing in.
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

export default function RegisterPage() {
  const options = useQuery({ queryKey: ["signup-options"], queryFn: authApi.signupOptions });
  const [type, setType] = useState<AccountType>("student");
  const [form, setForm] = useState({ name: "", email: "", password: "", confirm: "", institution: "", code: "", role: "" });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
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

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (form.name.trim().length < 2) return setError("Enter your full name.");
    if (!sso && form.password.length < 12) return setError("Use at least 12 characters for your password.");
    if (!sso && form.password !== form.confirm) return setError("The passwords don't match.");
    if (type === "student" && !form.institution) return setError("Choose your institution.");
    if (!form.code.trim()) return setError(type === "staff" ? "Enter your registration key." : type === "student" ? "Enter your student signup key." : "Enter the invite code.");
    if (type === "staff" && !form.role) return setError("Choose the role assigned to your registration key.");
    setLoading(true);
    const common = {
      account_type: type,
      full_name: form.name.trim(),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      ...(type === "student" ? { institution_id: form.institution } : {}),
      ...(type === "staff" || type === "student" ? { registration_key: form.code.trim() } : {}),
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
      const r = await authApi.signup({ ...common, email: form.email.trim().toLowerCase(), password: form.password });
      setDone(r.message);
    } catch (err) {
      setError(errorMessage(err, "Sign-up failed."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen bg-background">
      <BrandPanel />
      <div className="flex flex-1 flex-col items-center justify-center px-6 py-10 sm:px-10">
      <div className="w-full max-w-md">
        <Link href="/login" className="mb-6 inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to sign in
        </Link>
        <div className="rounded-2xl border border-border/70 bg-card p-7 shadow-card">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-foreground">Create your account</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {sso ? "One more step: enter your signup key or invite code." : "Use your role-specific signup key, then verify your email."}
            </p>
          </div>

          {done ? (
            <div role="status" className="mt-6 space-y-3 text-sm">
              <p className="flex items-center gap-2 font-medium text-success"><CheckCircle2 className="h-4 w-4" /> Check your inbox</p>
              <p className="text-muted-foreground">{done} The email has a 6-digit confirmation code.</p>
              <Button asChild className="w-full bg-brand text-white">
                <Link href={`/verify-email?email=${encodeURIComponent(form.email.trim().toLowerCase())}`}>Enter the confirmation code</Link>
              </Button>
              <Button asChild variant="outline" className="w-full"><Link href="/login">Go to sign in</Link></Button>
            </div>
          ) : (
            <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
              {sso && (
                <div role="status" className="rounded-lg border border-success/30 bg-success-soft px-3 py-2.5 text-xs text-foreground/80">
                  <p className="flex items-center gap-1.5 font-semibold text-success">
                    <BadgeCheck className="h-4 w-4" /> Verified with {PROVIDER_NAMES[sso.provider] ?? "your provider"}
                  </p>
                  <p className="mt-1">
                    Signing up as <span className="font-medium text-foreground">{sso.email}</span>. No password needed.{" "}
                    <button type="button" onClick={leaveSso} className="font-medium text-brand underline-offset-2 hover:underline">
                      Use email and password instead
                    </button>
                  </p>
                </div>
              )}
              <RadioGroup value={type} onValueChange={(v) => { setType(v as AccountType); setError(null); }} className="grid gap-2">
                {TYPES.map((t) => (
                  <Label key={t.value} htmlFor={`t-${t.value}`} className={cn("flex cursor-pointer items-start gap-3 rounded-lg border p-3", type === t.value ? "border-brand bg-brand-soft/50" : "border-border/70")}>
                    <RadioGroupItem id={`t-${t.value}`} value={t.value} className="mt-0.5" />
                    <span><span className="block text-sm font-medium">{t.label}</span><span className="text-[11px] font-normal text-muted-foreground">{t.hint}</span></span>
                  </Label>
                ))}
              </RadioGroup>
              <div className="space-y-1.5">
                <Label htmlFor="r-name" className="text-xs">Full name</Label>
                <Input id="r-name" value={form.name} onChange={set("name")} autoComplete="name" className="bg-card" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="r-email" className="text-xs">Email</Label>
                <Input
                  id="r-email" type="email" value={form.email} onChange={set("email")} autoComplete="email"
                  readOnly={!!sso} aria-describedby={sso ? "r-email-note" : undefined}
                  className={cn("bg-card", sso && "cursor-not-allowed bg-muted text-muted-foreground")}
                />
                {sso && <p id="r-email-note" className="text-[11px] text-muted-foreground">This is the address your provider verified, so it can&apos;t be changed here.</p>}
              </div>
              {type === "student" ? (
                <>
                <div className="space-y-1.5">
                  <Label htmlFor="r-inst" className="text-xs">Institution</Label>
                  <select id="r-inst" value={form.institution} onChange={set("institution")} className="h-9 w-full rounded-md border border-border bg-card px-2 text-sm">
                    <option value="">{options.isLoading ? "Loading…" : institutions.length ? "Choose…" : "No institution allows student sign-up"}</option>
                    {institutions.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="r-code" className="text-xs">Student signup key</Label>
                  <Input id="r-code" value={form.code} onChange={set("code")} autoComplete="off" className="bg-card font-mono" />
                </div>
                </>
              ) : (
                <>
                  {type === "staff" && (
                    <div className="space-y-1.5">
                      <Label htmlFor="r-role" className="text-xs">Role assigned to your registration key</Label>
                      <select id="r-role" value={form.role} onChange={set("role")} className="h-9 w-full rounded-md border border-border bg-card px-2 text-sm">
                        <option value="">Choose a role…</option>
                        {(options.data?.staff_roles ?? []).map((role) => <option key={role} value={role}>{role.replaceAll("_", " ")}</option>)}
                      </select>
                    </div>
                  )}
                  <div className="space-y-1.5">
                    <Label htmlFor="r-code" className="text-xs">{type === "staff" ? "Role-based registration key" : "Invite code from the student"}</Label>
                    <Input id="r-code" value={form.code} onChange={set("code")} autoComplete="off" className="bg-card font-mono" />
                  </div>
                </>
              )}
              {!sso && (
                <>
              <div className="space-y-1.5">
                <Label htmlFor="r-pw" className="text-xs">Password (at least 12 characters)</Label>
                <Input id="r-pw" type="password" value={form.password} onChange={set("password")} autoComplete="new-password" className="bg-card" />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="r-pw2" className="text-xs">Confirm password</Label>
                <Input id="r-pw2" type="password" value={form.confirm} onChange={set("confirm")} autoComplete="new-password" className="bg-card" />
              </div>
                </>
              )}
              {error && <p role="alert" className="text-xs text-danger">{error}</p>}
              <Button type="submit" disabled={loading} className="h-10 w-full bg-brand text-sm font-semibold text-white">
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Create account"}
              </Button>
              {!sso && <SsoOptions demoMode={!!demo.data?.enabled} mode="signup" />}
            </form>
          )}
        </div>
      </div>
      </div>
    </div>
  );
}
