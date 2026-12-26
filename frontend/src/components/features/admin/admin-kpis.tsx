"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { Users, UserCheck, BookOpen, Building2, LifeBuoy } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { api } from "@/lib/api";
import { StatCardSkeletons } from "@/components/common/states";

// ============================================================
// Admin — KPI row (live counts for your institution)
// ============================================================

export function AdminKpis() {
  const ov = useQuery({ queryKey: ["admin-overview"], queryFn: api.getAdminOverview, staleTime: 60_000 });
  const courses = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  if (ov.isLoading || courses.isLoading) {
    return <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5"><StatCardSkeletons count={5} /></div>;
  }
  const departments = new Set((courses.data ?? []).map((c) => c.department)).size;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard label="Total accounts" value={(ov.data?.totalUsers ?? 0).toLocaleString()} icon={Users} iconClassName="bg-brand-soft text-brand" />
      <StatCard label="Active now" value={(ov.data?.activeNow ?? 0).toLocaleString()} icon={UserCheck} iconClassName="bg-success-soft text-success"
        footer={<p className="text-[11px] text-muted-foreground">Seen in the last 15 minutes</p>} />
      <StatCard label="Course sections" value={(courses.data?.length ?? 0).toLocaleString()} icon={BookOpen} iconClassName="bg-info-soft text-info" />
      <StatCard label="Departments" value={departments} icon={Building2} iconClassName="bg-purple-soft text-purple" />
      <StatCard label="Open tickets" value={ov.data?.openTickets ?? 0} icon={LifeBuoy} iconClassName="bg-warning-soft text-warning" />
    </div>
  );
}
