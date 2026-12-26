"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { KeyRound, LogOut, MonitorSmartphone, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { authApi, errorMessage } from "@/lib/api";
import { PasskeysCard } from "./passkeys-card";

// ============================================================
// Settings — security: password, two-step verification (TOTP + recovery codes), passkeys and the list of
// signed-in sessions. Everything here is live (/api/v1/auth/*).
// ============================================================

export function SecurityTab() {
  const qc = useQueryClient();
  const sessionsQ = useQuery({ queryKey: ["sessions"], queryFn: authApi.sessions });
  const mfaQ = useQuery({ queryKey: ["mfa"], queryFn: authApi.mfaStatus });
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [enroll, setEnroll] = useState<{ secret: string } | null>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);

  const changePw = useMutation({
    mutationFn: () => authApi.changePassword(current, next),
    onSuccess: (r) => { toast.success("Password changed", { description: r.message }); setCurrent(""); setNext(""); },
    onError: (e) => toast.error("Couldn't change the password", { description: errorMessage(e) }),
  });
  const startTotp = useMutation({
    mutationFn: authApi.totpStart,
    onSuccess: (r) => setEnroll({ secret: r.secret }),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const confirmTotp = useMutation({
    mutationFn: () => authApi.totpConfirm(code.replace(/\s/g, "")),
    onSuccess: (r) => { setCodes(r.recovery_codes); setEnroll(null); setCode(""); void qc.invalidateQueries({ queryKey: ["mfa"] }); },
    onError: (e) => toast.error("That code didn't work", { description: errorMessage(e) }),
  });
  const others = (sessionsQ.data ?? []).filter((s) => !s.current);
  const revokeOthers = useMutation({ // /auth/logout-all would end this session too
    mutationFn: () => Promise.all(others.map((s) => authApi.revokeSession(s.id))),
    onSuccess: () => { toast.success("Signed out everywhere else"); void qc.invalidateQueries({ queryKey: ["sessions"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const revoke = useMutation({
    mutationFn: authApi.revokeSession,
    onSuccess: () => { toast.success("Session signed out"); void qc.invalidateQueries({ queryKey: ["sessions"] }); },
    onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="shadow-card">
        <CardHeader className="pb-3"><CardTitle className="flex items-center gap-2 text-sm text-foreground"><KeyRound className="h-4 w-4 text-brand" /> Password</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="pw-current" className="text-xs">Current password</Label>
            <Input id="pw-current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} className="bg-card" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="pw-new" className="text-xs">New password (at least 12 characters)</Label>
            <Input id="pw-new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} className="bg-card" />
          </div>
          <Button size="sm" className="bg-brand text-xs text-white" disabled={!current || next.length < 12 || changePw.isPending} onClick={() => changePw.mutate()}>
            {changePw.isPending ? "Saving…" : "Change password"}
          </Button>
          <p className="text-[11px] text-muted-foreground">Changing your password signs out your other sessions.</p>
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-3"><CardTitle className="flex items-center gap-2 text-sm text-foreground"><ShieldCheck className="h-4 w-4 text-brand" /> Two-step verification</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-xs">
          {mfaQ.isLoading && <Skeleton className="h-16 w-full" />}
          {mfaQ.isError && <p className="text-danger">{errorMessage(mfaQ.error)}</p>}
          {mfaQ.data && (
            <>
              <p>
                Authenticator app: <strong>{mfaQ.data.totp_enabled ? "on" : "off"}</strong>
                {mfaQ.data.required_for_role ? " · required for your role" : ""}
                {mfaQ.data.totp_enabled ? ` · ${mfaQ.data.recovery_codes_remaining} recovery codes left` : ""}
              </p>
              {!mfaQ.data.totp_enabled && !enroll && (
                <Button size="sm" variant="outline" className="bg-card text-xs" disabled={startTotp.isPending} onClick={() => startTotp.mutate()}>Set up an authenticator app</Button>
              )}
              {enroll && (
                <div className="space-y-2">
                  <p>Add this key to your authenticator app, then enter the 6-digit code it shows.</p>
                  <p className="break-all rounded bg-muted/50 p-2 font-mono text-[11px]">{enroll.secret}</p>
                  <div className="flex gap-2">
                    <Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="123456" inputMode="numeric" className="w-32 bg-card" aria-label="Authenticator code" />
                    <Button size="sm" className="bg-brand text-xs text-white" disabled={code.length < 6 || confirmTotp.isPending} onClick={() => confirmTotp.mutate()}>Turn on</Button>
                  </div>
                </div>
              )}
              {codes && (
                <div role="status" className="rounded-lg border border-brand/40 bg-brand-soft p-3">
                  <p className="font-medium">Recovery codes (shown once; store them safely):</p>
                  <ul className="mt-2 grid grid-cols-2 gap-1 font-mono">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <PasskeysCard />

      <Card className="shadow-card lg:col-span-2">
        <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2 text-sm text-foreground"><MonitorSmartphone className="h-4 w-4 text-brand" /> Signed-in sessions</CardTitle>
          <Button size="sm" variant="outline" className="h-8 gap-1.5 bg-card text-xs"
            disabled={others.length === 0 || revokeOthers.isPending} onClick={() => revokeOthers.mutate()}>
            <LogOut className="h-3.5 w-3.5" /> Sign out everywhere else
          </Button>
        </CardHeader>
        <CardContent>
          {sessionsQ.isLoading && <Skeleton className="h-20 w-full" />}
          {sessionsQ.isError && <p className="text-xs text-danger">{errorMessage(sessionsQ.error)}</p>}
          <ul className="divide-y divide-border/60 text-xs">
            {(sessionsQ.data ?? []).map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-3 py-2">
                <span className="min-w-0">
                  <span className="block truncate font-medium">{s.user_agent ?? "Unknown device"}{s.current ? " · this device" : ""}</span>
                  <span className="text-[11px] text-muted-foreground">
                    {s.ip ?? "unknown IP"} · signed in {new Date(s.created_at).toLocaleString()} · {s.auth_method}{s.mfa_verified ? " + 2-step" : ""}
                  </span>
                </span>
                {!s.current && (
                  <Button size="sm" variant="ghost" className="h-7 text-[11px] text-danger" disabled={revoke.isPending} onClick={() => revoke.mutate(s.id)}>Sign out</Button>
                )}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
