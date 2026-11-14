"use client";

// Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)

import { useMemo, useState } from "react";
import Link from "next/link";
import { Bell, CheckCheck, ExternalLink, Settings2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { formatDistanceToNow } from "date-fns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EmptyState } from "@/components/common/states";
import { PageHeader } from "@/components/common/page-header";
import { CATEGORY_META, useNotifications } from "@/components/layout/notification-center";
import type { NotificationCategory } from "@/types";
import { cn } from "@/lib/utils";
import { EscalationAlerts } from "@/components/features/alerts/escalation-alerts";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// /notifications — full-page notification center with category
// tabs, per-row actions and per-category delivery preferences.
// ============================================================

const CATEGORY_TABS: { value: NotificationCategory; label: string }[] = [
  { value: "assignment_reminder", label: "Assignment reminders" },
  { value: "deadline_change", label: "Deadline changes" },
  { value: "extension_decision", label: "Extension decisions" },
  { value: "grade_published", label: "Grades" },
  { value: "announcement", label: "Announcements" },
  { value: "escalation", label: "Escalations" },
];

type TabValue = "all" | "unread" | NotificationCategory;

const PREF_LABELS: Record<NotificationCategory, string> = {
  assignment_reminder: "Assignment reminders",
  deadline_change: "Deadline changes",
  extension_decision: "Extension decisions",
  grade_published: "Grade publications",
  announcement: "Announcements",
  escalation: "Escalations",
  system: "System messages",
};

function PreferencesCard() {
  const [prefs, setPrefs] = useState<Record<NotificationCategory, { email: boolean; push: boolean }>>({
    assignment_reminder: { email: true, push: true },
    deadline_change: { email: true, push: true },
    extension_decision: { email: true, push: false },
    grade_published: { email: true, push: true },
    announcement: { email: false, push: true },
    escalation: { email: true, push: true },
    system: { email: false, push: false },
  });

  const toggle = (cat: NotificationCategory, channel: "email" | "push") => {
    setPrefs((prev) => ({ ...prev, [cat]: { ...prev[cat], [channel]: !prev[cat][channel] } }));
    toast.success("Preferences saved", {
      description: `${PREF_LABELS[cat]} ${channel === "email" ? "email" : "push"} ${!prefs[cat][channel] ? "enabled" : "disabled"}.`,
    });
  };

  return (
    <Card className="rounded-xl border-border/70 shadow-card">
      <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
        <Settings2 className="h-4 w-4 text-brand" />
        <CardTitle className="text-sm font-semibold">Delivery preferences</CardTitle>
      </CardHeader>
      <CardContent className="p-4 pt-0">
        <div className="mb-2 grid grid-cols-[1fr_auto_auto] items-center gap-x-3 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
          <span>Category</span><span>Email</span><span>Push</span>
        </div>
        <div className="divide-y divide-border/50">
          {(Object.keys(PREF_LABELS) as NotificationCategory[]).map((cat) => {
            const meta = CATEGORY_META[cat];
            return (
              <div key={cat} className="grid grid-cols-[1fr_auto_auto] items-center gap-x-3 py-2">
                <div className="flex items-center gap-2">
                  <div className={cn("flex h-6 w-6 shrink-0 items-center justify-center rounded-md", meta.className)}>
                    <meta.icon className="h-3 w-3" />
                  </div>
                  <span className="text-xs text-foreground">{PREF_LABELS[cat]}</span>
                </div>
                <Switch checked={prefs[cat].email} onCheckedChange={() => toggle(cat, "email")} aria-label={`${PREF_LABELS[cat]} email`} />
                <Switch checked={prefs[cat].push} onCheckedChange={() => toggle(cat, "push")} aria-label={`${PREF_LABELS[cat]} push`} />
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}

export default function NotificationsPage() {
  const { notifications, unread, isLoading, markRead, markAllRead, remove } = useNotifications();
  const [tab, setTab] = useState<TabValue>("all");

  const filtered = useMemo(() => {
    if (tab === "all") return notifications;
    if (tab === "unread") return notifications.filter((n) => !n.read);
    return notifications.filter((n) => n.category === tab);
  }, [notifications, tab]);
  const paged = usePagination(filtered, tab);

  const categoryCount = (c: NotificationCategory) => notifications.filter((n) => n.category === c).length;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Notification Center"
        subtitle={`${unread} unread of ${notifications.length} notifications`}
        actions={
          <Button
            variant="outline"
            className="gap-1.5 bg-card"
            onClick={() => { markAllRead(); toast.success("All notifications marked as read"); }}
            disabled={unread === 0}
          >
            <CheckCheck className="h-4 w-4 text-brand" /> Mark all as read
          </Button>
        }
      />

      <EscalationAlerts />

      <div className="grid gap-4 lg:grid-cols-3">
        {/* List */}
        <div className="space-y-3 lg:col-span-2">
          <Tabs value={tab} onValueChange={(v) => setTab(v as TabValue)}>
            <TabsList className="h-9 w-full justify-start overflow-x-auto bg-muted/70 p-1 scroll-slim sm:w-auto">
              <TabsTrigger value="all" className="text-xs">All</TabsTrigger>
              <TabsTrigger value="unread" className="text-xs">
                Unread {unread > 0 && <span className="ml-1 rounded-full bg-brand px-1.5 text-[10px] font-semibold text-white">{unread}</span>}
              </TabsTrigger>
              {CATEGORY_TABS.map((c) => (
                <TabsTrigger key={c.value} value={c.value} className="whitespace-nowrap text-xs">{c.label}</TabsTrigger>
              ))}
            </TabsList>
          </Tabs>

          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-16 w-full rounded-xl" />)}
            </div>
          ) : filtered.length === 0 ? (
            <EmptyState
              icon={Bell}
              title="Nothing here"
              description="No notifications match this tab. New alerts will appear in real time."
            />
          ) : (
            <div className="overflow-hidden rounded-xl border border-border/70 bg-card shadow-card">
              {paged.items.map((n) => {
                const meta = CATEGORY_META[n.category];
                return (
                  <div
                    key={n.id}
                    className={cn(
                      "group flex items-start gap-3 border-b border-border/50 px-4 py-3 transition-colors last:border-0 hover:bg-muted/50",
                      !n.read && "bg-brand-soft/20",
                    )}
                  >
                    {!n.read && <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" aria-label="Unread" />}
                    <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg", meta.className)}>
                      <meta.icon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className={cn("text-xs", n.read ? "font-medium text-foreground/70" : "font-semibold text-foreground")}>
                        {n.title}
                      </p>
                      <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">{n.body}</p>
                      <p className="mt-1 flex items-center gap-2 text-[10px] text-muted-foreground">
                        {n.courseCode && <span className="font-medium">{n.courseCode}</span>}
                        {formatDistanceToNow(new Date(n.at), { addSuffix: true })}
                        {n.link && (
                          <Link href={n.link} className="inline-flex items-center gap-0.5 font-medium text-brand hover:underline">
                            Open <ExternalLink className="h-2.5 w-2.5" />
                          </Link>
                        )}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {!n.read && (
                        <Button
                          variant="ghost" size="icon"
                          className="h-7 w-7 text-muted-foreground hover:bg-brand-soft hover:text-brand"
                          aria-label="Mark as read"
                          onClick={() => markRead(n.id)}
                        >
                          <CheckCheck className="h-3.5 w-3.5" />
                        </Button>
                      )}
                      <Button
                        variant="ghost" size="icon"
                        className="h-7 w-7 text-muted-foreground hover:bg-danger-soft hover:text-danger"
                        aria-label="Delete notification"
                        onClick={() => { remove(n.id); toast.success("Notification removed"); }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                );
              })}
              <PaginationBar {...paged} onPageChange={paged.setPage} noun="notifications" />
            </div>
          )}
        </div>

        {/* Preferences */}
        <div className="lg:col-span-1">
          <PreferencesCard />
          <p className="mt-3 px-1 text-[11px] leading-relaxed text-muted-foreground">
            Reminder cadence follows the institutional policy: 7 days, 72h, 24h and 6h before each deadline.
          </p>
        </div>
      </div>
    </div>
  );
}
