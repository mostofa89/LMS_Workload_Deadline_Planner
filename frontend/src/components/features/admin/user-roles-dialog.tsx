"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { toast } from "sonner";
import { FormError } from "@/components/common/form-error";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { api, errorMessage, type UserRow } from "@/lib/api";

// ============================================================
// The roles of one person: give or take away. A role counts for the whole institution, or for one
// department, program or section. The server refuses roles above the administrator's own.
// ============================================================

const SELECT = "h-9 rounded-md border border-border bg-card px-2 text-sm text-foreground";
const SCOPE_LISTS = { department: "departments", program: "programs", section: "sections" } as const;

export function UserRolesDialog({ user, onClose }: { user: UserRow; onClose: () => void }) {
  const qc = useQueryClient();
  const grantsQ = useQuery({ queryKey: ["user-roles", user.id], queryFn: () => api.getUserRoles(user.id) });
  const rolesQ = useQuery({ queryKey: ["admin-roles"], queryFn: api.getAdminRoles });
  const scopesQ = useQuery({ queryKey: ["admin-scopes"], queryFn: api.getScopes });
  const [roleKey, setRoleKey] = useState("");
  const [scopeId, setScopeId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const role = rolesQ.data?.find((r) => r.key === roleKey);
  const scopeType = role?.default_scope ?? "";
  const scopes = scopeType in SCOPE_LISTS ? scopesQ.data?.[SCOPE_LISTS[scopeType as keyof typeof SCOPE_LISTS]] ?? [] : null;
  const scopeName = (id: string | null) =>
    scopesQ.data && id ? Object.values(scopesQ.data).flat().find((s) => s.id === id)?.name : undefined;

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["user-roles", user.id] });
    void qc.invalidateQueries({ queryKey: ["users"] });
  };
  const give = useMutation({
    mutationFn: () => api.giveRole(user.id, roleKey, scopeType, scopeId || null),
    onSuccess: () => { toast.success("Role added", { description: `${user.name}: ${role?.name}` }); setRoleKey(""); setScopeId(""); setError(null); refresh(); },
    onError: (e) => setError(errorMessage(e)),
  });
  const take = useMutation({
    mutationFn: (grantId: string) => api.removeRole(user.id, grantId),
    onSuccess: () => { toast.info("Role removed"); setError(null); refresh(); },
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!roleKey) return setError("Choose a role.");
    if (scopes && !scopeId) return setError(`Choose the ${scopeType} this role is for.`);
    give.mutate();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="text-sm font-semibold">Roles of {user.name}</DialogTitle>
          <DialogDescription>{user.email}</DialogDescription>
        </DialogHeader>
        {grantsQ.isLoading ? <Skeleton className="h-16 w-full" /> : (
          <ul className="space-y-1.5">
            {(grantsQ.data ?? []).map((g) => (
              <li key={g.id} className="flex items-center justify-between gap-2 rounded-lg border border-border/60 px-3 py-1.5 text-xs">
                <span className="text-foreground">
                  {g.role_name} <span className="text-muted-foreground">· {scopeName(g.scope_id) ?? g.scope_type}</span>
                </span>
                <Button
                  size="icon" variant="ghost" className="h-7 w-7 text-muted-foreground hover:text-danger" disabled={take.isPending}
                  onClick={() => take.mutate(g.id)} aria-label={`Remove ${g.role_name}`}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={submit} className="grid gap-3 border-t border-border/60 pt-3">
          <div className="grid gap-1.5">
            <Label htmlFor="new-role" className="text-xs">New role</Label>
            <select id="new-role" value={roleKey} onChange={(e) => { setRoleKey(e.target.value); setScopeId(""); }} className={SELECT}>
              <option value="">Choose a role…</option>
              {(rolesQ.data ?? []).map((r) => <option key={r.id} value={r.key}>{r.name}</option>)}
            </select>
          </div>
          {scopes && (
            <div className="grid gap-1.5">
              <Label htmlFor="new-scope" className="text-xs capitalize">{scopeType}</Label>
              <select id="new-scope" value={scopeId} onChange={(e) => setScopeId(e.target.value)} className={SELECT}>
                <option value="">Choose…</option>
                {scopes.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </div>
          )}
          <FormError error={error} />
          <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={give.isPending}>Add role</Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
