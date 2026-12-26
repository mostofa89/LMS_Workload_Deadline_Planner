"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Crown, ShieldAlert, ShieldCheck, UserCog, UserPlus, Users } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { api, errorMessage, type SuperAdminRow, type SuperOverview } from "@/lib/api";
import { PageTransition } from "@/components/common/page-transition";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { isEmail } from "@/lib/utils";

// ============================================================
// Super administrator console (/super-admin). What only a super administrator (admin.manage) can do:
// see and change who holds administrator access, check that privileged accounts use two-step sign-in,
// and review recent privileged changes. Everything a system administrator does is still on /admin.
// The server refuses these actions for anyone else, never lets you change your own access, and keeps
// at least one super administrator.
// ============================================================

const ROLE_LABEL = { admin: "System Administrator", superadmin: "Super Administrator" } as const;

export default function SuperAdminPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["super-overview"], queryFn: api.getSuperOverview });
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"admin" | "superadmin">("admin");
  const [removing, setRemoving] = useState<SuperAdminRow | null>(null);
  const set = (d: SuperOverview) => qc.setQueryData(["super-overview"], d);
  const grant = useMutation({
    mutationFn: () => api.grantAdmin(email.trim().toLowerCase(), role),
    onSuccess: (d) => { set(d); toast.success(`${ROLE_LABEL[role]} access granted`, { description: email }); setEmail(""); },
    onError: (e) => toast.error("Couldn't grant access", { description: errorMessage(e) }),
  });
  const revoke = useMutation({
    mutationFn: (a: SuperAdminRow) => api.revokeAdmin(a.userId, a.role),
    onSuccess: (d) => { set(d); toast.success("Administrator access removed"); },
    onError: (e) => toast.error("Couldn't remove access", { description: errorMessage(e) }),
    onSettled: () => setRemoving(null),
  });
  const k = q.data?.kpis;

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Super administrator"
        subtitle="Who holds administrator access, how it's protected, and what changed. Day-to-day administration is in the Admin console."
        actions={<Button asChild variant="outline" className="bg-card"><Link href="/admin"><UserCog className="h-4 w-4" /> Admin console</Link></Button>}
      />
      <RolePredictions role="admin" />

      {q.isError && <p role="alert" className="text-sm text-danger">{errorMessage(q.error)}</p>}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {!k ? <StatCardSkeletons count={4} /> : (
          <>
            <StatCard label="Super administrators" value={k.superadmins} icon={Crown} iconClassName="bg-purple-soft text-purple" />
            <StatCard label="System administrators" value={k.admins} icon={ShieldCheck} iconClassName="bg-brand-soft text-brand" />
            <StatCard label="Privileged accounts without 2FA" value={k.withoutMfa} icon={ShieldAlert} iconClassName={k.withoutMfa ? "bg-danger-soft text-danger" : "bg-success-soft text-success"} />
            <StatCard label="Privileged changes (7 days)" value={k.privilegedChanges7d} icon={Users} iconClassName="bg-info-soft text-info" />
          </>
        )}
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="admins-h" className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
          <h2 id="admins-h" className="text-sm font-semibold text-foreground">Administrators</h2>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Only super administrators can add or remove administrator access. You can&apos;t change your own.</p>
          <form onSubmit={(e) => { e.preventDefault(); if (!isEmail(email.trim())) return toast.error("Enter the person's account email."); grant.mutate(); }}
            className="mt-3 flex flex-col gap-2 sm:flex-row" aria-label="Grant administrator access">
            <Label htmlFor="adm-email" className="sr-only">Account email</Label>
            <Input id="adm-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="colleague@institution.edu" className="h-9 text-sm" />
            <Select value={role} onValueChange={(v) => setRole(v as "admin" | "superadmin")}>
              <SelectTrigger className="h-9 text-sm sm:w-56" aria-label="Role"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="admin">System Administrator</SelectItem>
                <SelectItem value="superadmin">Super Administrator</SelectItem>
              </SelectContent>
            </Select>
            <Button type="submit" size="sm" className="h-9 gap-1.5 bg-brand text-white hover:bg-brand/90" disabled={grant.isPending}><UserPlus className="h-3.5 w-3.5" /> Grant</Button>
          </form>
          {q.isLoading && <Skeleton className="mt-3 h-40 w-full" />}
          <ul className="mt-3 divide-y divide-border/60 rounded-lg border border-border/60">
            {(q.data?.administrators ?? []).map((a) => (
              <li key={`${a.userId}:${a.role}`} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
                <div className="min-w-0">
                  <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium text-foreground">
                    {a.name}{a.isYou && <span className="text-[11px] font-normal text-muted-foreground">(you)</span>}
                  </p>
                  <p className="truncate text-[11px] text-muted-foreground">{a.email} · last sign-in {a.lastLoginAt ? new Date(a.lastLoginAt).toLocaleDateString() : "never"}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  <Badge className={a.role === "superadmin" ? "bg-purple-soft text-purple" : "bg-brand-soft text-brand"}>{ROLE_LABEL[a.role]}</Badge>
                  <Badge className={a.mfa ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}>{a.mfa ? "2FA on" : "No 2FA"}</Badge>
                  {a.status !== "active" && <Badge className="bg-muted text-muted-foreground">{a.status}</Badge>}
                  {!a.isYou && <Button size="sm" variant="ghost" className="h-7 px-2 text-[11px] text-danger hover:text-danger" onClick={() => setRemoving(a)}>Remove</Button>}
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="priv-h" className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
          <h2 id="priv-h" className="text-sm font-semibold text-foreground">Recent privileged changes</h2>
          <p className="mt-0.5 text-[11px] text-muted-foreground">Access, configuration and security events from the last 7 days (sign-ins excluded).</p>
          {q.isLoading && <Skeleton className="mt-3 h-40 w-full" />}
          {q.data && q.data.recentChanges.length === 0 && <p className="mt-3 text-xs text-muted-foreground">No privileged changes this week.</p>}
          <ol className="mt-3 max-h-[28rem] space-y-2 overflow-y-auto scroll-slim">
            {(q.data?.recentChanges ?? []).map((e) => (
              <li key={e.id} className="rounded-lg border border-border/60 px-3 py-2">
                <p className="text-xs font-medium text-foreground">{e.summary || e.action}</p>
                <p className="text-[11px] text-muted-foreground">{e.actor} · {new Date(e.at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })} · <span className="font-mono">{e.action}</span></p>
              </li>
            ))}
          </ol>
          <Button asChild variant="link" size="sm" className="mt-1 h-auto px-0 text-xs"><Link href="/audit-log">Full audit log</Link></Button>
        </section>
      </div>

      <ConfirmDialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title={<>Remove {removing ? ROLE_LABEL[removing.role] : ""} access from {removing?.name}?</>}
        description="They keep any other roles. This is recorded in the audit log."
        pending={revoke.isPending}
        onConfirm={() => { if (removing) revoke.mutate(removing); }}
      >
        {revoke.isPending ? "Removing…" : "Remove access"}
      </ConfirmDialog>
    </PageTransition>
  );
}
