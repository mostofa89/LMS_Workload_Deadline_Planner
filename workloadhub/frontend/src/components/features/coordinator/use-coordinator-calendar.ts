"use client";

// Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { currentMonth } from "@/components/charts/calendar-heatmap";

/** The month shown in the coordinator's deadline calendar, and that month's calendar query. */
export function useCoordinatorCalendar() {
  const [month, setMonth] = useState(currentMonth);
  const calQ = useQuery({
    queryKey: ["coordinator-calendar", month],
    queryFn: () => api.getCoordinatorCalendar(month),
    placeholderData: keepPreviousData,
  });
  return { month, setMonth, calQ };
}
