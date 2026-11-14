"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowRightLeft, Loader2, Shuffle, UsersRound } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorMessage, type ProjectGroups } from "@/lib/api";
import { useKanbanProject } from "./kanban-meta";

// ============================================================
// Project groups (course staff). For each group project in the sections you staff:
// choose a group size and assign the enrolled students into groups at random and evenly
// (POST /app/project-groups/{assessment}/assign). Existing groups are kept and topped up, so it is
// safe to run again when students join late. A student can then be moved to another group.
// Every group is a task board with its own chat; students are notified of their group.
// Renders nothing for people who don't staff a section (the API returns an empty list).
// ============================================================

function ProjectCard({ row }: { row: ProjectGroups }) {
  const qc = useQueryClient();
  const { selectProject } = useKanbanProject();
  const [size, setSize] = useState("4");
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["project-groups"] });
    void qc.invalidateQueries({ queryKey: ["kanban-projects"] });
  };
  const assign = useMutation({
    mutationFn: () => api.assignProjectGroups(row.assessmentId, Number(size)),
    onSuccess: (r) => {
      toast.success(r.placed ? `${r.placed} student${r.placed === 1 ? "" : "s"} placed into groups` : "Everyone already has a group", {
        description: `${r.groups.length} group${r.groups.length === 1 ? "" : "s"} for ${r.title}. Students have been notified.`,
      });
      refresh();
    },
    onError: (e) => toast.error("Couldn't assign groups", { description: errorMessage(e) }),
  });
  const move = useMutation({
    mutationFn: (v: { studentId: string; boardId: string }) => api.moveGroupMember(row.assessmentId, v.studentId, v.boardId),
    onSuccess: () => { toast.success("Student moved"); refresh(); },
    onError: (e) => toast.error("Couldn't move the student", { description: errorMessage(e) }),
  });

  const n = Number(size);
  const validSize = Number.isInteger(n) && n >= 2 && n <= 10;
  const waiting = row.unassigned.length;
  const sizeId = `group-size-${row.assessmentId}`;

  return (
    <article className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-foreground">{row.title} <span className="font-normal text-muted-foreground">· {row.courseCode}</span></h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {row.students} student{row.students === 1 ? "" : "s"} · {row.groups.length} group{row.groups.length === 1 ? "" : "s"}
            {waiting > 0 && <span className="font-medium text-warning"> · {waiting} not in a group yet</span>}
            {row.dueAt && <> · due {new Date(row.dueAt).toLocaleDateString()}</>}
          </p>
        </div>
        <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (validSize && waiting > 0) assign.mutate(); }}>
          <div>
            <Label htmlFor={sizeId} className="text-[11px] text-muted-foreground">Students per group</Label>
            <Input id={sizeId} type="number" min={2} max={10} inputMode="numeric" value={size} onChange={(e) => setSize(e.target.value)} className="mt-1 h-8 w-24 bg-card text-xs" aria-invalid={!validSize} />
          </div>
          <Button type="submit" size="sm" disabled={!validSize || waiting === 0 || assign.isPending} className="h-8 gap-1.5 bg-btn text-xs text-white hover:bg-btn-hover">
            {assign.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Shuffle className="h-3.5 w-3.5" />}
            {waiting === 0 ? "All assigned" : row.groups.length ? `Assign ${waiting} remaining` : "Assign into groups"}
          </Button>
        </form>
      </div>
      {!validSize && <p role="alert" className="mt-1 text-right text-[11px] text-danger">Choose a size from 2 to 10.</p>}

      {row.groups.length === 0 ? (
        <p className="mt-3 rounded-lg border border-dashed border-border px-3 py-4 text-center text-xs text-muted-foreground">
          No groups yet. Choose a size and assign: students are split at random into groups of about that size.
        </p>
      ) : (
        <div className="mt-3 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {row.groups.map((g) => (
            <section key={g.id} aria-label={g.name} className="rounded-lg border border-border/60 bg-muted/30 p-3">
              <div className="flex items-center justify-between gap-2">
                <h4 className="truncate text-xs font-semibold text-foreground">{g.name.split(" — ").pop()} <span className="font-normal text-muted-foreground">· {g.members.length}</span></h4>
                <button
                  type="button"
                  onClick={() => { selectProject(g.id); document.getElementById("group-board")?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
                  className="shrink-0 text-[11px] font-medium text-brand hover:underline"
                >
                  Open board
                </button>
              </div>
              <ul className="mt-2 space-y-1">
                {g.members.map((m) => (
                  <li key={m.id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[9px] font-bold text-brand">{m.initials}</span>
                      <span className="truncate text-foreground/85">{m.name}</span>
                    </span>
                    {row.groups.length > 1 && (
                      <label className="flex shrink-0 items-center gap-1 text-muted-foreground">
                        <ArrowRightLeft className="h-3 w-3" aria-hidden="true" />
                        <span className="sr-only">Move {m.name} to another group</span>
                        <select
                          value=""
                          disabled={move.isPending}
                          onChange={(e) => e.target.value && move.mutate({ studentId: m.id, boardId: e.target.value })}
                          className="h-6 max-w-24 rounded border border-border bg-card px-1 text-[10px] text-foreground"
                        >
                          <option value="">Move…</option>
                          {row.groups.filter((o) => o.id !== g.id).map((o) => <option key={o.id} value={o.id}>{o.name.split(" — ").pop()}</option>)}
                        </select>
                      </label>
                    )}
                  </li>
                ))}
                {g.members.length === 0 && <li className="text-[11px] text-muted-foreground">No members.</li>}
              </ul>
            </section>
          ))}
        </div>
      )}
      {waiting > 0 && row.groups.length > 0 && (
        <p className="mt-2.5 text-[11px] text-muted-foreground">
          Not in a group yet: <span className="text-foreground/80">{row.unassigned.map((u) => u.name).join(", ")}</span>
        </p>
      )}
    </article>
  );
}

export function ProjectGroupsPanel() {
  const q = useQuery({ queryKey: ["project-groups"], queryFn: api.getProjectGroups });
  if (!q.data || q.data.length === 0) return null;
  return (
    <section aria-labelledby="project-groups-title" className="space-y-3">
      <div className="flex items-center gap-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-soft text-brand"><UsersRound className="h-4 w-4" /></span>
        <div>
          <h2 id="project-groups-title" className="text-[15px] font-semibold text-foreground">Project groups</h2>
          <p className="text-xs text-muted-foreground">Assign each project&apos;s students into groups. Every group gets its own task board and chat.</p>
        </div>
      </div>
      {q.data.map((row) => <ProjectCard key={row.assessmentId} row={row} />)}
    </section>
  );
}
