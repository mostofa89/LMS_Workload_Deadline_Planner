"use client";

// Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { toast } from "sonner";
import { BellRing } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api";
import { usePreferencesDraft } from "@/lib/use-preferences";

// ============================================================
// Family Portal — which updates reach you (saved to your account: /me/preferences)
// ============================================================

const EVENTS: { key: string; label: string; hint: string }[] = [
  { key: "reminder", label: "Deadline reminders", hint: "Before shared deadlines (if the student shares deadlines)" },
  { key: "grade_posted", label: "Grade publications", hint: "Only if the student shares grades" },
  { key: "announcement", label: "Announcements", hint: "Course notices" },
  { key: "guardian_linked", label: "Link changes", hint: "When your access to a student changes" },
];

export function NotificationPreferences() {
  const { q, draft, prefs, setDraft, save } = usePreferencesDraft({
    onSaved: () => toast.success("Preferences saved"),
    onError: (e) => toast.error(errorMessage(e, "Couldn't save your preferences.")),
  });

  if (q.isLoading) return <Skeleton className="h-40 w-full" />;
  if (q.isError || !prefs) return <p className="text-xs text-danger">{errorMessage(q.error, "Couldn't load your preferences.")}</p>;

  const on = (k: string) => prefs.events[k] !== false;
  return (
    <div className="space-y-3">
      {EVENTS.map((e) => (
        <div key={e.key} className="flex items-start justify-between gap-3">
          <div>
            <Label htmlFor={`pref-${e.key}`} className="text-xs font-medium text-foreground">{e.label}</Label>
            <p className="text-[11px] text-muted-foreground">{e.hint}</p>
          </div>
          <Switch id={`pref-${e.key}`} checked={on(e.key)}
            onCheckedChange={(v) => setDraft({ ...prefs, events: { ...prefs.events, [e.key]: v } })} />
        </div>
      ))}
      <div className="flex items-start justify-between gap-3">
        <div>
          <Label htmlFor="pref-email" className="text-xs font-medium text-foreground">Also send by email</Label>
          <p className="text-[11px] text-muted-foreground">In-app notifications are always on</p>
        </div>
        <Switch id="pref-email" checked={prefs.channels.email}
          onCheckedChange={(v) => setDraft({ ...prefs, channels: { ...prefs.channels, email: v } })} />
      </div>
      <Button size="sm" className="mt-1 gap-1.5 bg-brand text-xs text-white" disabled={!draft || save.isPending} onClick={() => draft && save.mutate(draft)}>
        <BellRing className="h-3.5 w-3.5" /> {save.isPending ? "Saving…" : "Save preferences"}
      </Button>
    </div>
  );
}
