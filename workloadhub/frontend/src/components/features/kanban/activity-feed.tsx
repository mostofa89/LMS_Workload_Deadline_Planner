"use client";

// Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { formatDistanceToNow } from "date-fns";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { initialsOf } from "@/components/features/instructor/instructor-shared";

// ============================================================
// Activity feed — latest board events with avatars and
// relative times. Move actions prepend locally on the board.
// ============================================================

const ACTION_STYLES: Record<string, string> = {
  moved: "text-brand",
  commented: "text-info",
  completed: "text-success",
  created: "text-purple",
};

export function ActivityFeed() {
  const { data, isLoading } = useQuery({
    queryKey: ["kanban-activity"],
    queryFn: () => api.getKanbanActivity(),
  });

  return (
    <Card className="rounded-xl border-border/70 shadow-card">
      <CardHeader className="p-4 pb-2">
        <CardTitle className="text-sm font-semibold">Activity</CardTitle>
      </CardHeader>
      <CardContent className="max-h-[520px] space-y-3 overflow-y-auto p-4 pt-0 scroll-slim">
        {isLoading
          ? Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="flex gap-2.5">
                <Skeleton className="h-7 w-7 rounded-full" />
                <div className="flex-1 space-y-1.5">
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-2.5 w-16" />
                </div>
              </div>
            ))
          : (data ?? []).map((a) => {
              const initials = initialsOf(a.member);
              return (
                <div key={a.id} className="flex gap-2.5">
                  <Avatar className="h-7 w-7 border border-border/60">
                    <AvatarFallback className="bg-purple-soft text-[10px] font-bold text-purple">{initials}</AvatarFallback>
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs leading-snug text-foreground/70">
                      <span className="font-semibold text-foreground">{a.member}</span>{" "}
                      <span className={cn("font-medium", ACTION_STYLES[a.action] ?? "text-muted-foreground")}>{a.action}</span>{" "}
                      <span className="font-medium text-foreground">{a.target}</span>
                    </p>
                    <p className="mt-0.5 text-[10px] text-muted-foreground">
                      {formatDistanceToNow(new Date(a.at), { addSuffix: true })}
                    </p>
                  </div>
                </div>
              );
            })}
      </CardContent>
    </Card>
  );
}
