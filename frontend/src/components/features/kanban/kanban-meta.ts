// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { KanbanColumn } from "@/types";
import { api } from "@/lib/api";

// ============================================================
// Kanban module — column metadata (label, dot colour) shared
// between the board, the cards and the move toasts.
// ============================================================

export const KANBAN_COLUMNS: { id: KanbanColumn; label: string; dot: string }[] = [
  { id: "todo", label: "To Do", dot: "#64748B" },
  { id: "in_progress", label: "In Progress", dot: "#1A56DB" },
  { id: "under_review", label: "Under Review", dot: "#8B5CF6" },
  { id: "completed", label: "Completed", dot: "#10B981" },
];

export const COLUMN_LABEL: Record<KanbanColumn, string> = Object.fromEntries(
  KANBAN_COLUMNS.map((c) => [c.id, c.label]),
) as Record<KanbanColumn, string>;

const SELECTED_KEY = ["kanban-selected-board"] as const;
const STORAGE_KEY = "kanban-selected-board"; // the choice survives a reload of this tab

/**
 * The project board (group) being viewed, with its members — from the API. Staff can see several
 * groups, so the choice is shared between the page, the board and its dialogs through the query cache;
 * it defaults to the first board you belong to or manage.
 */
export function useKanbanProject() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["kanban-projects"], queryFn: api.getKanbanProjects });
  const selected = useQuery<string | null>({
    queryKey: SELECTED_KEY,
    queryFn: () => null,
    initialData: () => (typeof window === "undefined" ? null : sessionStorage.getItem(STORAGE_KEY)),
    staleTime: Infinity,
    gcTime: Infinity,
  });
  const projects = q.data ?? [];
  const project = projects.find((p) => p.id === selected.data) ?? projects[0];
  const selectProject = (id: string) => {
    sessionStorage.setItem(STORAGE_KEY, id);
    qc.setQueryData(SELECTED_KEY, id);
  };
  return { project, projects, selectProject, members: project?.members ?? [], isLoading: q.isLoading, isError: q.isError, error: q.error };
}
