"use client";

// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { StatusBadge, ROLE_TONES } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { ArrowUpRight, Send, UserCheck } from "lucide-react";
import { STATUS_LABELS, STATUS_TONES, TICKET_STATUSES } from "./support-shared";
import { timeAgo, initialsOf } from "@/components/features/instructor/instructor-shared";
import type { SupportTicket } from "@/types";

// ============================================================
// Support — selected ticket detail: conversation, reply,
// status control, escalation. No academic data can be changed.
// ============================================================

export function TicketDetail({
  ticket,
  agentName,
}: {
  ticket: SupportTicket;
  agentName: string;
}) {
  const queryClient = useQueryClient();
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["tickets"] });

  const replyMut = useMutation({
    mutationFn: (text: string) => api.replyTicket(ticket.id, text),
    onSuccess: () => {
      invalidate();
      toast.success("Reply sent", { description: `${ticket.userName} will be notified.` });
    },
    onError: () => toast.error("Could not send the reply. Please try again."),
  });

  const statusMut = useMutation({
    mutationFn: (status: SupportTicket["status"]) => api.updateTicketStatus(ticket.id, status),
    onSuccess: (updated) => {
      invalidate();
      toast.success("Ticket status updated", {
        description: `${ticket.id} is now ${STATUS_LABELS[updated?.status ?? "open"].toLowerCase()}.`,
      });
    },
    onError: () => toast.error("Could not update the ticket status."),
  });

  const escalate = () => {
    statusMut.mutate("escalated");
    toast.info("Ticket escalated", {
      description: `${ticket.id} routed to the ${ticket.category === "extension_dispute" ? "course coordinator" : "Tier 3"} queue.`,
    });
  };

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="border-b border-border/70 pb-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-semibold text-brand">{ticket.id}</span>
              <StatusBadge tone={STATUS_TONES[ticket.status]}>{STATUS_LABELS[ticket.status]}</StatusBadge>
              <StatusBadge tone={ROLE_TONES[ticket.userRole]}>{ticket.userRole}</StatusBadge>
            </div>
            <h3 className="mt-1 text-sm font-semibold text-foreground">{ticket.subject}</h3>
            <p className="text-[11px] text-muted-foreground">
              {ticket.userName} · opened {timeAgo(ticket.createdAt)} · updated {timeAgo(ticket.updatedAt)}
            </p>
          </div>
          <span className="inline-flex items-center gap-1 rounded-full bg-info-soft px-2 py-0.5 text-[11px] font-medium text-info">
            <UserCheck className="h-3 w-3" />
            Assigned to: {ticket.assignee}
          </span>
        </div>
      </div>

      {/* Description */}
      <p className="mt-3 rounded-lg bg-muted/60 p-3 text-xs leading-relaxed text-foreground">
        {ticket.description}
      </p>

      {/* Conversation */}
      <div className="mt-4 flex-1 space-y-3 overflow-y-auto scroll-slim pr-1" style={{ maxHeight: 320 }}>
        {ticket.conversation.map((msg, i) => {
          const mine = msg.role === "support";
          return (
            <div key={i} className={cn("flex gap-2.5", mine && "flex-row-reverse")}>
              <span
                className={cn(
                  "flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold",
                  mine ? "bg-brand text-white" : "bg-muted text-foreground",
                )}
              >
                {initialsOf(msg.author)}
              </span>
              <div className={cn("max-w-[80%] rounded-xl px-3 py-2", mine ? "bg-brand-soft" : "bg-muted/70")}>
                <p className="flex items-center gap-2 text-[10px] font-medium text-muted-foreground">
                  {msg.author}
                  <span className="font-normal">{timeAgo(msg.at)}</span>
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-foreground">{msg.text}</p>
              </div>
            </div>
          );
        })}
      </div>

      {/* Reply */}
      <form
        className="mt-4 border-t border-border/70 pt-3"
        onSubmit={(e) => {
          e.preventDefault();
          const textarea = (e.currentTarget.elements.namedItem("reply") as HTMLTextAreaElement | null);
          const text = textarea?.value.trim() ?? "";
          if (!text) {
            toast.error("Write a reply before sending");
            return;
          }
          if (textarea) textarea.value = "";
          replyMut.mutate(text);
        }}
      >
        <label htmlFor="reply" className="sr-only">Reply</label>
        <Textarea
          id="reply"
          name="reply"
          rows={3}
          placeholder={`Reply to ${ticket.userName.split(" ")[0]}… (support actions only — academic records stay untouched)`}
          className="bg-card text-xs"
        />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Select value={ticket.status} onValueChange={(v: SupportTicket["status"]) => statusMut.mutate(v)}>
            <SelectTrigger className="h-8 w-[150px] bg-card text-xs" aria-label="Change ticket status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {TICKET_STATUSES.map((s) => (
                <SelectItem key={s} value={s} className="text-xs">{STATUS_LABELS[s]}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 gap-1.5 bg-card text-xs"
            disabled={statusMut.isPending || ticket.status === "escalated"}
            onClick={escalate}
          >
            <ArrowUpRight className="h-3.5 w-3.5" />
            Escalate
          </Button>
          <Button
            type="submit"
            size="sm"
            className="ml-auto h-8 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
            disabled={replyMut.isPending}
          >
            <Send className="h-3.5 w-3.5" />
            {replyMut.isPending ? "Sending…" : "Send reply"}
          </Button>
        </div>
      </form>
    </div>
  );
}
