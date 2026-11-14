"use client";

// Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)

import { useState } from "react";
import {
  BookOpen, Brain, Check, Clock, Coffee, Pencil, RefreshCw, Sparkles, X,
} from "lucide-react";
import { PriorityBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import type { StudyBlock } from "@/types";
import { cn } from "@/lib/utils";
import { blockHours, fmtHour } from "./planner-utils";

const TYPE_META: Record<StudyBlock["type"], { icon: typeof Brain; label: string }> = {
  deep_work: { icon: Brain, label: "Deep work" },
  review: { icon: RefreshCw, label: "Review" },
  reading: { icon: BookOpen, label: "Reading" },
  break: { icon: Coffee, label: "Break" },
};

interface StudyBlockCardProps {
  block: StudyBlock;
  busy?: boolean;
  onAccept: (block: StudyBlock) => void;
  onDelete: (block: StudyBlock) => void;
  onEditTime: (block: StudyBlock, startTime: string, endTime: string) => void;
}

export function StudyBlockCard({ block, busy, onAccept, onDelete, onEditTime }: StudyBlockCardProps) {
  const [editOpen, setEditOpen] = useState(false);
  const [startTime, setStartTime] = useState(block.startTime);
  const [endTime, setEndTime] = useState(block.endTime);

  const isBreak = block.type === "break";
  const Icon = TYPE_META[block.type].icon;
  const hours = blockHours(block.startTime, block.endTime);

  const openEdit = () => {
    setStartTime(block.startTime);
    setEndTime(block.endTime);
    setEditOpen(true);
  };

  return (
    <div
      className={cn(
        "group relative rounded-lg border border-border/70 border-l-4 bg-card p-3 shadow-card transition-shadow hover:shadow-card-hover",
        isBreak && "border-dashed bg-muted/30",
        block.aiGenerated && !block.accepted && "bg-purple-soft/40",
      )}
      style={{ borderLeftColor: isBreak ? "#94A3B8" : block.courseColor }}
    >
      <div className="flex items-start gap-3">
        {/* Type icon tile */}
        <div
          className={cn(
            "flex h-8 w-8 shrink-0 items-center justify-center rounded-lg",
            isBreak ? "bg-muted text-muted-foreground" : "text-white",
          )}
          style={isBreak ? undefined : { background: block.courseColor }}
        >
          <Icon className="h-4 w-4" />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <p className={cn("truncate text-sm font-medium text-foreground", isBreak && "text-muted-foreground")}>
              {block.taskTitle}
            </p>
            {block.aiGenerated && (
              <span className="inline-flex items-center gap-0.5 rounded-full bg-purple-soft px-1.5 py-0.5 text-[10px] font-semibold text-purple">
                <Sparkles className="h-2.5 w-2.5" /> AI
              </span>
            )}
            {block.accepted && (
              <span className="inline-flex items-center gap-0.5 rounded-full bg-success-soft px-1.5 py-0.5 text-[10px] font-semibold text-success">
                <Check className="h-2.5 w-2.5" /> Confirmed
              </span>
            )}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3 w-3" />
              {block.startTime} – {block.endTime}
            </span>
            <span className="font-semibold text-foreground">{fmtHour(hours)}</span>
            {!isBreak && <span className="font-medium" style={{ color: block.courseColor }}>{block.courseCode}</span>}
            {!isBreak && <PriorityBadge priority={block.priority} />}
          </div>
        </div>

        {/* Actions */}
        <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 max-sm:opacity-100">
          {!block.accepted && !isBreak && (
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              className="h-7 gap-1 px-2 text-[11px] text-brand hover:bg-brand-soft hover:text-brand"
              onClick={() => onAccept(block)}
            >
              <Check className="h-3 w-3" /> Accept
            </Button>
          )}
          {!isBreak && (
            <Button
              variant="ghost"
              size="icon"
              disabled={busy}
              className="h-7 w-7 text-muted-foreground hover:text-foreground"
              onClick={openEdit}
              aria-label="Edit block time"
            >
              <Pencil className="h-3 w-3" />
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon"
            disabled={busy}
            className="h-7 w-7 text-muted-foreground hover:text-danger"
            onClick={() => onDelete(block)}
            aria-label="Remove block"
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Edit time dialog */}
      <Dialog open={editOpen} onOpenChange={setEditOpen}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Adjust schedule block</DialogTitle>
            <DialogDescription>
              {block.taskTitle} — manual time changes are kept locally and flagged for the planner.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground" htmlFor="edit-start">Start time</label>
              <Input id="edit-start" type="time" value={startTime} onChange={(e) => setStartTime(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground" htmlFor="edit-end">End time</label>
              <Input id="edit-end" type="time" value={endTime} onChange={(e) => setEndTime(e.target.value)} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setEditOpen(false)}>Cancel</Button>
            <Button
              size="sm"
              className="bg-brand text-white hover:bg-brand/90"
              onClick={() => {
                onEditTime(block, startTime, endTime);
                setEditOpen(false);
              }}
            >
              Save changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
