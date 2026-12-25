"use client";

// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)

import { motion } from "framer-motion";
import { FileText, Inbox } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { formatDateTime, formatRelative } from "./shared";
import type { Submission } from "@/types";

// ============================================================
// SubmissionHistory — chronological list of submissions for
// one assignment (used on detail + submit pages)
// ============================================================

const SUB_STATUS_TONES: Record<Submission["status"], { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  submitted: { tone: "info", label: "Submitted" },
  late: { tone: "warning", label: "Late" },
  graded: { tone: "success", label: "Graded" },
  resubmitted: { tone: "purple", label: "Resubmitted" },
};

export function SubmissionHistory({ submissions, className }: { submissions: Submission[]; className?: string }) {
  const sorted = [...submissions].sort(
    (a, b) => new Date(b.submittedAt).getTime() - new Date(a.submittedAt).getTime(),
  );

  if (sorted.length === 0) {
    return (
      <EmptyState
        icon={Inbox}
        title="No submissions yet"
        description="Your submission will appear here once you submit your work."
        className={className}
      />
    );
  }

  return (
    <ol className={`space-y-3 ${className ?? ""}`}>
      {sorted.map((s, i) => {
        const tone = SUB_STATUS_TONES[s.status] ?? SUB_STATUS_TONES.submitted;
        return (
          <motion.li
            key={s.id}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.25, delay: Math.min(i * 0.05, 0.25) }}
            className="flex items-start gap-3 rounded-lg border border-border/70 bg-card p-3 shadow-card"
          >
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand">
              <FileText className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <p className="truncate text-xs font-semibold text-foreground">{s.fileName}</p>
                <StatusBadge tone={tone.tone}>
                  {s.grade !== undefined ? `${tone.label} · ${s.grade}` : tone.label}
                </StatusBadge>
              </div>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                {formatDateTime(s.submittedAt)} · {formatRelative(s.submittedAt)} · {s.fileSize}
                {s.onTime ? " · on time" : ""}
              </p>
              {s.note && <p className="mt-1.5 line-clamp-2 rounded-md bg-muted/60 px-2 py-1 text-[11px] italic text-muted-foreground">“{s.note}”</p>}
              {s.feedback && (
                <p className="mt-1.5 rounded-md border border-border/60 bg-muted/40 px-2 py-1 text-[11px] text-foreground/80">
                  <span className="font-medium">Feedback:</span> {s.feedback}
                </p>
              )}
            </div>
          </motion.li>
        );
      })}
    </ol>
  );
}
