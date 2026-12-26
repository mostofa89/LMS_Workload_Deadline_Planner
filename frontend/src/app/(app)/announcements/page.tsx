"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, CalendarClock, ChevronDown, ChevronUp, Megaphone, Pin, Plus } from "lucide-react";
import { toast } from "sonner";
import { format } from "date-fns";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/page-header";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import type { Announcement } from "@/types";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";
import { FormError } from "@/components/common/form-error";

// ============================================================
// /announcements — course / department / institutional feed
// with importance highlighting, pinning, scheduling and an
// instructor-only composer.
// ============================================================

type ScopeTab = "all" | "important" | "course" | "department" | "institutional";

const SCOPE_META: Record<Announcement["scope"], { tone: "brand" | "info" | "purple"; label: string }> = {
  course: { tone: "brand", label: "Course" },
  department: { tone: "info", label: "Department" },
  institutional: { tone: "purple", label: "Institutional" },
};

function AnnouncementCard({ a }: { a: Announcement }) {
  const [expanded, setExpanded] = useState(false);
  const meta = SCOPE_META[a.scope];
  const important = a.priority === "important";

  return (
    <Card
      className={[
        "rounded-xl shadow-card transition-all hover:shadow-card-hover",
        important ? "border-danger/40 border-l-4 border-l-danger" : "border-border/70",
        a.pinned && !important ? "border-l-4 border-l-brand" : "",
      ].join(" ")}
    >
      <CardContent className="p-4">
        <div className="flex flex-wrap items-center gap-2">
          {a.pinned && <Pin className="h-3.5 w-3.5 text-brand" />}
          <StatusBadge tone={meta.tone}>
            {meta.label}
            {a.scope === "course" && a.courseCode ? ` · ${a.courseCode}` : ""}
          </StatusBadge>
          {important && <StatusBadge tone="danger">Important</StatusBadge>}
          {a.scheduledFor && (
            <StatusBadge tone="warning">
              <CalendarClock className="h-3 w-3" /> Scheduled for {format(new Date(a.scheduledFor), "d MMM, HH:mm")}
            </StatusBadge>
          )}
          <span className="ml-auto text-[10px] text-muted-foreground">{format(new Date(a.at), "EEE d MMM · HH:mm")}</span>
        </div>

        <h3 className="mt-2 text-sm font-semibold text-foreground">{a.title}</h3>
        <p className="text-[11px] text-muted-foreground">{a.author}</p>

        <p className={`mt-2 text-xs leading-relaxed text-foreground/70 ${expanded ? "" : "line-clamp-2"}`}>{a.body}</p>
        <button
          className="mt-1 flex items-center gap-1 text-[11px] font-medium text-brand hover:underline"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          {expanded ? <>Show less <ChevronUp className="h-3 w-3" /></> : <>Read more <ChevronDown className="h-3 w-3" /></>}
        </button>
      </CardContent>
    </Card>
  );
}

