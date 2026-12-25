"use client";

// Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";

/** The institution's current term (GET /app/semester). */
export function useSemester() {
  const { user } = useAuth();
  const q = useQuery({ queryKey: ["semester"], queryFn: api.getSemester, enabled: !!user, staleTime: 10 * 60_000 });
  return { semester: q.data, isLoading: q.isLoading, isError: q.isError };
}
