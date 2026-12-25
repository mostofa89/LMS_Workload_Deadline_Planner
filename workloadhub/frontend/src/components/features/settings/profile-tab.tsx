"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useAuth } from "@/contexts/auth-context";
import { useSemester } from "@/hooks/use-semester";
import { api, errorMessage } from "@/lib/api";

// ============================================================
// Settings — profile. Name, phone and time zone are yours to edit (PATCH /api/v1/me); department,
// IDs and roles are managed by the institution and shown read-only.
// ============================================================

const TIMEZONES = [
  "Asia/Dhaka", "Asia/Kolkata", "Asia/Singapore", "Europe/London", "Europe/Berlin",
  "America/New_York", "America/Los_Angeles", "Australia/Sydney", "UTC",
];

export function ProfileTab() {
  const { user, refreshProfile } = useAuth();
  const { semester } = useSemester();
  const [name, setName] = useState(user?.name ?? "");
  const [phone, setPhone] = useState("");
  const [timezone, setTimezone] = useState((user as unknown as { timezone?: string })?.timezone ?? "UTC");

  const save = useMutation({
    mutationFn: () => api.updateProfile({ full_name: name.trim(), timezone, ...(phone.trim() ? { phone: phone.trim() } : {}) }),
    onSuccess: async () => {
      await refreshProfile();
      toast.success("Profile updated");
    },
    onError: (e) => toast.error("Couldn't save", { description: errorMessage(e) }),
  });

  if (!user) return null;
  const readOnly: [string, string][] = [
    ["Email", user.email],
    ["Role", user.roleName],
    ["Department", user.department ?? "—"],
    [user.studentId ? "Student ID" : "Staff ID", user.studentId ?? user.employeeId ?? "—"],
    ["Current term", semester ? `${semester.current} · ${semester.academicYear}` : "—"],
  ];

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="shadow-card">
        <CardHeader className="pb-3"><CardTitle className="text-sm text-foreground">Your details</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="p-name" className="text-xs">Full name</Label>
            <Input id="p-name" value={name} onChange={(e) => setName(e.target.value)} className="bg-card text-sm" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="p-phone" className="text-xs">Phone (optional)</Label>
            <Input id="p-phone" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+8801…" className="bg-card text-sm" />
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs">Time zone</Label>
            <Select value={timezone} onValueChange={setTimezone}>
              <SelectTrigger className="bg-card text-sm" aria-label="Time zone"><SelectValue /></SelectTrigger>
              <SelectContent>{TIMEZONES.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}</SelectContent>
            </Select>
          </div>
          <Button size="sm" className="gap-1.5 bg-brand text-xs text-white" disabled={!name.trim() || save.isPending} onClick={() => save.mutate()}>
            <Save className="h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save profile"}
          </Button>
        </CardContent>
      </Card>
      <Card className="shadow-card">
        <CardHeader className="pb-3"><CardTitle className="text-sm text-foreground">Managed by your institution</CardTitle></CardHeader>
        <CardContent>
          <dl className="space-y-2 text-xs">
            {readOnly.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 border-b border-border/50 pb-1.5 last:border-0">
                <dt className="text-muted-foreground">{k}</dt><dd className="text-right font-medium text-foreground">{v}</dd>
              </div>
            ))}
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}
