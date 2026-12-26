"use client";

import { useQuery } from "@tanstack/react-query";
import { api, errorMessage } from "@/lib/api";

export function EstimateSummaryCard({ assessmentId }: { assessmentId: string }) {
  const q = useQuery({
    queryKey: ["estimate-summary", assessmentId],
    queryFn: () => api.getEstimateSummary(assessmentId),
    retry: false,
  });
  if (q.isError) return <p role="alert">{errorMessage(q.error)}</p>;
  const data = q.data;
  if (!data) return <p role="status">Loading effort summary…</p>;
  return <section className="space-y-2 rounded-xl bg-card p-5 shadow-card">
    <h2 className="font-semibold">Class effort estimates</h2>
    <p>Instructor estimate · {data.instructor_hours} h</p>
    <p>{data.students} students reporting</p>
    {data.suppressed || data.students < data.min_cohort
      ? <p>Class statistics are private until at least {data.min_cohort} students report.</p>
      : <p>Mean {data.mean_hours ?? "—"} h · Median {data.median_hours ?? "—"} h</p>}
  </section>;
}
