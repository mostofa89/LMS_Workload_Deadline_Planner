"use client";

// Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Link2, Send, ShieldCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { api, errorMessage } from "@/lib/api";
import { isEmail } from "@/lib/utils";

// Family access — parents/guardians get read-only visibility of the
// student's workload through an invite code. Students and guardians
// manage invitations here (Settings → Family access).
export function FamilyAccessTab() {
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [relation, setRelation] = useState("parent");
  const [newCode, setNewCode] = useState<string | null>(null);

  const invitesQ = useQuery({ queryKey: ["family-invites"], queryFn: () => api.getFamilyInvites() });

  const invalidate = () => qc.invalidateQueries({ queryKey: ["family-invites"] });

  const inviteM = useMutation({
    mutationFn: () => api.createFamilyInvite(email, relation),
    onSuccess: (inv) => {
      setNewCode(inv.code);
      toast.success("Invite code created", { description: "Give the code to your guardian. It's shown only once." });
      setEmail("");
      invalidate();
    },
    onError: (e) => toast.error("Could not create the invite", { description: errorMessage(e) }),
  });

  const revokeM = useMutation({
    mutationFn: (id: string) => api.revokeFamilyInvite(id),
    onSuccess: () => { toast.info("Access revoked"); invalidate(); },
  });

  const valid = isEmail(email);

  return (
    <div className="space-y-4">
      <Card className="shadow-card">
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-sm text-foreground">
            <ShieldCheck className="h-4 w-4 text-brand" /> Invite a parent or guardian
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-muted-foreground">
            Guardians receive a read-only view of deadlines, workload level and results. You control access at any time.
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-56 flex-1 space-y-1.5">
              <Label htmlFor="guardian-email" className="text-xs font-medium">Guardian email</Label>
              <Input id="guardian-email" type="email" placeholder="parent@example.com" value={email} onChange={(e) => setEmail(e.target.value)} className="h-9 rounded-lg text-sm" />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Relation</Label>
              <Select value={relation} onValueChange={setRelation}>
                <SelectTrigger className="h-9 w-36 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="parent" className="text-xs">Parent</SelectItem>
                  <SelectItem value="guardian" className="text-xs">Guardian</SelectItem>
                  <SelectItem value="sponsor" className="text-xs">Sponsor</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <Button size="sm" className="h-9 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90" disabled={!valid || inviteM.isPending} onClick={() => inviteM.mutate()}>
              <Send className="h-3.5 w-3.5" /> Create invite code
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card className="shadow-card">
        <CardHeader className="pb-3">
          <CardTitle className="text-sm text-foreground">Linked family members</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2">
          {newCode && (
            <div role="status" className="rounded-lg border border-brand/40 bg-brand-soft p-3 text-xs">
              <p className="font-medium text-foreground">Invite code (shown once): <code className="font-mono text-sm">{newCode}</code></p>
              <p className="mt-1 text-muted-foreground">Your guardian enters it when creating their account. You can revoke it any time below.</p>
            </div>
          )}
          {(invitesQ.data ?? []).length === 0 && (
            <p className="flex items-center gap-2 rounded-lg bg-muted/50 px-3 py-3 text-xs text-muted-foreground">
              <Link2 className="h-3.5 w-3.5" /> No family members linked yet.
            </p>
          )}
          {(invitesQ.data ?? []).map((inv) => (
            <div key={inv.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/60 px-3 py-2.5">
              <div>
                <p className="text-xs font-semibold text-foreground">{inv.guardianEmail}</p>
                <p className="text-[10px] text-muted-foreground">{inv.relation} · code {inv.code} · invited {new Date(inv.invitedAt).toLocaleDateString()}</p>
              </div>
              <div className="flex items-center gap-2">
                <Badge className={inv.status === "sent" ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}>{inv.status}</Badge>
                {inv.status === "sent" && (
                  <Button size="sm" variant="ghost" className="h-7 px-2 text-[11px] text-danger hover:text-danger" onClick={() => revokeM.mutate(inv.id)}>
                    Revoke
                  </Button>
                )}
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
