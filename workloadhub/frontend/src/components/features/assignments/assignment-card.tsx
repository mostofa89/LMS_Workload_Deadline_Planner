"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)

import Link from "next/link";
import { motion } from "framer-motion";
import { Clock } from "lucide-react";
import { PriorityBadge } from "@/components/common/badges";
import {
  AssignmentStatusBadge,
  DifficultyBadge,
  assignmentTypeMeta,
  computeDueChip,
  DueChip,
  formatDateTime,
} from "./shared";
import { cn } from "@/lib/utils";
import type { Assignment } from "@/types";

// ============================================================
// AssignmentCard — grid card for the assignments listing
// ============================================================

export function AssignmentCard({ assignment, index = 0 }: { assignment: Assignment; index?: number }) {
  const type = assignmentTypeMeta(assignment.type);
  const TypeIcon = type.icon;
  const chip = computeDueChip(assignment);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25, delay: Math.min(index * 0.04, 0.3), ease: "easeOut" }}
    >
      <Link
        href={`/assignments/${assignment.id}`}
        className="group block h-full overflow-hidden rounded-xl border border-border/70 bg-card shadow-card transition-all duration-200 hover:shadow-card-hover hover:-translate-y-0.5 focus-visible:outline-2 focus-visible:outline-ring"
        aria-label={`${assignment.courseCode} — ${assignment.title}`}
      >
        {/* course color top strip */}
        <div className="h-1.5 w-full" style={{ backgroundColor: assignment.courseColor }} />
        <div className="p-4">
          <div className="flex items-start justify-between gap-2">
            <div className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-lg", type.chip)}>
              <TypeIcon className="h-4.5 w-4.5" size={18} />
            </div>
            <AssignmentStatusBadge status={assignment.status} grade={assignment.grade} maxMarks={assignment.maxMarks} />
          </div>

          <h3 className="mt-3 line-clamp-2 text-sm font-semibold text-foreground group-hover:text-brand">
            {assignment.title}
          </h3>
          <p className="mt-1 truncate text-xs text-muted-foreground">
            <span className="font-medium text-foreground/80">{assignment.courseCode}</span>
            {" · "}
            {assignment.courseName}
          </p>

          <div className="mt-3 flex items-center gap-3 text-[11px] text-muted-foreground">
            <DueChip chip={chip} />
            <span className="inline-flex items-center gap-1 whitespace-nowrap">
              <Clock className="h-3 w-3" />
              {assignment.estimatedHours}h
            </span>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-border/60 pt-3">
            <PriorityBadge priority={assignment.priority} />
            <DifficultyBadge difficulty={assignment.difficulty} />
          </div>
        </div>
      </Link>
    </motion.div>
  );
}
