"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useDeferredValue, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, type DirectoryUser } from "@/lib/api";
import { MessageSquarePlus, Send } from "lucide-react";
import { toast } from "sonner";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { SearchInput } from "@/components/common/search-input";
import { DialogActions } from "@/components/common/dialog-actions";
import { FormError } from "@/components/common/form-error";

// ============================================================
// Compose dialog — pick a recipient from the directory
// (searchable mock), add a subject and message.
// ============================================================

const AVATAR = ["#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"];
type Person = DirectoryUser & { color: string; hint: string };

interface ComposeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function ComposeDialog(props: ComposeDialogProps) {
  if (!props.open) return null;
  return <ComposeDialogInner {...props} />;
}

function ComposeDialogInner({ onOpenChange }: ComposeDialogProps) {
  const [query, setQuery] = useState("");
  const qc = useQueryClient();
  const [recipient, setRecipient] = useState<Person | null>(null);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);

  const q = useDeferredValue(query.trim());
  const dirQ = useQuery({ queryKey: ["directory", q], queryFn: () => api.getDirectory(q) });
  const results: Person[] = useMemo(
    () => (dirQ.data ?? []).map((p, i) => ({ ...p, color: AVATAR[i % AVATAR.length], hint: p.role })),
    [dirQ.data],
  );
  const start = useMutation({
    mutationFn: () => api.startConversation([recipient!.id], subject.trim(), message.trim()),
    onSuccess: () => {
      toast.success("Message sent", { description: `To ${recipient!.name}` });
      void qc.invalidateQueries({ queryKey: ["conversations"] });
      onOpenChange(false);
    },
    onError: (e) => setError(errorMessage(e, "Couldn't send the message.")),
  });

  const send = () => {
    if (!recipient) return setError("Please pick a recipient from the directory.");
    if (!message.trim()) return setError("Please write a message.");
    start.mutate();
  };

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-sm font-semibold">
            <MessageSquarePlus className="h-4 w-4 text-brand" /> New message
          </DialogTitle>
          <DialogDescription>Reach instructors, TAs, teammates or support.</DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 py-1">
          <div className="grid gap-1.5">
            <Label className="text-xs">Recipient</Label>
            {recipient ? (
              <div className="flex items-center justify-between rounded-lg border border-border/70 px-2.5 py-1.5">
                <span className="flex items-center gap-2">
                  <Avatar className="h-6 w-6">
                    <AvatarFallback className="text-[9px] font-bold text-white" style={{ backgroundColor: recipient.color }}>
                      {recipient.initials}
                    </AvatarFallback>
                  </Avatar>
                  <span className="text-xs">
                    <span className="font-semibold text-foreground">{recipient.name}</span>{" "}
                    <span className="text-muted-foreground">· {recipient.hint}</span>
                  </span>
                </span>
                <Button variant="ghost" size="sm" className="h-6 text-[11px] text-muted-foreground" onClick={() => setRecipient(null)}>
                  Change
                </Button>
              </div>
            ) : (
              <>
                <SearchInput value={query} onChange={setQuery} placeholder="Search the directory…" size="sm" />
                <div className="max-h-32 overflow-y-auto rounded-lg border border-border/60 scroll-slim">
                  {results.map((p) => (
                    <button
                      key={p.id}
                      className={cn(
                        "flex w-full items-center gap-2 px-2.5 py-1.5 text-left transition-colors hover:bg-muted/60",
                        "border-b border-border/40 last:border-0",
                      )}
                      onClick={() => { setRecipient(p); setError(null); }}
                    >
                      <Avatar className="h-6 w-6">
                        <AvatarFallback className="text-[9px] font-bold text-white" style={{ backgroundColor: p.color }}>
                          {p.initials}
                        </AvatarFallback>
                      </Avatar>
                      <span className="min-w-0">
                        <span className="block truncate text-xs font-medium text-foreground">{p.name}</span>
                        <span className="block truncate text-[10px] text-muted-foreground">{p.hint}</span>
                      </span>
                    </button>
                  ))}
                  {results.length === 0 && <p className="px-2.5 py-2 text-xs text-muted-foreground">{dirQ.isLoading ? "Searching…" : "No matches."}</p>}
                </div>
              </>
            )}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="m-subject" className="text-xs">Subject (optional)</Label>
            <Input id="m-subject" value={subject} placeholder="e.g. Question about the lab report" onChange={(e) => { setSubject(e.target.value); setError(null); }} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="m-body" className="text-xs">Message</Label>
            <Textarea id="m-body" value={message} className="min-h-[80px] text-xs" placeholder="Write your message…" onChange={(e) => { setMessage(e.target.value); setError(null); }} />
          </div>
          <FormError error={error} />
        </div>

        <DialogActions onCancel={() => onOpenChange(false)} onConfirm={send} disabled={start.isPending}><Send className="h-3.5 w-3.5" /> Send</DialogActions>
      </DialogContent>
    </Dialog>
  );
}
