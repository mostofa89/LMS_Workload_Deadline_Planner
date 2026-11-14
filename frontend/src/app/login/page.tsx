"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowLeft, ArrowRight, CheckCircle2, Eye, EyeOff, Loader2, Lock, Mail } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { toast } from "sonner";
import { useAuth } from "@/contexts/auth-context";
import { ROLES, roleDefinition, roleLabel } from "@/lib/constants";
import { safeNextPath } from "@/lib/access";
import { authApi, errorMessage } from "@/lib/api";
import type { Role } from "@/types";
import { SsoOptions } from "@/components/features/auth/sso-options";
import { BrandPanel, LogoTile } from "@/components/features/auth/brand-panel";
import { isEmail } from "@/lib/utils";

// ============================================================
// Login — professional split-screen (branding | form)
// Demo shortcut chips appear only when the server reports demo mode (development/test).
// ============================================================

function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const { user, loading: restoring, login, loginAsRole } = useAuth();
  const demo = useQuery({ queryKey: ["demo-mode"], queryFn: authApi.demoMode, staleTime: Infinity });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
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

  return (
    <div className="flex min-h-screen bg-background">
      <BrandPanel />

      <div className="flex flex-1 flex-col items-center justify-center px-6 py-10 sm:px-10">
        <motion.div
          initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}
          className="w-full max-w-md"
        >
          <Link href="/" className="mb-6 inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to home
          </Link>
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <LogoTile />
            <div>
              <p className="text-lg font-bold tracking-tight text-foreground">WorkloadHub</p>
              <p className="text-[11px] text-muted-foreground">LMS Workload & Deadline Planner</p>
            </div>
          </div>

          <h2 className="text-2xl font-bold tracking-tight text-foreground">Sign in to your workspace</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Use your institutional credentials to continue.
          </p>

          <form onSubmit={submit} className="mt-7 space-y-4" noValidate>
            <div className="space-y-1.5">
              <Label htmlFor="email" className="text-xs font-medium">Institutional email</Label>
              <div className="relative">
                <Mail className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="email" type="email" placeholder="name@institution.edu" value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="h-10 rounded-lg bg-card pl-9 text-sm"
                  autoComplete="email"
                />
              </div>
              {errors.email && <p className="text-[11px] text-danger">{errors.email}</p>}
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label htmlFor="password" className="text-xs font-medium">Password</Label>
                <button type="button" className="text-xs font-medium text-brand hover:underline" onClick={() => void forgot()}>
                  Forgot password?
                </button>
              </div>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  id="password" type={showPassword ? "text" : "password"} placeholder="••••••••"
                  value={password} onChange={(e) => setPassword(e.target.value)}
                  className="h-10 rounded-lg bg-card pl-9 pr-10 text-sm"
                  autoComplete="current-password"
                />
                <button
                  type="button" onClick={() => setShowPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground/70"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              {errors.password && <p className="text-[11px] text-danger">{errors.password}</p>}
            </div>

            <Button type="submit" disabled={loading} className="h-10 w-full rounded-lg bg-brand text-sm font-semibold hover:bg-brand/90">
              {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <>Sign in <ArrowRight className="h-4 w-4" /></>}
            </Button>

          </form>
          <SsoOptions demoMode={!!demo.data?.enabled} />

          {demo.data?.enabled && (
          <div className="mt-7 rounded-xl border border-border/70 bg-card p-4 shadow-card">
            <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              <CheckCircle2 className="h-3.5 w-3.5 text-brand" /> Development demo: sign in as a seeded persona
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {ROLES.filter((r) => demo.data?.roles.includes(r.role)).map((r) => (
                <button
                  key={r.role}
                  onClick={() => quickRole(r.role)}
                  className="rounded-full border border-border bg-muted/50 px-2.5 py-1 text-[11px] font-medium text-foreground/70 transition-all hover:border-brand hover:bg-brand-soft hover:text-brand"
                >
                  {r.label}
                </button>
              ))}
            </div>
          </div>
          )}

          <p className="mt-6 text-center text-xs text-muted-foreground">
            New to the institution?{" "}
            <Link href="/register" className="font-medium text-brand hover:underline">Create an account</Link>
          </p>
        </motion.div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginInner />
    </Suspense>
  );
}
