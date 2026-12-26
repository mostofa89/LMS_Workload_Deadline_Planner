"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useMemo } from "react";
import {
  BookOpen,
  Check,
  FileText,
  HelpCircle,
  PlayCircle,
  type LucideIcon,
} from "lucide-react";
import type { Course, Lesson, Module } from "@/types";
import { toast } from "sonner";
import { Checkbox } from "@/components/ui/checkbox";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

// ============================================================
// Course details · Modules tab — accordion of modules with
// lesson-level completion toggles (local state + toasts).
// Includes a deterministic fallback generator for courses
// that have no curated module data.
// ============================================================

const LESSON_ICONS: Record<Lesson["type"], { icon: LucideIcon; tile: string }> = {
  video: { icon: PlayCircle, tile: "bg-info-soft text-info" },
  pdf: { icon: FileText, tile: "bg-danger-soft text-danger" },
  reading: { icon: BookOpen, tile: "bg-brand-soft text-brand" },
  quiz: { icon: HelpCircle, tile: "bg-warning-soft text-warning" },
};

export function synthModulesFor(course: Course): Module[] {
  const blueprint: { title: string; lessons: { title: string; duration: string; type: Lesson["type"] }[] }[] = [
    {
      title: "Foundations & Core Concepts",
      lessons: [
        { title: "Introduction and course roadmap", duration: "12:40", type: "video" },
        { title: "Core principles walkthrough", duration: "18:05", type: "video" },
        { title: "Chapter 1 — essential reading", duration: "10 pages", type: "reading" },
        { title: "Warm-up checkpoint quiz", duration: "10 min", type: "quiz" },
      ],
    },
    {
      title: "Applied Techniques & Practice",
      lessons: [
        { title: "Techniques in practice", duration: "16:30", type: "video" },
        { title: "Guided lab worksheet", duration: "PDF · 0.9 MB", type: "pdf" },
        { title: "Case study analysis", duration: "14:20", type: "video" },
      ],
    },
    {
      title: "Advanced Topics & Review",
      lessons: [
        { title: "Advanced scenarios deep-dive", duration: "19:15", type: "video" },
        { title: "Seminal paper walkthrough", duration: "12 pages", type: "reading" },
        { title: "Module checkpoint quiz", duration: "15 min", type: "quiz" },
      ],
    },
  ];

  const totalLessons = blueprint.reduce((s, m) => s + m.lessons.length, 0);
  const doneTarget = Math.round((course.progress / 100) * totalLessons);

  let running = 0;
  return blueprint.map((m, mi) => {
    const lessons: Lesson[] = m.lessons.map((l) => {
      const completed = running < doneTarget;
      running += 1;
      return { ...l, id: `${course.id}-sl${mi}-${l.title}`, completed };
    });
    return {
      id: `${course.id}-sm${mi + 1}`,
      title: m.title,
      lessons,
      completed: lessons.every((l) => l.completed),
    };
  });
}

export function CourseModulesTab({
  modules,
  overrides,
  loading,
  onToggleLesson,
  onToggleModule,
}: {
  modules: Module[];
  overrides: Record<string, boolean>;
  loading: boolean;
  onToggleLesson: (lessonId: string, next: boolean, lessonTitle: string) => void;
  onToggleModule: (module: Module, next: boolean) => void;
}) {
  const isDone = (id: string, base: boolean) => overrides[id] ?? base;

  const defaultOpen = useMemo(() => {
    const firstOpen = modules.find((m) => !m.completed)?.id ?? modules[0]?.id;
    return firstOpen ? [firstOpen] : [];
  }, [modules]);

  if (loading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="rounded-xl border border-border/70 bg-card p-4">
            <Skeleton className="h-4 w-56" />
            <Skeleton className="mt-3 h-3 w-full" />
            <Skeleton className="mt-2 h-3 w-2/3" />
          </div>
        ))}
      </div>
    );
  }

  if (modules.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-border bg-card/50 px-6 py-10 text-center text-xs text-muted-foreground">
        Module content for this course will appear here once the instructor publishes it.
      </p>
    );
  }

  return (
    <Accordion type="multiple" defaultValue={defaultOpen} className="space-y-2.5">
      {modules.map((m) => {
        const lessonsDone = m.lessons.filter((l) => isDone(l.id, l.completed)).length;
        const moduleDone = lessonsDone === m.lessons.length;
        const pct = Math.round((lessonsDone / m.lessons.length) * 100);
        return (
          <AccordionItem
            key={m.id}
            value={m.id}
            className="rounded-xl border border-border/70 bg-card px-4 shadow-card last:border-b"
          >
            <div className="flex items-center gap-3">
              <Checkbox
                checked={moduleDone}
                onCheckedChange={(v) => onToggleModule(m, v === true)}
                aria-label={moduleDone ? `Reopen ${m.title}` : `Mark ${m.title} complete`}
              />
              <AccordionTrigger className="flex-1 py-3.5 hover:no-underline">
                <div className="flex flex-1 items-center gap-3 pr-2 text-left">
                  <div className="min-w-0 flex-1">
                    <p
                      className={cn(
                        "truncate text-[13px] font-medium text-foreground",
                        moduleDone && "text-muted-foreground line-through",
                      )}
                    >
                      {m.title}
                    </p>
                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                      {lessonsDone}/{m.lessons.length} lessons · {moduleDone ? "Completed" : "In progress"}
                    </p>
                  </div>
                  <div className="hidden w-24 items-center gap-2 sm:flex">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                      <div className="h-full rounded-full bg-brand transition-all" style={{ width: `${pct}%` }} />
                    </div>
                    <span className="text-[10px] font-medium text-muted-foreground">{pct}%</span>
                  </div>
                </div>
              </AccordionTrigger>
            </div>
            <AccordionContent className="pb-4 pt-0">
              <div className="divide-y divide-border/50">
                {m.lessons.map((l) => {
                  const done = isDone(l.id, l.completed);
                  const meta = LESSON_ICONS[l.type];
                  const Icon = meta.icon;
                  return (
                    <button
                      key={l.id}
                      type="button"
                      onClick={() => onToggleLesson(l.id, !done, l.title)}
                      className="flex w-full items-center gap-3 rounded-md px-2 py-2.5 text-left transition-colors hover:bg-muted/40"
                      aria-pressed={done}
                    >
                      <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-md", meta.tile)}>
                        <Icon className="h-3.5 w-3.5" />
                      </span>
                      <span
                        className={cn(
                          "flex-1 truncate text-xs text-foreground",
                          done && "text-muted-foreground line-through",
                        )}
                      >
                        {l.title}
                      </span>
                      <span className="shrink-0 text-[11px] text-muted-foreground">{l.duration}</span>
                      <span
                        className={cn(
                          "flex h-5 w-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                          done ? "border-success bg-success text-white" : "border-border bg-card",
                        )}
                      >
                        {done && <Check className="h-3 w-3" aria-hidden="true" />}
                      </span>
                    </button>
                  );
                })}
              </div>
            </AccordionContent>
          </AccordionItem>
        );
      })}
    </Accordion>
  );
}
