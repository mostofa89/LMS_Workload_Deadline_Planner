"use client";

// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import { useDeferredValue, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { ROLES, PERMISSION_KEYS } from "@/lib/constants";
import { api, authApi, errorMessage, type UserRow } from "@/lib/api";
import type { Role } from "@/types";
import { StatusBadge, ROLE_TONES } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Eye, Info, KeyRound, ShieldCheck } from "lucide-react";

type DirectoryUser = UserRow & { permissions: string[]; mfaEnrolled: boolean };
import { initialsOf } from "@/components/features/instructor/instructor-shared";
import { SearchInput } from "@/components/common/search-input";

// ============================================================
// Support — user lookup directory (read-only + safe actions)
// "View permissions" is informational; nothing academic changes.
// ============================================================

export function UserLookup() {
  const [search, setSearch] = useState("");
  const [viewing, setViewing] = useState<DirectoryUser | null>(null);

  const q = useDeferredValue(search.trim());
  const lookup = useQuery({
    queryKey: ["support-lookup", q],
    queryFn: () => api.supportLookup(q) as Promise<DirectoryUser[]>,
    enabled: q.length >= 2,
  });
  const filtered = lookup.data ?? [];

  const roleDef = viewing ? ROLES.find((r) => r.role === viewing.role) : undefined;
  const permissions = viewing ? viewing.permissions : [];
  const label = (k: string) => PERMISSION_KEYS.find((x) => x.key === k)?.label ?? k;

  const reset = async (email: string) => {
    try {
      await authApi.requestPasswordReset(email);
      toast.success("Reset link requested", { description: `If ${email} can sign in with a password, they'll get an email.` });
    } catch (e) {
      toast.error(errorMessage(e, "Couldn't request a reset."));
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2 rounded-lg bg-info-soft/60 p-3">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-info" />
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          Read-only directory. Support agents can look up accounts and trigger identity actions
          (password reset) — academic records and enrollment data cannot be modified.
        </p>
      </div>

      <SearchInput value={search} onChange={setSearch} placeholder="Search by name or email (2+ characters)…" label="Search users" size="md" className="max-w-sm" />

      <div className="overflow-x-auto scroll-slim rounded-xl border border-border/70 bg-card shadow-card">
        <table className="w-full min-w-[640px] border-collapse">
          <thead>
            <tr className="border-b border-border/70 bg-muted/50/80 text-left">
              <th className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">User</th>
              <th className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Role</th>
              <th className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Department</th>
              <th className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Status</th>
              <th className="px-4 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((u) => (
              <tr key={u.id} className="border-b border-border/50 transition-colors last:border-b-0 hover:bg-brand-soft/30">
                <td className="px-4 py-2.5">
                  <div className="flex items-center gap-2.5">
                    <Avatar className="h-8 w-8">
                      <AvatarFallback className="bg-brand-soft text-[11px] font-semibold text-brand">
                        {initialsOf(u.name)}
                      </AvatarFallback>
                    </Avatar>
                    <div className="min-w-0">
                      <p className="truncate text-xs font-medium text-foreground">{u.name}</p>
                      <p className="truncate text-[11px] text-muted-foreground">{u.email}</p>
                    </div>
                  </div>
                </td>
                <td className="px-4 py-2.5">
                  <StatusBadge tone={ROLE_TONES[u.role as Role]}>{ROLES.find((r) => r.role === u.role)?.shortLabel ?? u.role}</StatusBadge>
                </td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{u.department ?? "—"}</td>
                <td className="px-4 py-2.5">
                  <StatusBadge tone={u.status === "active" ? "success" : "danger"}>{u.status}</StatusBadge>
                </td>
                <td className="px-4 py-2.5">
                  <div className="flex justify-end gap-1.5">
                    <Button variant="outline" size="sm" className="h-7 gap-1 bg-card text-[11px]" onClick={() => setViewing(u)}>
                      <Eye className="h-3 w-3" />
                      View permissions
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 gap-1 text-[11px]"
                      onClick={() => void reset(u.email)}
                    >
                      <KeyRound className="h-3 w-3" />
                      Reset password
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
            {!filtered.length && (
              <tr>
                <td colSpan={5} className="px-4 py-10 text-center text-xs text-muted-foreground">
                  {q.length < 2 ? "Type a name or email to search." : lookup.isLoading ? "Searching…" : lookup.isError ? errorMessage(lookup.error) : `No users match “${search}”.`}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Permissions dialog (informational) */}
      <Dialog open={!!viewing} onOpenChange={(open) => !open && setViewing(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-sm">
              <ShieldCheck className="h-4 w-4 text-brand" />
              {viewing?.name} — permission summary
            </DialogTitle>
            <DialogDescription className="text-xs">
              Effective permissions of this account (role defaults plus administrator changes). Two-step verification: {viewing?.mfaEnrolled ? "on" : "off"}.
            </DialogDescription>
          </DialogHeader>
          {viewing && (
            <div className="space-y-3">
              <div className="rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-foreground">
                {roleDef?.description}
              </div>
              {permissions.length ? (
                <ul className="space-y-1.5">
                  {permissions.map((p) => (
                    <li key={p} className="flex items-center gap-2 text-xs text-foreground">
                      <span className="h-1.5 w-1.5 rounded-full bg-success" />
                      {label(p)}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-muted-foreground">This role has no administrative permissions.</p>
              )}
              <p className="text-[11px] text-muted-foreground">
                Permission changes are performed only by system administrators and are fully audited.
              </p>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
