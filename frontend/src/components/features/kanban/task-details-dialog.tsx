"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Clock, Paperclip, Pencil, Send, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { format } from "date-fns";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { PriorityBadge } from "@/components/common/badges";
import { api, errorMessage } from "@/lib/api";
import type { KanbanTask, Priority } from "@/types";
import { useKanbanProject } from "./kanban-meta";
import { PrioritySelect, MemberSelect } from "./task-fields";

// ============================================================
// Task details dialog — checklist toggles, comment thread,
// inline edit and delete (with confirm). All changes go through
// the api layer and invalidate the board query.
// ============================================================

interface TaskDetailsDialogProps {
  task: KanbanTask | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function TaskDetailsDialog(props: TaskDetailsDialogProps) {
  if (!props.open || !props.task) return null;
  return <TaskDetailsDialogInner key={props.task.id} {...props} task={props.task} />;
}

function TaskDetailsDialogInner({ onOpenChange, task }: TaskDetailsDialogProps & { task: KanbanTask }) {
  const { project, members: TEAM_MEMBERS } = useKanbanProject();
  void project;
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [newItem, setNewItem] = useState("");
  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [editTitle, setEditTitle] = useState(task.title);
  const [editPriority, setEditPriority] = useState<Priority>(task.priority);
  const [editAssignee, setEditAssignee] = useState<string>(task.assigneeId);

  const invalidate = () => qc.invalidateQueries({ queryKey: ["kanban-tasks"] });

  const patch = useMutation({
    mutationFn: ({ id, p }: { id: string; p: Partial<KanbanTask> & { comment?: string } }) => api.updateKanbanTask(id, p),
    onSuccess: () => invalidate(),
    onError: (e) => toast.error("Couldn't update the task", { description: errorMessage(e) }),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteKanbanTask(id),
    onSuccess: () => {
      invalidate();
      toast.success("Task deleted");
      onOpenChange(false);
    },
  });

  const toggleCheck = (index: number, checked: boolean) => {
    const next = task.checklist.map((c, i) => (i === index ? { ...c, done: checked } : c));
    patch.mutate({ id: task.id, p: { checklist: next } });
  };

  const addItem = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newItem.trim()) return;
    patch.mutate({ id: task.id, p: { checklist: [...task.checklist, { text: newItem.trim(), done: false }] } });
    setNewItem("");
  };

  const addComment = () => {
    if (!comment.trim()) {
      toast.error("Comment cannot be empty");
      return;
    }
    patch.mutate({
      id: task.id,
      p: { comment: comment.trim() },
    });
    setComment("");
    toast.success("Comment added");
  };

  const saveEdit = () => {
    if (!editTitle.trim()) {
      toast.error("Title cannot be empty");
      return;
    }
    const member = TEAM_MEMBERS.find((m) => m.id === editAssignee) ?? TEAM_MEMBERS[0];
    patch.mutate({
      id: task.id,
      p: {
        title: editTitle.trim(),
        priority: editPriority,
        ...(member ? { assigneeId: member.id } : {}),
      },
    });
    setEditOpen(false);
  };

  const doneCount = task.checklist.filter((c) => c.done).length;

  return (
    <>
      <Dialog open onOpenChange={onOpenChange}>
        <DialogContent className="max-h-[85vh] overflow-y-auto scroll-slim sm:max-w-lg">
          <DialogHeader>
            <div className="flex items-center gap-2">
              <PriorityBadge priority={task.priority} />
              <span className="rounded-md bg-muted px-1.5 py-0.5 text-[11px] font-semibold text-foreground/70">
                {task.labels.map((l) => `#${l}`).join(" ")}
              </span>
            </div>
            <DialogTitle className="pt-1 text-base font-semibold text-foreground">{task.title}</DialogTitle>
            <DialogDescription className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
              <span className="inline-flex items-center gap-1">
                <CalendarDays className="h-3 w-3" /> Due {format(new Date(task.dueDate), "EEE d MMM")}
              </span>
              <span className="inline-flex items-center gap-1">
                <Clock className="h-3 w-3" /> {task.estimatedHours}h estimated
              </span>
              {task.attachments > 0 && (
                <span className="inline-flex items-center gap-1">
                  <Paperclip className="h-3 w-3" /> {task.attachments} attachment{task.attachments > 1 ? "s" : ""}
                </span>
              )}
            </DialogDescription>
          </DialogHeader>

          {task.description && (
            <p className="rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-foreground/70">{task.description}</p>
          )}

          {/* Checklist */}
          <div>
            <p className="mb-1.5 text-xs font-semibold text-foreground">
              Checklist <span className="font-normal text-muted-foreground">({doneCount}/{task.checklist.length})</span>
            </p>
            <div className="space-y-1.5">
              {task.checklist.length ? task.checklist.map((item, i) => (
                <label
                  key={`${item.text}-${i}`}
                  className="flex cursor-pointer items-center gap-2 rounded-lg border border-border/60 px-2.5 py-1.5 text-xs transition-colors hover:bg-muted/50"
                >
                  <Checkbox checked={item.done} onCheckedChange={(v) => toggleCheck(i, v === true)} />
                  <span className={item.done ? "text-muted-foreground line-through" : "text-foreground"}>{item.text}</span>
                </label>
              )) : (
                <p className="text-xs text-muted-foreground">No checklist items.</p>
              )}
            </div>
            <form onSubmit={addItem} className="mt-2 flex gap-2">
              <Input
                value={newItem} onChange={(e) => setNewItem(e.target.value)} maxLength={300}
                placeholder="New checklist item" aria-label="New checklist item" className="h-8 text-xs"
              />
              <Button type="submit" size="sm" variant="outline" className="h-8 bg-card text-xs">Add item</Button>
            </form>
          </div>

          {/* Comments */}
          <div>
            <p className="mb-1.5 text-xs font-semibold text-foreground">
              Comments <span className="font-normal text-muted-foreground">({task.comments.length})</span>
            </p>
            <div className="max-h-40 space-y-2 overflow-y-auto scroll-slim">
              {task.comments.length ? task.comments.map((c, i) => (
                <div key={i} className="rounded-lg bg-muted/50 px-3 py-2">
                  <p className="text-[11px] font-semibold text-foreground">
                    {c.author} <span className="font-normal text-muted-foreground">· {format(new Date(c.at), "d MMM, HH:mm")}</span>
                  </p>
                  <p className="mt-0.5 text-xs text-foreground/70">{c.text}</p>
                </div>
              )) : (
                <p className="text-xs text-muted-foreground">No comments yet.</p>
              )}
            </div>
            <div className="mt-2 flex gap-2">
              <Input
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Write a comment…"
                aria-label="Write a comment"
                onKeyDown={(e) => { if (e.key === "Enter") addComment(); }}
                className="h-8 text-xs"
              />
              <Button size="sm" className="h-8 bg-brand text-white hover:bg-brand/90" onClick={addComment} aria-label="Send comment">
                <Send className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>

          {/* Actions */}
          <div className="flex items-center justify-between border-t border-border/60 pt-3">
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5 bg-card"
              onClick={() => setEditOpen(true)}
            >
              <Pencil className="h-3.5 w-3.5" /> Edit
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="gap-1.5 bg-card text-danger hover:bg-danger-soft hover:text-danger"
              onClick={() => setDeleteOpen(true)}
            >
              <Trash2 className="h-3.5 w-3.5" /> Delete
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* Edit dialog */}
      <Dialog open={editOpen} onOpenChange={setEditOpen}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle className="text-sm font-semibold">Edit task</DialogTitle>
            <DialogDescription>Update the title, priority or assignee.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 py-1">
            <div className="grid gap-1.5">
              <Label className="text-xs">Title</Label>
              <Input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} className="text-xs" />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="grid gap-1.5">
                <Label className="text-xs">Priority</Label>
                <PrioritySelect value={editPriority} onChange={setEditPriority} />
              </div>
              <div className="grid gap-1.5">
                <Label className="text-xs">Assignee</Label>
                <MemberSelect value={editAssignee} onChange={setEditAssignee} members={TEAM_MEMBERS} />
              </div>
            </div>
          </div>
          <DialogFooter className="gap-2">
            <Button variant="outline" className="bg-card" onClick={() => setEditOpen(false)}>Cancel</Button>
            <Button className="bg-brand text-white hover:bg-brand/90" onClick={saveEdit}>Save changes</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete confirm */}
      <AlertDialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this task?</AlertDialogTitle>
            <AlertDialogDescription>
              &quot;{task.title}&quot; will be permanently removed from the board, including its checklist and comments.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-danger text-white hover:bg-red-600"
              onClick={(e) => { e.preventDefault(); remove.mutate(task.id); }}
            >
              Delete task
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
