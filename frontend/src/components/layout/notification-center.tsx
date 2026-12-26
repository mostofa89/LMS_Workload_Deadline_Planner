"use client";

// Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { AlarmClock, Bell, CalendarClock, CheckCheck, FileClock, Megaphone, Siren, Trash2, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import type { NotificationCategory } from "@/types";
import { cn } from "@/lib/utils";
import { formatDistanceToNow } from "date-fns";

// ============================================================
// Notification center — bell dropdown + full-page panel logic
// Realtime feel: polls the service layer every 25s and raises
// a toast when new items arrive (socket.io drop-in point).
// ============================================================

const CATEGORY_META: Record<NotificationCategory, { icon: typeof Bell; className: string }> = {
  assignment_reminder: { icon: AlarmClock, className: "bg-warning-soft text-warning" },
  deadline_change: { icon: CalendarClock, className: "bg-info-soft text-info" },
  extension_decision: { icon: FileClock, className: "bg-purple-soft text-purple" },
  grade_published: { icon: Megaphone, className: "bg-success-soft text-success" },
  announcement: { icon: Megaphone, className: "bg-brand-soft text-brand" },
  escalation: { icon: Siren, className: "bg-danger-soft text-danger" },
  system: { icon: Bell, className: "bg-muted text-muted-foreground" },
};

export function useNotifications() {
  const qc = useQueryClient();
  const seenIds = useRef<Set<string> | null>(null);

  const query = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api.getNotifications(),
    enabled: process.env.NEXT_PUBLIC_FULL_LMS === "true",
    refetchInterval: 25_000, // simulated realtime channel
  });

  const notifications = query.data ?? [];
  const unread = notifications.filter((n) => !n.read).length;

  // Raise toasts for newly arriving notifications
  useEffect(() => {
    if (!query.data) return;
    if (seenIds.current === null) {
      seenIds.current = new Set(query.data.map((n) => n.id));
      return;
    }
    query.data.forEach((n) => {
      if (!seenIds.current!.has(n.id)) {
        seenIds.current!.add(n.id);
        toast(n.title, { description: n.body });
      }
    });
  }, [query.data]);

  return {
    notifications, unread, isLoading: query.isLoading,
    markRead: (id: string) => api.markNotificationRead(id).then(() => qc.invalidateQueries({ queryKey: ["notifications"] })),
    markAllRead: () => api.markAllNotificationsRead().then(() => qc.invalidateQueries({ queryKey: ["notifications"] })),
    remove: (id: string) => api.deleteNotification(id).then(() => qc.invalidateQueries({ queryKey: ["notifications"] })),
  };
}

export function NotificationBell({ unreadCount }: { unreadCount: number }) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"all" | "unread">("all");
  const ref = useRef<HTMLDivElement>(null);
  const { notifications, unread, markRead, markAllRead, remove } = useNotifications();

  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const filtered = useMemo(
    () => (tab === "unread" ? notifications.filter((n) => !n.read) : notifications).slice(0, 12),
    [notifications, tab],
  );

  return (
    <div className="relative" ref={ref}>
      <button
        className="relative flex h-9 w-9 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        onClick={() => setOpen((o) => !o)}
        aria-label={`Notifications (${unread} unread)`}
      >
        <Bell className="h-[18px] w-[18px]" />
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-semibold text-white">
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.15 }}
            className="absolute right-0 z-50 mt-2 w-[380px] max-w-[calc(100vw-2rem)] overflow-hidden rounded-xl border border-border/70 bg-popover shadow-xl"
          >
            <div className="flex items-center justify-between px-4 py-3">
              <h4 className="text-sm font-semibold text-foreground">Notifications</h4>
              <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs text-brand" onClick={() => markAllRead()}>
                <CheckCheck className="h-3.5 w-3.5" /> Mark all read
              </Button>
            </div>
            <div className="px-4 pb-2">
              <Tabs value={tab} onValueChange={(v) => setTab(v as "all" | "unread")}>
                <TabsList className="h-7 w-full bg-muted p-0.5">
                  <TabsTrigger value="all" className="h-6 flex-1 text-[11px]">All</TabsTrigger>
                  <TabsTrigger value="unread" className="h-6 flex-1 text-[11px]">
                    Unread {unread > 0 && `(${unread})`}
                  </TabsTrigger>
                </TabsList>
              </Tabs>
            </div>
            <Separator />
            <ScrollArea className="h-[360px]">
              {filtered.length ? (
                filtered.map((n) => {
                  const meta = CATEGORY_META[n.category];
                  return (
                    <div
                      key={n.id}
                      className={cn(
                        "group relative flex gap-3 border-b border-border/50 px-4 py-3 transition-colors last:border-0 hover:bg-muted/50",
                        !n.read && "bg-brand-soft/20",
                      )}
                    >
                      <div className={cn("mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg", meta.className)}>
                        <meta.icon className="h-4 w-4" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <button
                          className="block w-full text-left"
                          onClick={() => { if (!n.read) markRead(n.id); if (n.link) { window.location.href = n.link; setOpen(false); } }}
                        >
                          <p className={cn("text-xs leading-tight", n.read ? "font-medium text-foreground/70" : "font-semibold text-foreground")}>
                            {n.title}
                          </p>
                          <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-muted-foreground">{n.body}</p>
                          <p className="mt-1 text-[10px] text-muted-foreground">
                            {n.courseCode ? `${n.courseCode} · ` : ""}
                            {formatDistanceToNow(new Date(n.at), { addSuffix: true })}
                          </p>
                        </button>
                      </div>
                      <div className="flex flex-col gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                        {!n.read && (
                          <button className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-brand" title="Mark as read" onClick={() => markRead(n.id)}>
                            <CheckCheck className="h-3.5 w-3.5" />
                          </button>
                        )}
                        <button className="rounded p-1 text-muted-foreground hover:bg-danger-soft hover:text-danger" title="Delete" onClick={() => remove(n.id)}>
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      {!n.read && <span className="absolute left-1.5 top-1/2 h-1.5 w-1.5 -translate-y-1/2 rounded-full bg-brand" />}
                    </div>
                  );
                })
              ) : (
                <div className="flex flex-col items-center px-4 py-10 text-center">
                  <Bell className="h-6 w-6 text-slate-300" />
                  <p className="mt-2 text-xs text-muted-foreground">You&apos;re all caught up.</p>
                </div>
              )}
            </ScrollArea>
            <Separator />
            <Link
              href="/notifications"
              onClick={() => setOpen(false)}
              className="block px-4 py-2.5 text-center text-xs font-medium text-brand transition-colors hover:bg-brand-soft/40"
            >
              Open notification center
            </Link>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export { CATEGORY_META };
