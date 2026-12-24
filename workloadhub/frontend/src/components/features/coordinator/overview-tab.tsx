"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { DeadlineDistribution } from "./deadline-distribution";
import { ConflictAlerts } from "./conflict-alerts";
import { AssessmentTimeline } from "./assessment-timeline";
import { CourseWorkloadOverview } from "./course-workload-overview";
import { CourseComparisonTable } from "./course-comparison-table";
import { InstructorWorkloadPanel } from "./instructor-workload-panel";
import { CoordinationAlerts } from "./coordination-alerts";
import { SectionTitle } from "@/components/common/page-header";

export function OverviewTab() {
  return (
    <div className="space-y-6">
      <section>
        <SectionTitle
          title="Deadline landscape"
          description="Where assessment pressure concentrates across the department this term"
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <DeadlineDistribution />
          </div>
          <div>
            <ConflictAlerts />
          </div>
          <div className="lg:col-span-2">
            <AssessmentTimeline />
          </div>
          <div>
            <CourseWorkloadOverview />
          </div>
        </div>
      </section>

      <CourseComparisonTable />

      <section>
        <SectionTitle
          title="Coordination health"
          description="Instructor load balance and derived department alerts"
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <InstructorWorkloadPanel />
          </div>
          <div>
            <CoordinationAlerts />
          </div>
        </div>
      </section>
    </div>
  );
}
