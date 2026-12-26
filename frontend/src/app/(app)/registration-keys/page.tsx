"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { KeyRound, Plus, Trash2, Ban } from "lucide-react";
import { PageHeader } from "@/components/common/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyState } from "@/components/common/states";
import { api, errorMessage, type RegistrationKey } from "@/lib/api";
import { ROLES, roleLabel } from "@/lib/constants";
import type { Role } from "@/types";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";
import { PageTransition } from "@/components/common/page-transition";

export default function RegistrationKeysPage() {
  const qc = useQueryClient();
  const [role, setRole] = useState<Role>("instructor");
  const [uses, setUses] = useState("100");
  const [fresh, setFresh] = useState<string | null>(null);
  const onErr = (e: unknown) => toast.error(errorMessage(e));
  const keysQ = useQuery({ queryKey: ["registration-keys"], queryFn: () => api.getRegistrationKeys() });

  const invalidate = () => qc.invalidateQueries({ queryKey: ["registration-keys"] });

  const createM = useMutation({
    mutationFn: () => api.createRegistrationKey(role, "Issued from admin console", Number(uses)),
    onSuccess: (k) => { setFresh(k.key); toast.success("Registration key created"); invalidate(); },
    onError: onErr,
  });
  const revokeM = useMutation({
    mutationFn: (id: string) => api.revokeRegistrationKey(id),
    onSuccess: () => { toast.info("Key revoked"); invalidate(); },
    onError: onErr,
  });
  const deleteM = useMutation({
    mutationFn: (id: string) => api.deleteRegistrationKey(id),
    onSuccess: () => { toast.info("Key deleted"); invalidate(); },
    onError: onErr,
  });

  const keys = keysQ.data ?? [];
  const usesOk = /^\d+$/.test(uses) && Number(uses) >= 1 && Number(uses) <= 500;
  const paged = usePagination(keys);

  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Registration keys"
        subtitle="Keys that let new students and staff sign up into a chosen role (guardians sign up with a code from their student)"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Select value={role} onValueChange={(v) => setRole(v as Role)}>
              <SelectTrigger className="h-9 w-44 text-xs" aria-label="Role"><SelectValue /></SelectTrigger>
              <SelectContent>{ROLES.filter((r) => r.role !== "parent").map((r) => <SelectItem key={r.role} value={r.role} className="text-xs">{r.label}</SelectItem>)}</SelectContent>
            </Select>
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              Limit
              <Input type="number" min={1} max={500} value={uses} onChange={(e) => setUses(e.target.value)} aria-label="How many people can use the key (1 to 500)" aria-invalid={!usesOk} className="h-9 w-20 text-xs" />
            </label>
            <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" onClick={() => createM.mutate()} disabled={createM.isPending || !usesOk}>
              <Plus className="h-3.5 w-3.5" /> Generate key
            </Button>
          </div>
        }
      />
      {fresh && (
        <div role="status" className="rounded-lg border border-brand/40 bg-brand-soft p-3 text-xs">
          New key (shown once; copy it now): <code className="select-all font-mono text-sm">{fresh}</code>
        </div>
      )}
      <Card className="shadow-card">
        <CardContent className="p-0">
          {keys.length === 0 && !keysQ.isLoading ? (
            <EmptyState icon={KeyRound} title="No registration keys yet" description="Generate a key to let a new user register with a specific role." />
          ) : (
            <Table>
              <TableHeader>
                <TableRow className="bg-muted/50/80">
                  <TableHead className="text-xs">Key</TableHead>
                  <TableHead className="text-xs">Role</TableHead>
                  <TableHead className="text-xs">Status</TableHead>
                  <TableHead className="text-xs">Used</TableHead>
                  <TableHead className="text-xs">Created</TableHead>
                  <TableHead className="text-xs">Note</TableHead>
                  <TableHead className="text-right text-xs">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {paged.items.map((k: RegistrationKey) => (
                  <TableRow key={k.id}>
                    <TableCell className="font-mono text-xs font-semibold text-foreground">{k.key}</TableCell>
                    <TableCell className="text-xs">{roleLabel(k.role)}</TableCell>
                    <TableCell>
                      <Badge variant="secondary" className={k.status === "unused" ? "bg-success-soft text-success" : k.status === "revoked" ? "bg-danger-soft text-danger" : "bg-muted text-muted-foreground"}>
                        {k.status}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">{k.uses} of {k.maxUses}</TableCell>
                    <TableCell className="text-xs text-muted-foreground">{new Date(k.createdAt).toLocaleDateString()}</TableCell>
                    <TableCell className="max-w-48 truncate text-xs text-muted-foreground">{k.note}</TableCell>
                    <TableCell className="text-right">
                      <div className="flex justify-end gap-1">
                        {k.status === "unused" && (
                          <Button size="sm" variant="ghost" className="h-7 gap-1 px-2 text-[11px] text-warning" onClick={() => revokeM.mutate(k.id)}>
                            <Ban className="h-3 w-3" /> Revoke
                          </Button>
                        )}
                        <Button size="sm" variant="ghost" className="h-7 gap-1 px-2 text-[11px] text-danger hover:text-danger" onClick={() => deleteM.mutate(k.id)}>
                          <Trash2 className="h-3 w-3" />
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="keys" />
        </CardContent>
      </Card>
    </PageTransition>
  );
}
