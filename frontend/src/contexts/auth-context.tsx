"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import type { PermissionKey, Role, User } from "@/types";
import { getPasskey } from "@/lib/passkeys";
import { authApi, onSessionExpired, setAccessToken, type NavGroup, type LoginResult, type SsoSignupBody } from "@/lib/api-remote";
import { clearPendingSsoSignup, savePendingSsoSignup } from "@/lib/sso-signup";
import { roleDefinition } from "@/lib/constants";

// ============================================================
// Authentication context
// ------------------------------------------------------------
//   1. POST /auth/login → signed in, or an MFA step (mfa_token, kept in memory)
//   2. POST /auth/mfa/verify (or first-time enrolment) → access token
//   3. GET  /app/me → profile, effective permissions and the permission-driven nav
// The access token is kept in memory; on reload the session is restored from the
// HttpOnly refresh cookie. Nothing about the session is written to localStorage.
// ============================================================

interface PendingMfa { token: string; methods: string[]; enrollment: boolean; email: string }

interface AuthContextValue {
  user: User | null;
  permissions: Partial<Record<PermissionKey, boolean>>;
  nav: NavGroup[];
  loading: boolean;
  pendingMfa: PendingMfa | null;
  login: (email: string, password: string) => Promise<LoginResult["status"]>;
  verify2FA: (code: string, method?: "totp" | "email" | "recovery_code") => Promise<User>;
  completeEnrollment: (code: string) => Promise<string[]>;
  loginAsRole: (role: Role) => Promise<void>;
  /** Signs in with a passkey on this device (the browser shows its own passkey picker). */
  loginWithPasskey: () => Promise<LoginResult["status"]>;
  /** Completes a provider sign-in. "signup_required" means the identity is verified but has no account:
   *  the pending sign-up is stored for /register to finish. */
  loginWithSso: (provider: string, code: string, state?: string, nameHint?: string) => Promise<LoginResult["status"]>;
  /** Finishes sign-up for a Google/Apple identity (signup key or guardian code still required). */
  completeSsoSignup: (body: SsoSignupBody) => Promise<LoginResult["status"]>;
  refreshProfile: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [permissions, setPermissions] = useState<Partial<Record<PermissionKey, boolean>>>({});
  const [nav, setNav] = useState<NavGroup[]>([]);
  const [pendingMfa, setPendingMfa] = useState<PendingMfa | null>(null);
  const [loading, setLoading] = useState(true);

  const clear = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setPermissions({});
    setNav([]);
    qc.clear();
  }, [qc]);

  const loadMe = useCallback(async (): Promise<User> => {
    const me = await authApi.me();
    const u = me.user as unknown as User;
    setUser(u);
    setPermissions(me.permissions);
    // The API falls back to the student dashboard for exam controllers.
    const groups = u.role === "exam_controller" ? me.nav.map(group => ({
      ...group,
      items: group.items.filter(item => item.href !== "/dashboard"),
    })) : me.nav;
    const items: NavGroup["items"] = [];
    if (me.permissions["courses.access"] && u.role !== "parent") {
      items.push({ label: "Alerts", href: "/alerts", icon: "FileClock", permission: "courses.access" });
    }
    if (u.role !== "student" && u.role !== "parent") {
      items.push({ label: "Early warning", href: "/early-warning", icon: "ChartColumnBig", permission: "dashboard.access" });
    }
    setNav(items.length ? [...groups, { title: "Workload alerts", items }] : groups);
    return u;
  }, []);

  // Restore the session from the refresh cookie (if any).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (await authApi.restore()) await loadMe();
      } catch {
        if (!cancelled) clear();
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [loadMe, clear]);

  // A refresh that fails mid-session signs the user out.
  useEffect(() => onSessionExpired(() => {
    clear();
    router.replace("/login?expired=1");
  }), [clear, router]);

  const login = useCallback(async (email: string, password: string) => {
    const clean = email.trim().toLowerCase();
    const res = await authApi.login(clean, password);
    if (res.status === "authenticated") {
      await loadMe();
    } else {
      setPendingMfa({ token: res.mfaToken ?? "", methods: res.methods ?? [], enrollment: res.status === "mfa_enrollment_required", email: clean });
    }
    return res.status;
  }, [loadMe]);

  const verify2FA = useCallback(async (code: string, method?: "totp" | "email" | "recovery_code") => {
    if (!pendingMfa) throw new Error("Your sign-in step expired. Sign in again.");
    const m = method ?? (pendingMfa.methods.includes("totp") ? "totp" : "email");
    await authApi.verify2FA(pendingMfa.token, code.replace(/\s/g, ""), m);
    setPendingMfa(null);
    return loadMe();
  }, [pendingMfa, loadMe]);

  const completeEnrollment = useCallback(async (code: string) => {
    if (!pendingMfa) throw new Error("Your sign-in step expired. Sign in again.");
    const codes = await authApi.enrollConfirm(pendingMfa.token, code.replace(/\s/g, ""));
    setPendingMfa(null);
    await loadMe();
    return codes;
  }, [pendingMfa, loadMe]);

  const afterProviderLogin = useCallback(async (res: LoginResult) => {
    if (res.status === "authenticated") {
      await loadMe();
    } else if (res.status !== "signup_required") {
      setPendingMfa({ token: res.mfaToken ?? "", methods: res.methods ?? [], enrollment: res.status === "mfa_enrollment_required", email: res.email ?? "" });
    }
    return res.status;
  }, [loadMe]);

  const loginWithSso = useCallback(async (provider: string, code: string, state?: string, nameHint?: string) => {
    const res = await authApi.ssoCallback(provider, code, state);
    if (res.status === "signup_required" && res.signupToken && res.email) {
      savePendingSsoSignup({ provider, token: res.signupToken, email: res.email, name: res.fullName || nameHint || "" });
    }
    return afterProviderLogin(res);
  }, [afterProviderLogin]);

  const loginWithPasskey = useCallback(async () => {
    const { challenge_id, options } = await authApi.passkeyLoginOptions();
    const credential = await getPasskey(options);
    return afterProviderLogin(await authApi.passkeyLogin(challenge_id, credential));
  }, [afterProviderLogin]);

  const completeSsoSignup = useCallback(async (body: SsoSignupBody) => {
    const status = await afterProviderLogin(await authApi.signupSso(body));
    clearPendingSsoSignup();
    return status;
  }, [afterProviderLogin]);

  const loginAsRole = useCallback(async (role: Role) => {
    await authApi.demoToken(role);
    const u = await loadMe();
    router.push(roleDefinition(u.role).homeRoute);
  }, [loadMe, router]);

  const logout = useCallback(async () => {
    try { await authApi.logout(); } finally {
      clear();
      router.push("/login");
    }
  }, [clear, router]);

  const refreshProfile = useCallback(async () => { await loadMe(); }, [loadMe]);

  const value = useMemo(
    () => ({ user, permissions, nav, loading, pendingMfa, login, verify2FA, completeEnrollment, loginAsRole, loginWithPasskey, loginWithSso, completeSsoSignup, refreshProfile, logout }),
    [user, permissions, nav, loading, pendingMfa, login, verify2FA, completeEnrollment, loginAsRole, loginWithPasskey, loginWithSso, completeSsoSignup, refreshProfile, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