export default function AnnouncementsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const announcementsQuery = useQuery({ queryKey: ["announcements"], queryFn: () => api.getAnnouncements() });

  const [tab, setTab] = useState<ScopeTab>("all");
  const [composeOpen, setComposeOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [scope, setScope] = useState<Announcement["scope"]>("course");
  const [courseCode, setCourseCode] = useState("");
  const [important, setImportant] = useState(false);
  const [scheduleDate, setScheduleDate] = useState("");
  const [error, setError] = useState<string | null>(null);

  const isInstructor = user?.role === "instructor";

  const filtered = useMemo(() => {
    const list = announcementsQuery.data ?? [];
    const byTab = list.filter((a) => {
      if (tab === "all") return true;
      if (tab === "important") return a.priority === "important";
      return a.scope === tab;
    });
    return [...byTab].sort((a, b) => {
      const pinned = Number(b.pinned ?? false) - Number(a.pinned ?? false);
      if (pinned !== 0) return pinned;
      return new Date(b.at).getTime() - new Date(a.at).getTime();
    });
  }, [announcementsQuery.data, tab]);
  const paged = usePagination(filtered, tab);

  const counts = useMemo(() => {
    const list = announcementsQuery.data ?? [];
    return {
      all: list.length,
      important: list.filter((a) => a.priority === "important").length,
      course: list.filter((a) => a.scope === "course").length,
      department: list.filter((a) => a.scope === "department").length,
      institutional: list.filter((a) => a.scope === "institutional").length,
    };
  }, [announcementsQuery.data]);

  const publish = () => {
    if (!title.trim()) return setError("Please enter a title.");
    if (body.trim().length < 10) return setError("Please write the announcement body (at least 10 characters).");
    if (scope === "course" && !courseCode.trim()) return setError("Course announcements need a course code.");

    const record: Announcement = {
      id: `an-local-${Date.now()}`,
      title: title.trim(),
      body: body.trim(),
      author: user?.name ?? "You",
      scope,
      courseCode: scope === "course" ? courseCode.trim().toUpperCase() : undefined,
      at: new Date().toISOString(),
      priority: important ? "important" : "normal",
      scheduledFor: scheduleDate ? new Date(`${scheduleDate}T09:00:00`).toISOString() : undefined,
    };
    qc.setQueryData<Announcement[]>(["announcements"], (old) => [record, ...(old ?? [])]);
    toast.success(record.scheduledFor ? "Announcement scheduled" : "Announcement published", {
      description: `"${record.title}"`,
    });
    setComposeOpen(false);
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Announcements"
        subtitle="Institutional, department and course-wide updates in one feed."
        actions={
          isInstructor ? (
            <Button className="bg-brand text-white hover:bg-brand/90" onClick={() => setComposeOpen(true)}>
              <Plus className="h-4 w-4" /> New announcement
            </Button>
          ) : undefined
        }
      />

      <Tabs value={tab} onValueChange={(v) => setTab(v as ScopeTab)}>
        <TabsList className="h-9 w-full justify-start overflow-x-auto bg-muted/70 p-1 scroll-slim sm:w-auto">
          <TabsTrigger value="all" className="gap-1 text-xs">All <span className="text-[10px] text-muted-foreground">({counts.all})</span></TabsTrigger>
          <TabsTrigger value="important" className="gap-1 text-xs">Important <span className="text-[10px] text-muted-foreground">({counts.important})</span></TabsTrigger>
          <TabsTrigger value="course" className="gap-1 text-xs">Course <span className="text-[10px] text-muted-foreground">({counts.course})</span></TabsTrigger>
          <TabsTrigger value="department" className="gap-1 text-xs">Department <span className="text-[10px] text-muted-foreground">({counts.department})</span></TabsTrigger>
          <TabsTrigger value="institutional" className="gap-1 text-xs">Institutional <span className="text-[10px] text-muted-foreground">({counts.institutional})</span></TabsTrigger>
        </TabsList>
      </Tabs>

      {announcementsQuery.isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-28 animate-pulse rounded-xl bg-muted/60" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Megaphone}
          title="No announcements here"
          description="Nothing matches this filter right now. Check the other tabs for updates."
        />
      ) : (
        <div>
          <div className="grid gap-3 lg:grid-cols-2">
            {paged.items.map((a) => <AnnouncementCard key={a.id} a={a} />)}
          </div>
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="announcements" />
        </div>
      )}

      {/* Instructor composer */}
      <Dialog open={composeOpen} onOpenChange={setComposeOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
              <Megaphone className="h-4 w-4 text-brand" /> New announcement
            </DialogTitle>
            <DialogDescription>Published instantly unless you schedule it for later.</DialogDescription>
          </DialogHeader>

          <div className="grid gap-3 py-1">
            <div className="grid gap-1.5">
              <Label htmlFor="an-title" className="text-xs">Title</Label>
              <Input id="an-title" value={title} placeholder="e.g. Lab session moved to Thursday" onChange={(e) => { setTitle(e.target.value); setError(null); }} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="an-body" className="text-xs">Body</Label>
              <Textarea id="an-body" value={body} className="min-h-[80px] text-xs" placeholder="What should students know?" onChange={(e) => { setBody(e.target.value); setError(null); }} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="grid gap-1.5">
                <Label className="text-xs">Scope</Label>
                <Select value={scope} onValueChange={(v) => setScope(v as Announcement["scope"])}>
                  <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="course">Course</SelectItem>
                    <SelectItem value="department">Department</SelectItem>
                    <SelectItem value="institutional">Institutional</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="an-course" className="text-xs">
                  Course code {scope !== "course" && <span className="font-normal text-muted-foreground">(optional)</span>}
                </Label>
                <Input id="an-course" value={courseCode} placeholder="CS-4021" disabled={scope !== "course"} onChange={(e) => setCourseCode(e.target.value)} />
              </div>
            </div>
            <div className="grid grid-cols-2 items-end gap-3">
              <div className="grid gap-1.5">
                <Label htmlFor="an-schedule" className="text-xs">
                  <CalendarClock className="mr-1 inline h-3 w-3" /> Schedule for <span className="font-normal text-muted-foreground">(optional)</span>
                </Label>
                <Input id="an-schedule" type="date" value={scheduleDate} onChange={(e) => setScheduleDate(e.target.value)} />
              </div>
              <div className="flex items-center gap-2 rounded-lg border border-border/70 px-3 py-2">
                <Switch id="an-important" checked={important} onCheckedChange={setImportant} />
                <Label htmlFor="an-important" className="text-xs">Mark as important</Label>
              </div>
            </div>
            <FormError error={error} />
          </div>

          <DialogFooter className="gap-2">
            <Button variant="outline" className="bg-card" onClick={() => setComposeOpen(false)}>Cancel</Button>
            <Button className="bg-brand text-white hover:bg-brand/90" onClick={publish}>
              <Building2 className="h-3.5 w-3.5" /> {scheduleDate ? "Schedule" : "Publish"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
