"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { motion, type Variants } from "framer-motion";
import { WelcomeBar } from "@/components/features/student-dashboard/welcome-bar";
import { KpiRow } from "@/components/features/student-dashboard/kpi-row";
import { CourseProgressOverview } from "@/components/features/student-dashboard/course-progress-overview";
import { StudyGoalPanel } from "@/components/features/student-dashboard/study-goal-panel";
import { WeeklyStudyActivity } from "@/components/features/student-dashboard/weekly-study-activity";
import { AnnouncementsPanel } from "@/components/features/student-dashboard/announcements-panel";
import { UpcomingDeadlines } from "@/components/features/student-dashboard/upcoming-deadlines";
import { PerformancePanel } from "@/components/features/student-dashboard/performance-panel";
import { LearningActivityPanel } from "@/components/features/student-dashboard/learning-activity-panel";
import { RecentActivityPanel } from "@/components/features/student-dashboard/recent-activity-panel";
import { RolePredictions } from "@/components/features/ml/role-predictions";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";

// ============================================================
// Student Dashboard — flagship analytical overview:
// welcome → KPIs → progress/goal → charts/announcements →
// deadlines/performance → activity/timeline.
// ============================================================

const container: Variants = {
  hidden: {},
  show: { transition: { staggerChildren: 0.04 } },
};

const item: Variants = {
  hidden: { opacity: 0, y: 8 },
  show: { opacity: 1, y: 0, transition: { duration: 0.3, ease: "easeOut" } },
};

export default function DashboardPage() {
  // /dashboard is the STUDENT home. Any other role that lands here by URL is
  // redirected to their own workspace (the API behind it denies them anyway).
  const { user, loading } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (!loading && user && user.role !== "student") {
      router.replace(roleDefinition(user.role).homeRoute);
    }
  }, [loading, user, router]);

  return (
    <motion.div variants={container} initial="hidden" animate="show" className="space-y-4">
      <motion.div variants={item}>
        <WelcomeBar />
      </motion.div>

      <motion.div variants={item}>
        <RolePredictions role="student" />
      </motion.div>

      <motion.div variants={item}>
        <KpiRow />
      </motion.div>

      <div className="grid gap-4 lg:grid-cols-3">
        <motion.div variants={item} className="lg:col-span-2">
          <CourseProgressOverview />
        </motion.div>
        <motion.div variants={item}>
          <StudyGoalPanel />
        </motion.div>

        <motion.div variants={item} className="lg:col-span-2">
          <WeeklyStudyActivity />
        </motion.div>
        <motion.div variants={item}>
          <AnnouncementsPanel />
        </motion.div>

        <motion.div variants={item} className="lg:col-span-2">
          <UpcomingDeadlines />
        </motion.div>
        <motion.div variants={item}>
          <PerformancePanel />
        </motion.div>

        <motion.div variants={item} className="lg:col-span-2">
          <LearningActivityPanel />
        </motion.div>
        <motion.div variants={item}>
          <RecentActivityPanel />
        </motion.div>
      </div>
    </motion.div>
  );
}
