// Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]

import type { StudentRisk } from "@/types";

export const RISK_TONE: Record<StudentRisk["riskLevel"], "success" | "info" | "warning" | "danger"> = {
  low: "success",
  medium: "info",
  high: "warning",
  critical: "danger",
};

export const RISK_BAR_COLOR: Record<StudentRisk["riskLevel"], string> = {
  low: "#10B981",
  medium: "#2563EB",
  high: "#F59E0B",
  critical: "#EF4444",
};

export const INTERVENTION_TONE: Record<NonNullable<StudentRisk["interventionStatus"]>, "neutral" | "info" | "purple" | "success"> = {
  none: "neutral",
  monitoring: "info",
  contacted: "purple",
  meeting_scheduled: "success",
};

export const INTERVENTION_LABEL: Record<NonNullable<StudentRisk["interventionStatus"]>, string> = {
  none: "No action",
  monitoring: "Monitoring",
  contacted: "Contacted",
  meeting_scheduled: "Meeting scheduled",
};

/** Deterministic suggested interventions per risk level. */
export const SUGGESTED_INTERVENTIONS: Record<StudentRisk["riskLevel"], { title: string; detail: string }[]> = {
  critical: [
    { title: "Schedule 1:1 within 48h", detail: "Escalation policy TH-4 requires advisor contact within two working days." },
    { title: "Reduce course load", detail: "Drop to at most 3 courses next registration window, with coordinator approval." },
    { title: "Refer to counseling", detail: "Confidential referral via Student Affairs wellbeing service." },
    { title: "Notify course instructors", detail: "Share a support plan so remaining deadlines can be staggered." },
  ],
  high: [
    { title: "Weekly check-in for 4 weeks", detail: "Short recurring meetings to rebuild submission momentum." },
    { title: "Time-management workshop", detail: "Refer to the study-skills workshop series (Thursdays, Learning Commons)." },
    { title: "Review workload distribution", detail: "Check whether heavy + overloaded weeks correlate with missed deadlines." },
  ],
  medium: [
    { title: "Add to monitoring list", detail: "Track the next two assessment cycles before escalating." },
    { title: "Share study-plan resources", detail: "Send the AI planner quick-start and deadline-staggering guide." },
    { title: "Mid-term progress review", detail: "Book a 20-minute review after the week-8 assessments." },
  ],
  low: [
    { title: "Acknowledge progress", detail: "Positive reinforcement email — risk score is trending within normal range." },
    { title: "Standard periodic check-in", detail: "Include in the monthly cohort check-in cycle." },
  ],
};
