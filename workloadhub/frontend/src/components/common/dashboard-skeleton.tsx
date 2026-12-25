// Shared — used by several features (not tied to one of F1–F25)

import { Skeleton } from "@/components/ui/skeleton";

/** Loading placeholder for a role dashboard: a title, a subtitle and a row of five KPI cards. */
export function DashboardSkeleton({ titleWidth, subtitleWidth }: { titleWidth: "w-64" | "w-72"; subtitleWidth: "w-80" | "w-96" }) {
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <Skeleton className={`h-6 ${titleWidth}`} />
        <Skeleton className={`h-3 ${subtitleWidth}`} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
      </div>
    </div>
  );
}
