// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

// ============================================================
// Discussions module — shared role badge metadata.
// instructor = purple, teaching_assistant = info, student = neutral.
// ============================================================

import type { BadgeTone } from "@/components/common/badges";

export type ForumRole = "student" | "instructor" | "teaching_assistant";

export const ROLE_META: Record<ForumRole, { tone: BadgeTone; label: string }> = {
  instructor: { tone: "purple", label: "Instructor" },
  teaching_assistant: { tone: "info", label: "TA" },
  student: { tone: "neutral", label: "Student" },
};
