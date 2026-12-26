"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning

import { PageHeader } from "@/components/common/page-header";
import { PageTransition } from "@/components/common/page-transition";
import { EarlyWarnings } from "@/components/features/analytics/early-warnings";

export default function EarlyWarningPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader title="Early warning" subtitle="Students who may need support, highest score first" />
      <EarlyWarnings />
    </PageTransition>
  );
}
