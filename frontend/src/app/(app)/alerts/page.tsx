"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection

import { PageHeader } from "@/components/common/page-header";
import { PageTransition } from "@/components/common/page-transition";
import { TermAlerts } from "@/components/features/alerts/term-alerts";

export default function AlertsPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader title="Alerts" subtitle="Deadline clashes and overloaded days or weeks, in your time zone" />
      <TermAlerts />
    </PageTransition>
  );
}
