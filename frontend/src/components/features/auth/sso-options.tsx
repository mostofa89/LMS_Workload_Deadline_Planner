"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Building2, FlaskConical, Loader2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authApi, errorMessage } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { isEmail } from "@/lib/utils";

// ============================================================
// Sign in / sign up with a provider (F1, F31).
// - Google and Apple are real OpenID Connect flows: the button asks the server for the provider's
//   consent URL (GET /auth/sso/{provider}/start) and sends the browser there; the provider returns to
//   /sso/callback/{provider}. Until the server has credentials they show as "Not set up".
// - Other institution providers are listed with their status only.
// - The Simulated provider is a development stand-in, clearly labelled, offered only in demo mode.
// ============================================================

function GoogleIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden="true">
      <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.77h3.57c2.08-1.92 3.27-4.74 3.27-8.1z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23z" />
      <path fill="#FBBC05" d="M5.84 14.1a6.6 6.6 0 0 1 0-4.2V7.06H2.18a11 11 0 0 0 0 9.88l3.66-2.84z" />
      <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1A11 11 0 0 0 2.18 7.06l3.66 2.84C6.71 7.3 9.14 5.38 12 5.38z" />
    </svg>
  );
}

function AppleIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4 fill-current" aria-hidden="true">
      <path d="M16.37 12.78c-.02-2.3 1.88-3.4 1.96-3.46-1.07-1.56-2.73-1.77-3.32-1.8-1.41-.14-2.76.83-3.48.83-.72 0-1.83-.81-3-.79-1.55.02-2.97.9-3.77 2.28-1.6 2.79-.41 6.91 1.16 9.18.76 1.1 1.67 2.34 2.87 2.3 1.15-.05 1.59-.75 2.98-.75 1.39 0 1.78.75 3 .72 1.24-.02 2.03-1.12 2.79-2.23.88-1.28 1.24-2.52 1.26-2.59-.03-.01-2.42-.93-2.45-3.69zM14.08 6.02c.63-.77 1.06-1.84.94-2.9-.91.04-2.01.61-2.67 1.37-.58.68-1.09 1.76-.96 2.8 1.02.08 2.06-.52 2.69-1.27z" />
    </svg>
  );
}

const SOCIAL = [
  { key: "google", name: "Google", Icon: GoogleIcon },
  { key: "apple", name: "Apple", Icon: AppleIcon },
] as const;

export function SsoOptions({ demoMode, mode = "signin" }: { demoMode: boolean; mode?: "signin" | "signup" }) {
  const router = useRouter();
  const { loginWithSso } = useAuth();
  const q = useQuery({ queryKey: ["sso-providers"], queryFn: authApi.ssoProviders, staleTime: 5 * 60_000 });
  const [simEmail, setSimEmail] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  if (!q.data) return null;

  const status = (key: string) => q.data.find((p) => p.key === key)?.status;
  const others = q.data.filter((p) => !["simulated", "google", "apple"].includes(p.key));
  const simulated = demoMode ? q.data.find((p) => p.key === "simulated") : undefined;
  const verb = mode === "signup" ? "Sign up" : "Continue";

  const startProvider = async (key: string, name: string) => {
    setBusy(key);
    try {
      const { url } = await authApi.ssoStart(key);
      window.location.assign(url); // off to the provider's consent screen
    } catch (err) {
      toast.error(`Couldn't start ${name} sign-in`, { description: errorMessage(err) });
      setBusy(null);
    }
  };

  const signInSimulated = async (e: React.FormEvent) => {
    e.preventDefault();
    const email = simEmail.trim().toLowerCase();
    if (!isEmail(email)) return toast.error("Enter the account email to simulate.");
    setBusy("simulated");
    try {
      const result = await loginWithSso("simulated", `sim-${email}|${email}`);
      if (result === "signup_required") router.push("/register");
      else if (result !== "authenticated") router.push("/two-factor");
      else toast.success("Signed in with Simulated SSO", { description: "Development stand-in — not an institutional login." });
    } catch (err) {
      toast.error("SSO sign-in failed", { description: errorMessage(err) });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="mt-6 space-y-3 border-t border-border/60 pt-5">
      <p className="text-xs font-medium text-muted-foreground">{mode === "signup" ? "Or sign up with" : "Or continue with"}</p>
      <div className="grid gap-2">
        {SOCIAL.map(({ key, name, Icon }) => {
          const ready = status(key) === "configured";
          return (
            <Button
              key={key}
              type="button"
              variant="outline"
              disabled={!ready || busy !== null}
              onClick={() => startProvider(key, name)}
              title={ready ? undefined : `${name} sign-in hasn't been set up by the administrator yet.`}
              className="h-10 w-full justify-center gap-2 bg-card text-sm font-medium"
            >
              {busy === key ? <Loader2 className="h-4 w-4 animate-spin" /> : <Icon />}
              {verb} with {name}
              {!ready && <Badge className="ml-1 bg-muted text-[9px] font-medium text-muted-foreground">Not set up</Badge>}
            </Button>
          );
        })}
      </div>
      {mode === "signup" && (
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          You&apos;ll still enter your signup key or invite code afterwards. Google or Apple only replaces the password and email check.
        </p>
      )}

      {mode === "signin" && others.length > 0 && (
        <>
          <p className="pt-1 text-xs font-medium text-muted-foreground">Institution sign-in</p>
          {others.map((p) => (
            <div key={p.key} className="flex items-center justify-between gap-2 rounded-lg border border-border/70 px-3 py-2">
              <span className="flex items-center gap-2 text-sm"><Building2 className="h-4 w-4 text-muted-foreground" /> {p.label}</span>
              <Badge className="bg-muted text-[10px] text-muted-foreground">{p.status === "not_configured" ? "Not configured" : p.status}</Badge>
            </div>
          ))}
        </>
      )}

      {simulated && (
        <form onSubmit={signInSimulated} className="space-y-2 rounded-lg border border-dashed border-warning/60 bg-warning-soft/40 p-3" aria-label="Simulated single sign-on">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-warning"><FlaskConical className="h-3.5 w-3.5" /> Simulated SSO — development only</p>
          <p className="text-[11px] text-muted-foreground">
            Tests the provider flow against a stand-in: an existing account signs in, a new email goes to sign-up. Unavailable in production.
          </p>
          <div className="flex gap-2">
            <Label htmlFor="sim-email" className="sr-only">Account email to simulate</Label>
            <Input id="sim-email" type="email" value={simEmail} onChange={(e) => setSimEmail(e.target.value)} placeholder="account@demo.example.edu" className="h-8 bg-card text-xs" />
            <Button type="submit" size="sm" variant="outline" className="h-8 bg-card text-[11px]" disabled={busy !== null}>{busy === "simulated" ? "Working…" : "Simulate"}</Button>
          </div>
        </form>
      )}
    </div>
  );
}
