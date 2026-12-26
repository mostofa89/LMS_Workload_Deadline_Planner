"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning

import { PageHeader } from "@/components/common/page-header";
import { PageTransition } from "@/components/common/page-transition";
import { useAuth } from "@/contexts/auth-context";
import { EarlyWarnings } from "@/components/features/analytics/early-warnings";

export default function EarlyWarningPage() {
  const { user } = useAuth();
  const subtitle = user?.role === "student" ? "Your own score and the reasons for it" : "Students who may need support, highest score first";
  return (
    <PageTransition className="space-y-5">
      <PageHeader title="Early warning" subtitle={subtitle} />
      <EarlyWarnings />
    </PageTransition>
  );
}
