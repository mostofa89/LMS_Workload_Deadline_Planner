import { useQuery } from "@tanstack/react-query";

import { useAccount } from "../account";
import { api } from "../api";

export type Warning = {
  student_id: string;
  name: string;
  score: number | null;
  level: "Low" | "Medium" | "High" | null;
  scoring_method:
    "xgboost_policy" | "xgboost_outcomes" | "rules" | "unscored";
  reasons: {
    signal: string;
    points: number;
    explanation: string;
  }[];
  suggested_actions: string[];
  available_signals: string[];
  last_observed_at: string | null;
};

type WarningList = {
  as_of: string;
  since: string;
  total: number;
  students: Warning[];
};

/** Every student the caller may see, highest score first. The server records each request. */
export function useWarnings(enabled = true) {
  const id = useAccount().me?.id;

  return useQuery({
    queryKey: ["early-warning"],
    enabled,
    retry: false,
    staleTime: 300_000,
    queryFn: async () => {
      const students: Warning[] = [];

      let page: WarningList;

      do {
        page = await api<WarningList>(
          "/workload/early-warning/students?limit=200&offset=" +
            students.length,
        );

        students.push(...page.students);
      } while (
        page.students.length &&
        students.length < page.total
      );

      return {
        ...page,
        // A teaching assistant who also studies here must not see their own score.
        students: students.filter(
          (student) => student.student_id !== id,
        ),
      };
    },
  });
}
