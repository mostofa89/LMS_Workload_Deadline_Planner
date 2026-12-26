"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitBranch, MessageCircle, Plus } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/common/page-header";
import { api, errorMessage } from "@/lib/api";
import { toast } from "sonner";
import { NewBoardDialog } from "@/components/features/kanban/new-board-dialog";
import { AddTaskDialog } from "@/components/features/kanban/add-task-dialog";
import { ActivityFeed } from "@/components/features/kanban/activity-feed";
import { KanbanBoard } from "@/components/features/kanban/kanban-board";
import { useAuth } from "@/contexts/auth-context";
import { useKanbanProject } from "@/components/features/kanban/kanban-meta";
import { ProjectGroupsPanel } from "@/components/features/kanban/project-groups-panel";

// ============================================================
// /projects — group project boards. Course staff assign a project's students into groups here
// (ProjectGroupsPanel) and can switch between the groups' boards; students see their own group.
// ============================================================

export default function ProjectsPage() {
  const router = useRouter();
  const { user } = useAuth();
  const { project, projects, selectProject, members: TEAM_MEMBERS } = useKanbanProject();
  const qc = useQueryClient();
  const tasksQuery = useQuery({ queryKey: ["kanban-tasks"], queryFn: () => api.getKanbanTasks() });
  const [addOpen, setAddOpen] = useState(false);
  const [boardOpen, setBoardOpen] = useState(false);
  const [editingRoles, setEditingRoles] = useState(false);
  const [roleRequirements, setRoleRequirements] = useState("");
  const [memberRoles, setMemberRoles] = useState<Record<string, string>>({});
  const startEditingRoles = () => {
    if (!project) return;
    setRoleRequirements(project.roleRequirements.join(", "));
    setMemberRoles(Object.fromEntries(project.members.map((member) => [member.id, member.role])));
    setEditingRoles(true);
  };
  const saveRoles = useMutation({
    mutationFn: () =>
      api.updateProjectRoles(
        project!.id,
        roleRequirements.split(",").map((role) => role.trim()).filter(Boolean),
        memberRoles,
      ),
    onSuccess: () => {
      setEditingRoles(false);
      void qc.invalidateQueries({ queryKey: ["kanban-projects"] });
    },
    onError: (error) => toast.error("Couldn't save team roles", { description: errorMessage(error) }),
  });
  const openChat = async () => {
    if (!project) return;
    const conversation = await api.getProjectChat(project.id);
    router.push(`/messages?conversation=${conversation.id}`);
  };

  const stats = useMemo(() => {
    const tasks = (tasksQuery.data ?? []).filter((t) => t.projectId === project?.id);
    return {
      total: tasks.length,
      completed: tasks.filter((t) => t.column === "completed").length,
      hours: tasks.reduce((s, t) => s + t.estimatedHours, 0),
    };
  }, [tasksQuery.data, project]);

  return (
    <div className="space-y-4">
      <PageHeader
        title={project ? `${project.name} — ${project.courseCode}` : "Project boards"}
        subtitle={`${stats.completed}/${stats.total} tasks completed · ${stats.hours % 1 === 0 ? stats.hours : stats.hours.toFixed(1)}h estimated across the board`}
        actions={
          <>
            <div className="mr-1 hidden items-center -space-x-2 sm:flex">
              {TEAM_MEMBERS.map((m) => (
                <Avatar key={m.id} className="h-8 w-8 border-2 border-white shadow-sm" title={m.name}>
                  <AvatarFallback className="bg-brand-soft text-[11px] font-bold text-brand">{m.initials}</AvatarFallback>
                </Avatar>
              ))}
            </div>
            {user?.role === "student" && (
              <Button variant="outline" className="bg-card" onClick={() => setBoardOpen(true)}>New board</Button>
            )}
            <Button className="bg-brand text-white hover:bg-brand/90" disabled={!project?.canManage} onClick={() => setAddOpen(true)}>
              <Plus className="h-4 w-4" /> Add task
            </Button>
            <Button variant="outline" className="bg-card" disabled={!project} onClick={() => void openChat()}>
              <MessageCircle className="h-4 w-4" /> Group chat
            </Button>
          </>
        }
      />

      <ProjectGroupsPanel />

      {projects.length > 1 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border/70 bg-card px-4 py-2.5 shadow-card">
          <label htmlFor="board-select" className="text-xs font-medium text-muted-foreground">Viewing board</label>
          <select
            id="board-select"
            value={project?.id ?? ""}
            onChange={(e) => selectProject(e.target.value)}
            className="h-8 max-w-full rounded-md border border-border bg-card px-2 text-xs text-foreground"
          >
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.courseCode} ({p.members.length})</option>)}
          </select>
          <span className="text-[11px] text-muted-foreground">{projects.length} boards</span>
        </div>
      )}

      {project && (
        <div id="group-board" className="scroll-mt-20 rounded-xl border border-border/70 bg-card p-4 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-foreground">Project team roles</h2>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Roles requested by the instructor: {project.roleRequirements.length ? project.roleRequirements.join(", ") : "Flexible team"}
              </p>
            </div>
            <div className="flex items-center gap-2">
              {project.canManage && (
                <Button variant="outline" size="sm" className="bg-card" onClick={() => (editingRoles ? setEditingRoles(false) : startEditingRoles())}>
                  {editingRoles ? "Cancel" : "Set roles"}
                </Button>
              )}
              <Button variant="outline" size="sm" className="bg-card" onClick={() => void openChat()}>
                <MessageCircle className="h-3.5 w-3.5" /> Open group chat
              </Button>
            </div>
          </div>
          {editingRoles && project.canManage && (
            <div className="mt-3 grid gap-2 rounded-lg border border-border/60 bg-muted/20 p-3">
              <label className="text-[11px] font-medium text-muted-foreground">
                Required roles (comma separated)
                <Input
                  value={roleRequirements}
                  onChange={(event) => setRoleRequirements(event.target.value)}
                  className="mt-1 h-8 bg-card text-xs"
                  placeholder="Frontend, Backend, Presenter"
                />
              </label>
              <div className="grid gap-2 sm:grid-cols-2">
                {TEAM_MEMBERS.map((member) => (
                  <label key={member.id} className="text-[11px] font-medium text-muted-foreground">
                    {member.name}
                    <Input
                      value={memberRoles[member.id] ?? "Member"}
                      onChange={(event) => setMemberRoles((current) => ({ ...current, [member.id]: event.target.value }))}
                      className="mt-1 h-8 bg-card text-xs"
                    />
                  </label>
                ))}
              </div>
              <Button size="sm" className="w-fit bg-brand text-white hover:bg-brand/90" onClick={() => saveRoles.mutate()} disabled={saveRoles.isPending}>
                {saveRoles.isPending ? "Saving…" : "Save team roles"}
              </Button>
            </div>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {TEAM_MEMBERS.map((member) => (
              <span key={member.id} className="rounded-full bg-brand-soft px-2.5 py-1 text-[11px] font-medium text-brand">
                {member.name} · {member.role}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="grid gap-4 xl:grid-cols-4">
        <div className="xl:col-span-3">
          <KanbanBoard />
        </div>
        <div className="xl:col-span-1">
          <ActivityFeed />
          <p className="mt-3 flex items-center gap-1.5 px-1 text-[11px] text-muted-foreground">
            <GitBranch className="h-3 w-3" /> Drag cards between columns — changes save automatically.
          </p>
        </div>
      </div>

      <AddTaskDialog open={addOpen} onOpenChange={setAddOpen} />
      {boardOpen && <NewBoardDialog onClose={() => setBoardOpen(false)} onCreated={selectProject} />}
    </div>
  );
}
