"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor,
  closestCorners, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CircleDashed } from "lucide-react";
import { toast } from "sonner";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { KanbanActivity, KanbanColumn, KanbanTask } from "@/types";
import { KANBAN_COLUMNS, COLUMN_LABEL } from "./kanban-meta";
import { TaskCard } from "./task-card";
import { TaskDetailsDialog } from "./task-details-dialog";
import { useKanbanProject } from "./kanban-meta";

// ============================================================
// Kanban board — dnd-kit drag between columns. The board state
// is derived straight from the query cache; every move applies
// an optimistic cache update and persists via api.moveKanbanTask.
// ============================================================

export function KanbanBoard() {
  const qc = useQueryClient();
  const tasksQuery = useQuery({ queryKey: ["kanban-tasks"], queryFn: () => api.getKanbanTasks(), refetchInterval: 15_000 }); // a teammate's changes show up too
  const { project } = useKanbanProject();
  // Staff can see several groups' boards: show only the cards of the group being viewed.
  const tasks = (tasksQuery.data ?? []).filter((t) => t.projectId === project?.id);

  const [activeId, setActiveId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const columns = useMemo(() => {
    const grouped: Record<KanbanColumn, KanbanTask[]> = { todo: [], in_progress: [], under_review: [], completed: [] };
    tasks.forEach((t) => { grouped[t.column]?.push(t); });
    return grouped;
  }, [tasks]);

  const moveMutation = useMutation({
    mutationFn: (v: { id: string; column: KanbanColumn; title: string }) => api.moveKanbanTask(v.id, v.column),
    onSuccess: (_d, vars) => {
      qc.invalidateQueries({ queryKey: ["kanban-tasks"] });
      qc.invalidateQueries({ queryKey: ["kanban-activity"] });
      toast.success(`Moved to ${COLUMN_LABEL[vars.column]}`, { description: `"${vars.title}"` });
    },
    onError: () => {
      qc.invalidateQueries({ queryKey: ["kanban-tasks"] });
      toast.error("Could not move the task", { description: "The board was restored — try again." });
    },
  });

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const handleDragStart = (e: DragStartEvent) => setActiveId(String(e.active.id));

  const handleDragEnd = (e: DragEndEvent) => {
    const { active, over } = e;
    setActiveId(null);
    if (!over) return;

    const dragged = tasks.find((t) => t.id === active.id);
    if (!dragged) return;

    const overIsColumn = KANBAN_COLUMNS.some((c) => c.id === over.id);
    const overTask = overIsColumn ? undefined : tasks.find((t) => t.id === over.id);
    const targetColumn = overIsColumn
      ? (over.id as KanbanColumn)
      : overTask?.column ?? dragged.column;

    // Cross-column move → optimistic cache update + persist.
    if (dragged.column !== targetColumn) {
      qc.setQueryData<KanbanTask[]>(["kanban-tasks"], (old) =>
        (old ?? []).map((t) => (t.id === dragged.id ? { ...t, column: targetColumn } : t)),
      );
      moveMutation.mutate({ id: dragged.id, column: targetColumn, title: dragged.title });
      return;
    }

    // Same-column reorder → optimistic cache update (order is local).
    if (!overIsColumn && overTask && overTask.id !== dragged.id) {
      const col = columns[dragged.column];
      const oldIndex = col.findIndex((t) => t.id === dragged.id);
      const newIndex = col.findIndex((t) => t.id === overTask.id);
      if (oldIndex >= 0 && newIndex >= 0 && oldIndex !== newIndex) {
        const reordered = arrayMove(col, oldIndex, newIndex);
        const reorderedIds = new Set(reordered.map((t) => t.id));
        qc.setQueryData<KanbanTask[]>(["kanban-tasks"], (old) => {
          const rest = (old ?? []).filter((t) => !reorderedIds.has(t.id));
          return [...rest, ...reordered];
        });
      }
    }
  };

  const selectedTask = useMemo(() => tasks.find((t) => t.id === selectedId) ?? null, [tasks, selectedId]);
  const activeTask = useMemo(() => tasks.find((t) => t.id === activeId) ?? null, [tasks, activeId]);

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCorners}
      onDragStart={handleDragStart}
      onDragEnd={handleDragEnd}
      onDragCancel={() => setActiveId(null)}
    >
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {KANBAN_COLUMNS.map((col) => (
          <BoardColumn
            key={col.id}
            columnId={col.id}
            label={col.label}
            dot={col.dot}
            tasks={columns[col.id] ?? []}
            loading={tasksQuery.isLoading}
            onOpenTask={(t) => setSelectedId(t.id)}
          />
        ))}
      </div>

      <DragOverlay dropAnimation={{ duration: 180 }}>
        {activeTask && <TaskCard task={activeTask} overlay />}
      </DragOverlay>

      <TaskDetailsDialog
        task={selectedTask}
        open={selectedId !== null}
        onOpenChange={(o) => { if (!o) setSelectedId(null); }}
      />
    </DndContext>
  );
}

function BoardColumn({
  columnId, label, dot, tasks, loading, onOpenTask,
}: {
  columnId: KanbanColumn;
  label: string;
  dot: string;
  tasks: KanbanTask[];
  loading: boolean;
  onOpenTask: (task: KanbanTask) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: columnId });
  const totalHours = tasks.reduce((sum, t) => sum + t.estimatedHours, 0);

  return (
    <div
      className={`rounded-xl border bg-muted/30 p-2.5 transition-colors ${isOver ? "border-brand/40" : "border-border/70"}`}
      aria-label={`${label} column`}
    >
      <div className="flex items-center gap-2 px-1 pb-2">
        <span className="h-2 w-2 rounded-full" style={{ backgroundColor: dot }} />
        <h3 className="text-xs font-semibold text-foreground">{label}</h3>
        <span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-semibold text-foreground/70">
          {tasks.length}
        </span>
        <span className="ml-auto text-[10px] font-medium text-muted-foreground">
          {totalHours % 1 === 0 ? totalHours : totalHours.toFixed(1)}h
        </span>
      </div>

      <div
        ref={setNodeRef}
        className="min-h-[220px] space-y-2 rounded-lg p-1.5 transition-colors"
        style={{ backgroundColor: isOver ? "rgba(26,86,219,0.05)" : undefined }}
      >
        {loading ? (
          Array.from({ length: 2 }).map((_, i) => <Skeleton key={i} className="h-24 w-full rounded-lg" />)
        ) : tasks.length ? (
          <SortableContext items={tasks.map((t) => t.id)} strategy={verticalListSortingStrategy}>
            {tasks.map((t) => <TaskCard key={t.id} task={t} onOpen={onOpenTask} />)}
          </SortableContext>
        ) : (
          <div className="flex flex-col items-center justify-center gap-1 py-8 text-muted-foreground">
            <CircleDashed className="h-4 w-4" />
            <p className="text-[11px]">Drop tasks here</p>
          </div>
        )}
      </div>
    </div>
  );
}
