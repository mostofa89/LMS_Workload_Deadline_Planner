"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { FormDialogActions } from "@/components/common/dialog-actions";
import { FormError } from "@/components/common/form-error";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, errorMessage } from "@/lib/api";

// ============================================================
// "New board" dialog — a student starts a board for a group project and
// adds teammates from the same section by email.
// ============================================================

export function NewBoardDialog({ onClose, onCreated }: { onClose: () => void; onCreated: (id: string) => void }) {
  const qc = useQueryClient();
  const sections = useQuery({ queryKey: ["board-sections"], queryFn: api.getBoardSections });
  const [title, setTitle] = useState("");
  const [chosen, setChosen] = useState("");
  const [emails, setEmails] = useState("");
  const [error, setError] = useState<string | null>(null);
  const sectionId = chosen || sections.data?.[0]?.id || "";

  const create = useMutation({
    mutationFn: () => api.createBoard(sectionId, title.trim(), emails.split(/[\s,;]+/).filter(Boolean)),
    onSuccess: async (board) => {
      await qc.invalidateQueries({ queryKey: ["kanban-projects"] });
      toast.success("Board created");
      onCreated(board.id);
      onClose();
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return setError("Please enter a project name.");
    if (!sectionId) return setError("You need to be enrolled in a course section first.");
    setError(null);
    create.mutate();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="text-sm font-semibold">New project board</DialogTitle>
          <DialogDescription>You can add teammates from the same section.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="board-title" className="text-xs">Project name</Label>
            <Input id="board-title" value={title} maxLength={160} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="board-section" className="text-xs">Course section</Label>
            <select
              id="board-section" value={sectionId} onChange={(e) => setChosen(e.target.value)}
              className="h-9 rounded-md border border-border bg-card px-2 text-sm text-foreground"
            >
              {(sections.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.course} · section {s.section} · {s.term}</option>)}
            </select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="board-emails" className="text-xs">Teammates&apos; emails <span className="font-normal text-muted-foreground">(optional)</span></Label>
            <Textarea id="board-emails" rows={3} value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="One per line" />
          </div>
          <FormError error={error} />
          <FormDialogActions onCancel={onClose} disabled={create.isPending || sections.isLoading}>
            {create.isPending ? "Creating…" : "Create board"}
          </FormDialogActions>
        </form>
      </DialogContent>
    </Dialog>
  );
}
