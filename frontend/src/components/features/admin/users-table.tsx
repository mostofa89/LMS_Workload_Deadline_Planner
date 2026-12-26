"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import type { ColumnDef } from "@tanstack/react-table";
import { KeyRound, ShieldCheck, UserPlus } from "lucide-react";
import { ROLES } from "@/lib/constants";
import type { Role } from "@/types";
import { DataTable } from "@/components/tables/data-table";
import { StatusBadge, ROLE_TONES } from "@/components/common/badges";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Skeleton } from "@/components/ui/skeleton";
import { api, authApi, errorMessage, type UserRow } from "@/lib/api";
import { timeAgo } from "@/components/features/instructor/instructor-shared";
import { UserRolesDialog } from "./user-roles-dialog";
import { useAuth } from "@/contexts/auth-context";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";

// ============================================================
// Admin — user management (GET /app/users). Activating or disabling an account is audited and
// signs the person out everywhere. New staff join with a registration key; students and guardians
// sign up themselves.
// ============================================================

export function UsersTable() {
  const qc = useQueryClient();
  const usersQ = useQuery({ queryKey: ["users"], queryFn: api.getUsers });
  const [search, setSearch] = useState("");
  const { user } = useAuth();
  const isAdmin = user?.role === "admin" || user?.role === "superadmin";
  const [rolesOf, setRolesOf] = useState<UserRow | null>(null);
  const [roleFilter, setRoleFilter] = useState<string>("all");

  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "active" | "disabled" }) =>
      api.setUserStatus(id, status, status === "disabled" ? "Disabled from the users page" : "Re-enabled from the users page"),
    onSuccess: (_r, v) => {
      toast.success(v.status === "active" ? "Account enabled" : "Account disabled");
      void qc.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (e) => toast.error(errorMessage(e, "Couldn't change the account status.")),
  });

  const users = usersQ.data ?? [];
  const filtered = useMemo(() => {
    return users.filter((u) =>
      (roleFilter === "all" || u.roles.includes(roleFilter)) &&
      matchesSearch(search, u.name, u.email),
    );
  }, [users, search, roleFilter]);

  const columns = useMemo<ColumnDef<UserRow, unknown>[]>(() => [
    {
      accessorKey: "name",
      header: "User",
      cell: ({ row }) => (
        <div className="flex items-center gap-2.5">
          <Avatar className="h-8 w-8"><AvatarFallback className="bg-brand-soft text-[11px] font-semibold text-brand">{row.original.avatarInitials}</AvatarFallback></Avatar>
          <div className="min-w-0">
            <p className="truncate text-xs font-medium text-foreground">{row.original.name}</p>
            <p className="truncate text-[11px] text-muted-foreground">{row.original.email}</p>
          </div>
        </div>
      ),
    },
    {
      accessorKey: "roleName",
      header: "Role",
      cell: ({ row }) => <StatusBadge tone={ROLE_TONES[row.original.role as Role] ?? "neutral"}>{row.original.roleName}</StatusBadge>,
    },
    { accessorKey: "department", header: "Department", cell: ({ row }) => <span className="text-[11px] text-muted-foreground">{row.original.department ?? "—"}</span> },
    {
      accessorKey: "status",
      header: "Active",
      cell: ({ row }) => (
        <div className="flex items-center gap-2">
          <Switch
            checked={row.original.status === "active"}
            disabled={setStatus.isPending}
            onCheckedChange={(v) => setStatus.mutate({ id: row.original.id, status: v ? "active" : "disabled" })}
            aria-label={`Account active: ${row.original.name}`}
          />
          <span className="text-[11px] text-muted-foreground">{row.original.status}</span>
        </div>
      ),
    },
    {
      accessorKey: "lastActive",
      header: "Last active",
      cell: ({ row }) => <span className="whitespace-nowrap text-[11px] text-muted-foreground">{row.original.lastActive ? timeAgo(row.original.lastActive) : "Never"}</span>,
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => (
        <div className="flex justify-end gap-1">
        {isAdmin && (
          <Button variant="ghost" size="sm" className="h-7 gap-1 text-[11px]" onClick={() => setRolesOf(row.original)}>
            <ShieldCheck className="h-3 w-3" /> Edit roles
          </Button>
        )}
        <Button variant="ghost" size="sm" className="h-7 gap-1 text-[11px]"
          onClick={() => authApi.requestPasswordReset(row.original.email)
            .then((r) => toast.success("Reset link requested", { description: r.message }))
            .catch((e) => toast.error(errorMessage(e)))}>
          <KeyRound className="h-3 w-3" /> Reset password
        </Button>
        </div>
      ),
    },
  ], [setStatus, isAdmin]);

  if (usersQ.isLoading) return <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>;
  if (usersQ.isError) return <p role="alert" className="text-sm text-danger">{errorMessage(usersQ.error, "Couldn't load users.")}</p>;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={search} onChange={setSearch} placeholder="Search name or email…" label="Search users" size="sm" inputClassName="w-56" />
        <Select value={roleFilter} onValueChange={setRoleFilter}>
          <SelectTrigger className="h-8 w-[180px] bg-card text-xs" aria-label="Filter by role"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All roles</SelectItem>
            {ROLES.map((r) => <SelectItem key={r.role} value={r.role} className="text-xs">{r.label}</SelectItem>)}
          </SelectContent>
        </Select>
        <span className="text-[11px] text-muted-foreground">{filtered.length} of {users.length} users</span>
        <Button asChild size="sm" className="ml-auto h-8 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90">
          <Link href="/registration-keys"><UserPlus className="h-3.5 w-3.5" /> Add staff (registration key)</Link>
        </Button>
      </div>
      {filtered.length === 0 ? (
        <p className="rounded-lg bg-muted/50 px-3 py-6 text-center text-xs text-muted-foreground">No users match.</p>
      ) : (
        <DataTable noun="users" columns={columns} data={filtered} />
      )}
      {rolesOf && <UserRolesDialog user={rolesOf} onClose={() => setRolesOf(null)} />}
    </div>
  );
}
