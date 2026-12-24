"use client";

// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)

import { motion } from "framer-motion";
import { ArrowRight, CalendarClock, ChevronDown, ChevronUp, FileText, History } from "lucide-react";
import { useState } from "react";
import { StatusBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { formatDateTime, formatRelative } from "@/components/features/assignments/shared";
import type { ExtensionRequest, ExtensionStatus, Role } from "@/types";

// ============================================================
// Extensions module — shared status badge, meta & history
// timeline (used by student + instructor cards).
// ============================================================

export const EXTENSION_STATUS_TONES: Record<
  ExtensionStatus,
  { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }
> = {
  pending: { tone: "warning", label: "Pending" },
  approved: { tone: "success", label: "Approved" },
  rejected: { tone: "danger", label: "Rejected" },
  withdrawn: { tone: "neutral", label: "Withdrawn" },
  counter_offered: { tone: "purple", label: "Counter-offer" },
};

export function ExtensionStatusBadge({ status, className }: { status: ExtensionStatus; className?: string }) {
  const s = EXTENSION_STATUS_TONES[status];
  return (
    <StatusBadge tone={s.tone} className={className}>
      {s.label}
    </StatusBadge>
  );
}

export function RoleBadge({ role, className }: { role: Role; className?: string }) {
  const labels: Partial<Record<Role, string>> = {
    instructor: "Instructor",
    teaching_assistant: "TA",
    coordinator: "Coordinator",
    student: "Student",
  };
  return (
    <span className={`inline-flex items-center rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground ${className ?? ""}`}>
      {labels[role] ?? role}
    </span>
  );
}

/** Expandable vertical timeline of extension request events. */
export function ExtensionHistoryTimeline({
  history, defaultOpen = false,
}: {
  history: ExtensionRequest["history"];
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);

  if (history.length === 0) return null;

  return (
    <div>
      <Button
        variant="ghost"
        size="sm"
        className="-ml-1.5 h-7 gap-1.5 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <History className="h-3.5 w-3.5" />
        History ({history.length})
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
      </Button>

      {open && (
        <motion.ol
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: "auto" }}
          transition={{ duration: 0.25, ease: "easeOut" }}
          className="relative ml-2 space-y-3 border-l border-border/80 pl-4 pt-1 overflow-hidden"
        >
          {history.map((h, i) => (
            <li key={i} className="relative">
              <span
                className={`absolute -left-[21.5px] top-1 h-2.5 w-2.5 rounded-full border-2 border-card ${
                  i === history.length - 1 ? "bg-brand" : "bg-muted-foreground/30"
                }`}
                aria-hidden
              />
              <p className="text-[11px] font-medium leading-snug text-foreground">{h.event}</p>
              <p className="text-[10px] text-muted-foreground">
                {h.actor} · {formatDateTime(h.at)} ({formatRelative(h.at)})
              </p>
            </li>
          ))}
        </motion.ol>
      )}
    </div>
  );
}

/** "Original: <date> -> Requested: <date>" row. */
export function DeadlineChange({ request, className }: { request: ExtensionRequest; className: string }) {
  return (
    <div className={className}>
      <CalendarClock className="h-3.5 w-3.5 text-muted-foreground" />
      <span className="text-muted-foreground">Original:</span>
      <span className="font-medium text-foreground/80">{formatDateTime(request.originalDeadline)}</span>
      <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
      <span className="text-muted-foreground">Requested:</span>
      <span className="font-semibold text-foreground">{formatDateTime(request.requestedDeadline)}</span>
    </div>
  );
}

export function SupportingDocumentChip({ request }: { request: ExtensionRequest }) {
  if (!request.supportingDocument) return null;
  return (
    <div className="mt-3 inline-flex max-w-full items-center gap-2 rounded-lg border border-border/70 bg-card px-2.5 py-1.5">
      <FileText className="h-3.5 w-3.5 shrink-0 text-info" />
      <span className="truncate text-[11px] font-medium text-foreground">{request.supportingDocument.name}</span>
      <span className="shrink-0 text-[10px] text-muted-foreground">{request.supportingDocument.size}</span>
    </div>
  );
}

/** The request's reason, clamped, with a "Show more" toggle once it is longer than `threshold` characters. */
export function ExpandableReason({
  reason, clampClass, threshold, chevrons = false,
}: {
  reason: string;
  clampClass: "line-clamp-2" | "line-clamp-3";
  threshold: number;
  chevrons?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="mt-3">
      <p className={`text-xs leading-relaxed text-foreground/90 ${expanded ? "" : clampClass}`}>
        <span className="font-medium text-muted-foreground">Reason: </span>
        {reason}
      </p>
      {reason.length > threshold && (
        <button
          type="button"
          onClick={() => setExpanded((e) => !e)}
          className={`mt-0.5 ${chevrons ? "inline-flex items-center gap-1 " : ""}text-[11px] font-medium text-brand hover:underline`}
          aria-expanded={expanded}
        >
          {expanded ? "Show less" : "Show more"}
          {chevrons && (expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />)}
        </button>
      )}
    </div>
  );
}

/** The animated list-item card both extension cards render into. */
export function ExtensionCardShell({ index, children }: { index: number; children: React.ReactNode }) {
  return (
    <motion.li
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25, delay: Math.min(index * 0.05, 0.3) }}
      className="rounded-xl border border-border/70 bg-card p-4 shadow-card"
    >
      {children}
    </motion.li>
  );
}
