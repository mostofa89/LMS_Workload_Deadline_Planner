"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { CalendarDays, Clock, ListChecks, MessageSquare, Paperclip } from "lucide-react";
import { Progress } from "@/components/ui/progress";
import { PriorityBadge } from "@/components/common/badges";
import { cn } from "@/lib/utils";
import { format } from "date-fns";
import type { KanbanTask } from "@/types";

// ============================================================
// Task card — sortable via dnd-kit; click opens the details
// dialog (handled by the board through onOpen).
// ============================================================

export function TaskCard({
  task, onOpen, overlay = false,
}: {
  task: KanbanTask;
  onOpen?: (task: KanbanTask) => void;
  overlay?: boolean;
}) {
  const sortable = useSortable({ id: task.id, data: { column: task.column }, disabled: overlay });
  const style = overlay ? undefined : { transform: CSS.Transform.toString(sortable.transform), transition: sortable.transition };

  const done = task.checklist.filter((c) => c.done).length;
  const pct = task.checklist.length ? Math.round((done / task.checklist.length) * 100) : 0;
  const overdue = task.column !== "completed" && new Date(task.dueDate).getTime() < Date.now();

  return (
    <div
      ref={overlay ? undefined : sortable.setNodeRef}
      style={style}
      {...(overlay ? {} : sortable.attributes)}
      {...(overlay ? {} : sortable.listeners)}
      onClick={overlay ? undefined : () => onOpen?.(task)}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (!overlay && e.key === "Enter") onOpen?.(task); }}
      aria-label={`Task: ${task.title}`}
      className={cn(
        "group rounded-lg border border-border/70 bg-card p-3 text-left shadow-card transition-all",
        !overlay && "cursor-grab hover:shadow-card-hover hover:border-brand/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 active:cursor-grabbing",
        overlay && "rotate-2 shadow-xl ring-2 ring-brand/30",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold leading-snug text-foreground">{task.title}</p>
        <PriorityBadge priority={task.priority} />
      </div>

      {task.labels.length > 0 && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {task.labels.map((l) => (
            <span key={l} className="rounded-full border border-border px-1.5 py-px text-[10px] text-muted-foreground">
              {l}
            </span>
          ))}
        </div>
      )}

      {task.checklist.length > 0 && (
        <div className="mt-2 flex items-center gap-1.5">
          <ListChecks className="h-3 w-3 shrink-0 text-muted-foreground" />
          <Progress value={pct} className="h-1 flex-1" />
          <span className="text-[10px] font-medium text-muted-foreground">{done}/{task.checklist.length}</span>
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-muted-foreground">
        <span
          className={cn(
            "inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 font-medium",
            overdue ? "bg-danger-soft text-danger" : "bg-muted text-foreground/70",
          )}
        >
          <CalendarDays className="h-2.5 w-2.5" />
          {overdue ? "Overdue · " : ""}
          {format(new Date(task.dueDate), "d MMM")}
        </span>
        <span className="inline-flex items-center gap-1">
          <Clock className="h-2.5 w-2.5" /> {task.estimatedHours}h
        </span>
        {task.comments.length > 0 && (
          <span className="inline-flex items-center gap-1">
            <MessageSquare className="h-2.5 w-2.5" /> {task.comments.length}
          </span>
        )}
        {task.attachments > 0 && (
          <span className="inline-flex items-center gap-1">
            <Paperclip className="h-2.5 w-2.5" /> {task.attachments}
          </span>
        )}
        <span className="ml-auto inline-flex items-center gap-1.5">
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-brand-soft text-[9px] font-bold text-brand">
            {task.assigneeInitials}
          </span>
          <span className="max-w-[72px] truncate">{task.assigneeName.split(" ")[0]}</span>
        </span>
      </div>
    </div>
  );
}
