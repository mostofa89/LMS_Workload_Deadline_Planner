"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api";
import { useState } from "react";
import { Megaphone } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import type { Announcement, Course } from "@/types";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Post announcement dialog — used from the page header and the
// announcements management card. Posts locally + toast (the
// shared api layer has no announcement mutation yet).
// ============================================================

export function AnnouncementDialog({
  open, onOpenChange, courses, onPosted,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  courses: Course[];
  onPosted: (a: Announcement) => void;
}) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [courseId, setCourseId] = useState<string>("");
  const [important, setImportant] = useState(false);

  const effectiveCourseId = courseId || courses[0]?.id || "";
  const valid = title.trim().length > 2 && body.trim().length > 3 && effectiveCourseId;

  const submit = async () => {
    if (!valid) return;
    const course = courses.find((c) => c.id === effectiveCourseId);
    let record: Announcement;
    try {
      record = await api.createAnnouncement({ courseId: effectiveCourseId, title: title.trim(), body: body.trim(), pinned: important });
    } catch (e) {
      toast.error("Couldn't post the announcement", { description: errorMessage(e) });
      return;
    }
    onPosted(record);
    toast.success("Announcement posted", { description: `“${record.title}” published to ${course?.code ?? "course"}.` });
    setTitle("");
    setBody("");
    setImportant(false);
    onOpenChange(false);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-brand-soft text-brand">
              <Megaphone className="h-3.5 w-3.5" />
            </span>
            New announcement
          </DialogTitle>
          <DialogDescription>Published instantly to the selected course stream.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-1">
          <div className="space-y-1.5">
            <Label htmlFor="an-title" className="text-xs">Title</Label>
            <Input id="an-title" placeholder="e.g. Lab session moved to Thursday" value={title} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="an-body" className="text-xs">Message</Label>
            <Textarea id="an-body" rows={4} placeholder="Write the announcement body…" value={body} onChange={(e) => setBody(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 items-end gap-4">
            <div className="space-y-1.5">
              <Label className="text-xs">Course</Label>
              <CourseSelect value={effectiveCourseId} onValueChange={setCourseId} courses={courses} triggerClassName="w-full text-xs" itemClassName="text-xs" separator="—" />
            </div>
            <div className="flex items-center justify-between rounded-lg border border-border/70 px-3 py-2.5">
              <div>
                <p className="text-xs font-medium text-foreground">Mark as important</p>
                <p className="text-[10px] text-muted-foreground">Highlights for students</p>
              </div>
              <Switch checked={important} onCheckedChange={setImportant} />
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={!valid} onClick={submit}>
            Post announcement
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
