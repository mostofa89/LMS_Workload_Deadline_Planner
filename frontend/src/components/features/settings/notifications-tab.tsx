"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)

import { toast } from "sonner";
import { BellRing, Moon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { errorMessage, type Preferences } from "@/lib/api";
import { usePreferencesDraft } from "@/lib/use-preferences";

// ============================================================
// Settings — notifications, saved to your account (GET/PUT /api/v1/me/preferences).
// In-app notifications always arrive; email follows the channel switch; quiet hours delay
// email delivery until they end.
// ============================================================

const EVENTS: { key: string; label: string; description: string }[] = [
  { key: "reminder", label: "Deadline reminders", description: "Before assessments are due" },
  { key: "assessment_published", label: "New assessments", description: "When an instructor publishes work" },
  { key: "assessment_rescheduled", label: "Deadline changes", description: "When a due date moves" },
  { key: "extension_decision", label: "Extension decisions", description: "Approvals, rejections and counter-offers" },
  { key: "grade_posted", label: "Grades", description: "When a grade is published" },
  { key: "announcement", label: "Announcements", description: "Course announcements" },
  { key: "mention", label: "Mentions", description: "When someone mentions you in a discussion" },
  { key: "ticket_update", label: "Support tickets", description: "Replies and status changes" },
];

export function NotificationsTab() {
  const { q, draft, prefs, setDraft, save } = usePreferencesDraft({
    onSaved: () => toast.success("Notification settings saved"),
    onError: (e) => toast.error("Couldn't save", { description: errorMessage(e) }),
  });

  if (q.isLoading) return <Skeleton className="h-64 w-full" />;
  if (q.isError || !prefs) return <p role="alert" className="text-sm text-danger">{errorMessage(q.error, "Couldn't load your settings.")}</p>;
  const set = (patch: Partial<Preferences>) => setDraft({ ...prefs, ...patch });
  const quiet = prefs.quiet_hours_start !== null && prefs.quiet_hours_end !== null;

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
      <Card className="shadow-card">
        <CardHeader className="pb-3"><CardTitle className="flex items-center gap-2 text-sm text-foreground"><BellRing className="h-4 w-4 text-brand" /> What to tell me about</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          {EVENTS.map((e) => (
            <div key={e.key} className="flex items-start justify-between gap-3">
              <div>
                <Label htmlFor={`ev-${e.key}`} className="text-xs font-medium">{e.label}</Label>
                <p className="text-[11px] text-muted-foreground">{e.description}</p>
              </div>
              <Switch id={`ev-${e.key}`} checked={prefs.events[e.key] !== false} onCheckedChange={(v) => set({ events: { ...prefs.events, [e.key]: v } })} />
            </div>
          ))}
        </CardContent>
      </Card>
      <div className="space-y-4">
        <Card className="shadow-card">
          <CardHeader className="pb-3"><CardTitle className="text-sm text-foreground">Channels</CardTitle></CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between"><span>In the app</span><span className="text-muted-foreground">always on</span></div>
            <div className="flex items-center justify-between">
              <Label htmlFor="ch-email" className="text-xs">Email</Label>
              <Switch id="ch-email" checked={prefs.channels.email} onCheckedChange={(v) => set({ channels: { ...prefs.channels, email: v } })} />
            </div>
            <div className="flex items-center justify-between gap-2">
              <Label className="text-xs">Digest</Label>
              <select className="rounded-md border border-border bg-card px-2 py-1 text-xs" value={prefs.digest} onChange={(e) => set({ digest: e.target.value as Preferences["digest"] })} aria-label="Digest">
                <option value="none">None</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
              </select>
            </div>
          </CardContent>
        </Card>
        <Card className="shadow-card">
          <CardHeader className="pb-3"><CardTitle className="flex items-center gap-2 text-sm text-foreground"><Moon className="h-4 w-4 text-brand" /> Quiet hours</CardTitle></CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <Label htmlFor="quiet" className="text-xs">Hold emails overnight</Label>
              <Switch id="quiet" checked={quiet} onCheckedChange={(v) => set(v ? { quiet_hours_start: "22:00", quiet_hours_end: "07:00" } : { quiet_hours_start: null, quiet_hours_end: null })} />
            </div>
            {quiet && (
              <div className="flex items-center gap-2">
                <Input type="time" aria-label="Quiet hours start" value={prefs.quiet_hours_start ?? ""} onChange={(e) => set({ quiet_hours_start: e.target.value })} className="bg-card" />
                <span>to</span>
                <Input type="time" aria-label="Quiet hours end" value={prefs.quiet_hours_end ?? ""} onChange={(e) => set({ quiet_hours_end: e.target.value })} className="bg-card" />
              </div>
            )}
          </CardContent>
        </Card>
        <Button className="w-full bg-brand text-white" disabled={!draft || save.isPending} onClick={() => draft && save.mutate(draft)}>
          {save.isPending ? "Saving…" : "Save notification settings"}
        </Button>
      </div>
    </div>
  );
}
