"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api";
import { PERMISSION_KEYS, roleLabel } from "@/lib/constants";
import type { PermissionKey, Role } from "@/types";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Check, RotateCcw, Save, ShieldAlert } from "lucide-react";
import { cn } from "@/lib/utils";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// Roles & permissions editor — server-driven.
// Rows = roles, columns = capabilities. The FastAPI backend is
// the source of truth: saving persists overrides (PUT /api/
// /api/v1/app/permissions/{role}) which immediately change BOTH the sidebar
// (menu follows permissions) AND server-side enforcement (the
// backend refuses APIs the role no longer holds).
// ============================================================

const SHORT: Partial<Record<PermissionKey, string>> = {
  "dashboard.access": "Dash",
  "courses.access": "Courses",
  "calendar.access": "Cal.",
  "workload.access": "Workload",
  "planner.access": "Planner",
  "analytics.access": "Analytics",
  "notifications.access": "Notifs",
  "assessments.access": "Assess",
  "extensions.access": "Ext.",
  "projects.access": "Boards",
  "announcements.access": "Announce",
  "advisees.access": "Advisees",
  "exams.access": "Exams",
  "terms.access": "Terms",
  "users.access": "Users",
  "regkeys.access": "RegKeys",
  "roles.access": "Roles",
  "settings.access": "Settings",
  "settings.manage": "SysCfg",
  "ml.access": "ML",
  "audit.access": "Audit",
  "support.access": "Support",
  "grading.grade": "Grade",
  "extensions.review": "Ext.Appr",
  "exams.publish": "Exam.Pub",
  "courses.manage": "CourseMgmt",
  "admins.manage": "Admins",
  "extensions.advise": "Ext.Advise",
  "latepolicy.manage": "LatePol.",
  "timelogs.advisee": "AdvTime",
};


export function RbacMatrix() {
  const qc = useQueryClient();
  const permsQ = useQuery({ queryKey: ["role-permissions"], queryFn: () => api.getRolePermissionRows() });
  const [savingRole, setSavingRole] = useState<Role | null>(null);
  // local edits: role → { key: effective }
  const [edits, setEdits] = useState<Record<string, Partial<Record<PermissionKey, boolean>>>>({});

  const rows = useMemo(() => {
    return (permsQ.data ?? []).map((rp) => ({
      role: rp.role as Role,
      effective: { ...rp.permissions, ...(edits[rp.role] ?? {}) },
      changed: edits[rp.role] ?? {},
    }));
  }, [permsQ.data, edits]);

  const paged = usePagination(rows);

  const toggle = (role: Role, key: PermissionKey, value: boolean) => {
    setEdits((prev) => ({ ...prev, [role]: { ...(prev[role] ?? {}), [key]: value } }));
  };

  const save = async (role: Role) => {
    const row = rows.find((r) => r.role === role);
    if (!row) return;
    const delta = row.changed as Record<string, boolean>;
    await applyToRole(role, () => api.updatePermissionOverrides(role, delta), "Could not save", () =>
      toast.success(`Permissions updated for ${roleLabel(role)}`, {
        description: "Takes effect on each affected user's next request.",
      }),
    );
  };

  const reset = (role: Role) =>
    applyToRole(role, () => api.resetPermissionOverrides(role), "Could not reset", () =>
      toast.info(`${roleLabel(role)} reset to its built-in permissions`),
    );

  /** Run one server change for a role, then clear its local edits and refetch permissions. */
  async function applyToRole(role: Role, call: () => Promise<unknown>, failTitle: string, onDone: () => void) {
    setSavingRole(role);
    try {
      await call();
      onDone();
      setEdits((prev) => ({ ...prev, [role]: {} }));
      qc.invalidateQueries({ queryKey: ["role-permissions"] });
      qc.invalidateQueries({ queryKey: ["permissions"] });
    } catch (e) {
      toast.error(failTitle, { description: errorMessage(e) });
    } finally {
      setSavingRole(null);
    }
  }

  if (permsQ.isLoading) {
    return <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-9 w-full" />)}</div>;
  }

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-2 rounded-lg border border-info/25 bg-info-soft px-3 py-2.5">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-info" />
        <p className="text-xs leading-relaxed text-foreground/70">
          The sidebar follows these permissions, not role names — a TA&apos;s menu changes the moment you grant or
          remove a capability. Hiding a link is not the security layer: the server refuses those pages and API calls
          for anyone without the permission.
        </p>
      </div>

      <div className="overflow-hidden rounded-xl border border-border/60 bg-card shadow-card">
        <ScrollArea className="w-full">
          <div className="min-w-[1100px]">
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/50/80">
                  <TableHead className="w-44 text-xs">Role</TableHead>
                  {PERMISSION_KEYS.map((p) => (
                    <TableHead key={p.key} className="px-1 text-center text-[10px] leading-tight" title={p.label}>
                      {SHORT[p.key] ?? p.key}
                    </TableHead>
                  ))}
                  <TableHead className="w-24 text-right text-xs">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {paged.items.map((row) => {
                  const hasEdits = Object.keys(edits[row.role] ?? {}).length > 0;
                  return (
                    <TableRow key={row.role} className={cn(hasEdits && "bg-warning-soft/40")}>
                      <TableCell className="text-xs font-semibold text-foreground">{roleLabel(row.role)}</TableCell>
                      {PERMISSION_KEYS.map((p) => (
                        <TableCell key={p.key} className="px-1 text-center">
                          <Checkbox
                            checked={!!row.effective[p.key]}
                            onCheckedChange={(v) => toggle(row.role, p.key, !!v)}
                            className={cn("h-3.5 w-3.5", row.effective[p.key] && "data-[state=checked]:bg-brand data-[state=checked]:border-brand")}
                            aria-label={`${roleLabel(row.role)} — ${p.label}`}
                          />
                        </TableCell>
                      ))}
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button
                            size="sm" variant="ghost" disabled={!hasEdits || savingRole === row.role}
                            onClick={() => save(row.role)}
                            className="h-7 gap-1 px-2 text-[11px] text-brand hover:text-brand"
                          >
                            <Save className="h-3 w-3" /> Save
                          </Button>
                          <Button
                            size="sm" variant="ghost" disabled={savingRole === row.role}
                            onClick={() => reset(row.role)}
                            className="h-7 gap-1 px-2 text-[11px] text-muted-foreground"
                          >
                            <RotateCcw className="h-3 w-3" />
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        </ScrollArea>
        <PaginationBar {...paged} onPageChange={paged.setPage} noun="roles" className="border-t border-border/60 px-4" />
      </div>

      <div className="flex items-center gap-4 text-[11px] text-muted-foreground">
        <span className="flex items-center gap-1"><Check className="h-3 w-3 text-brand" /> Checked = capability granted</span>
        <span>Overrides persist in the backend database and apply to every session.</span>
      </div>
    </div>
  );
}
