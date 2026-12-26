"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorMessage } from "@/lib/api";
import type { KanbanTask, Priority } from "@/types";
import { useKanbanProject } from "./kanban-meta";
import { DialogActions } from "@/components/common/dialog-actions";
import { PrioritySelect, MemberSelect } from "./task-fields";
import { FormError } from "@/components/common/form-error";

// ============================================================
// "Add task" dialog — title, assignee, due date, estimated
// hours, priority and labels. Creates via api.createKanbanTask.
// ============================================================

interface AddTaskDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  defaultColumn?: KanbanTask["column"];
}

export function AddTaskDialog(props: AddTaskDialogProps) {
  if (!props.open) return null;
  return <AddTaskDialogInner {...props} />;
}

function AddTaskDialogInner({ onOpenChange, defaultColumn = "todo" }: AddTaskDialogProps) {
  const { project, members: TEAM_MEMBERS } = useKanbanProject();
  void project;
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [dueDate, setDueDate] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 3);
    return d.toISOString().slice(0, 10);
  });
  const [hours, setHours] = useState("3");
  const [priority, setPriority] = useState<Priority>("medium");
  const [labels, setLabels] = useState("");
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: (task: Omit<KanbanTask, "id">) => api.createKanbanTask(task),
    onSuccess: (t) => {
      qc.invalidateQueries({ queryKey: ["kanban-tasks"] });
      toast.success("Task created", { description: `"${t.title}" added to the board.` });
      onOpenChange(false);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = () => {
    if (!title.trim()) return setError("Please enter a task title.");
    if (!dueDate) return setError("Please pick a due date.");
    const hoursNum = Number(hours);
    if (!hoursNum || hoursNum <= 0) return setError("Estimated hours must be a positive number.");
    const member = TEAM_MEMBERS.find((m) => m.id === assigneeId) ?? TEAM_MEMBERS[0];

    create.mutate({
      column: defaultColumn,
      projectId: project?.id ?? "",
      title: title.trim(),
      assigneeId: member?.id ?? "",
      assigneeName: member?.name ?? "Unassigned",
      assigneeInitials: member?.initials ?? "–",
      dueDate: new Date(`${dueDate}T18:00:00`).toISOString(),
      estimatedHours: hoursNum,
      priority,
      labels: labels.split(",").map((l) => l.trim()).filter(Boolean),
      checklist: [],
      comments: [],
      attachments: 0,
    });
  };

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
            <Plus className="h-4 w-4 text-brand" /> Add task
          </DialogTitle>
          <DialogDescription>New tasks land in the first column of the sprint board.</DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-1">
          <div className="grid gap-1.5">
            <Label htmlFor="task-title" className="text-xs">Title</Label>
            <Input
              id="task-title" value={title} placeholder="e.g. Add push notification opt-in"
              onChange={(e) => { setTitle(e.target.value); setError(null); }}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label className="text-xs">Assignee</Label>
              <MemberSelect value={assigneeId} onChange={setAssigneeId} members={TEAM_MEMBERS} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="task-due" className="text-xs">Due date</Label>
              <Input id="task-due" type="date" value={dueDate} onChange={(e) => { setDueDate(e.target.value); setError(null); }} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="task-hours" className="text-xs">Estimated hours</Label>
              <Input
                id="task-hours" type="number" min="0.5" step="0.5" value={hours}
                onChange={(e) => { setHours(e.target.value); setError(null); }}
              />
            </div>
            <div className="grid gap-1.5">
              <Label className="text-xs">Priority</Label>
              <PrioritySelect value={priority} onChange={setPriority} />
            </div>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="task-labels" className="text-xs">Labels <span className="font-normal text-muted-foreground">(comma separated)</span></Label>
            <Input id="task-labels" value={labels} placeholder="frontend, PWA" onChange={(e) => setLabels(e.target.value)} />
          </div>
          <FormError error={error} />
        </div>

        <DialogActions onCancel={() => onOpenChange(false)} onConfirm={submit} disabled={create.isPending}>{create.isPending ? "Creating…" : "Create task"}</DialogActions>
      </DialogContent>
    </Dialog>
  );
}
