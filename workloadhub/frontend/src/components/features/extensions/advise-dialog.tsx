"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { MessageSquarePlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { api, errorMessage } from "@/lib/api";
import type { ExtensionRequest } from "@/types";

// ============================================================
// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
// Advisory review by an Academic Advisor (own advisees) or the Help Desk (disputed requests).
// The review is recorded on the request's history and sent to the reviewing instructors and
// coordinators; it never approves or rejects (POST /api/v1/app/extensions/{id}/advise).
// ============================================================

type Recommendation = "support" | "oppose" | "info";

export function AdviseExtensionDialog({ request, queryKey }: { request: ExtensionRequest; queryKey: string[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [rec, setRec] = useState<Recommendation>("support");
  const [comment, setComment] = useState("");
  const save = useMutation({
    mutationFn: () => api.adviseExtension(request.id, rec, comment.trim()),
    onSuccess: () => {
      toast.success("Review recorded", { description: "The course staff deciding this request were notified." });
      setOpen(false);
      setComment("");
      void qc.invalidateQueries({ queryKey });
    },
    onError: (e) => toast.error("Couldn't record the review", { description: errorMessage(e) }),
  });
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" className="h-7 gap-1 bg-card px-2.5 text-[11px]" aria-label={`Add a review for ${request.studentName}`}>
          <MessageSquarePlus className="h-3 w-3" /> Add review
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Review extension request</DialogTitle>
          <DialogDescription>
            {request.studentName} · {request.assignmentTitle} ({request.courseCode}). Your review is recorded and shared with the
            staff who decide; it does not approve or reject the request.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (comment.trim().length < 5) {
              toast.error("Add a comment of at least 5 characters.");
              return;
            }
            save.mutate();
          }}
        >
          <div className="grid gap-1.5">
            <Label className="text-xs">Recommendation</Label>
            <Select value={rec} onValueChange={(v) => setRec(v as Recommendation)}>
              <SelectTrigger className="h-9 text-sm" aria-label="Recommendation"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="support">Support the request</SelectItem>
                <SelectItem value="oppose">Do not support</SelectItem>
                <SelectItem value="info">Context only</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="advise-comment" className="text-xs">Comment</Label>
            <Textarea id="advise-comment" value={comment} onChange={(e) => setComment(e.target.value)} rows={4} maxLength={2000} className="text-sm" />
          </div>
          <div className="flex justify-end">
            <Button type="submit" size="sm" className="bg-brand text-white hover:bg-brand/90" disabled={save.isPending}>
              {save.isPending ? "Saving…" : "Record review"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
