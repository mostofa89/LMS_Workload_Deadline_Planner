"use client";

// Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)

import { PageHeader } from "@/components/common/page-header";
import { SubmissionAnalytics } from "@/components/features/analytics/submission-analytics";
import { AtRiskAnalytics } from "@/components/features/analytics/at-risk-analytics";
import { useCapabilities } from "@/hooks/use-capabilities";
import { FadeIn } from "@/components/common/fade-in";

// ============================================================
// Analytics (/analytics). Figures cover the sections the server lets you see (your scope);
// groups smaller than the institution's minimum cohort size are withheld for privacy.
// ============================================================

export default function AnalyticsPage() {
  const { can } = useCapabilities();
  return (
    <FadeIn className="space-y-5">
      <PageHeader title="Analytics" subtitle="Submissions, grades and early-warning signals for the courses in your scope (last eight weeks)" />
      <SubmissionAnalytics />
      {can("analytics.access") && <AtRiskAnalytics />}
    </FadeIn>
  );
}
