"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useMemo } from "react";
import {
  CalendarDays,
  Download,
  ExternalLink,
  FileArchive,
  FileCode,
  FileSpreadsheet,
  FileText,
  Link2,
  type LucideIcon,
} from "lucide-react";
import { toast } from "sonner";
import { api, errorMessage } from "@/lib/api";
import type { Assignment, Course, Module } from "@/types";
import { SectionTitle } from "@/components/common/page-header";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";

// ============================================================
// Course details · Resources tab — syllabus, per-module
// slides, dataset/starter files and useful links, each with a
// functional "Download" action (toast feedback).
// ============================================================

interface ResourceItem {
  icon: LucideIcon;
  tile: string;
  name: string;
  meta: string;
  fileId?: string;
}

function attachmentIcon(type: string): { icon: LucideIcon; tile: string } {
  if (type === "zip") return { icon: FileArchive, tile: "bg-warning-soft text-warning" };
  if (type === "code") return { icon: FileCode, tile: "bg-info-soft text-info" };
  if (type === "csv") return { icon: FileSpreadsheet, tile: "bg-success-soft text-success" };
  return { icon: FileText, tile: "bg-danger-soft text-danger" };
}

export function CourseResourcesTab({
  course,
  modules,
  assignments,
  loadingModules,
  loadingAssignments,
}: {
  course: Course;
  modules: Module[];
  assignments: Assignment[];
  loadingModules: boolean;
  loadingAssignments: boolean;
}) {
  const sections = useMemo(() => {
    const materials: ResourceItem[] = [
      { icon: FileText, tile: "bg-danger-soft text-danger", name: `${course.code} Syllabus.pdf`, meta: "PDF · 620 KB" },
      {
        icon: CalendarDays,
        tile: "bg-brand-soft text-brand",
        name: "Semester schedule & office hours",
        meta: "Updated weekly by the instructor",
      },
    ];

    const slides: ResourceItem[] = modules
      .slice(0, 4)
      .map((m, i) => ({
        icon: FileText,
        tile: "bg-info-soft text-info",
        name: `Module ${i + 1} — ${m.title} (slides)`,
        meta: "PDF · ~2.4 MB",
      }));

    const datasets: ResourceItem[] = [];
    const seen = new Set<string>();
    for (const a of assignments) {
      for (const att of a.attachments) {
        if (datasets.length >= 4) break;
        if (seen.has(att.name)) continue;
        seen.add(att.name);
        const meta = attachmentIcon(att.type);
        datasets.push({
          icon: meta.icon,
          tile: meta.tile,
          name: att.name,
          meta: `${att.type.toUpperCase()} · ${att.size}`,
          fileId: att.id,
        });
      }
    }

    const links: ResourceItem[] = [
      { icon: Link2, tile: "bg-purple-soft text-purple", name: `${course.code} reading list`, meta: "Curated references & papers" },
      { icon: ExternalLink, tile: "bg-brand-soft text-brand", name: "University library portal", meta: "Off-campus access enabled" },
    ];

    return [
      { title: "Course materials", items: materials },
      { title: "Lecture slides", items: slides },
      { title: "Datasets & starter files", items: datasets },
      { title: "Useful links", items: links },
    ];
  }, [course, modules, assignments]);

  const download = (item: ResourceItem) => {
    const action = item.fileId
      ? api.downloadFile(item.fileId, item.name)
      : Promise.resolve(api.downloadText(item.name, `${item.name}\n\nCourse resource: ${course.code}\n`));
    void action
      .then(() => toast.success(`Download started — ${item.name}`))
      .catch((error) => toast.error("Download failed", { description: errorMessage(error) }));
  };

  return (
    <div className="space-y-5">
      {sections.map((section) => (
        <section key={section.title}>
          <SectionTitle title={section.title} />
          <div className="grid gap-2.5 md:grid-cols-2">
            {section.title === "Lecture slides" && loadingModules ? (
              Array.from({ length: 2 }).map((_, i) => (
                <div key={i} className="h-14 animate-pulse rounded-xl border border-border/70 bg-card" />
              ))
            ) : section.title === "Datasets & starter files" && loadingAssignments ? (
              Array.from({ length: 2 }).map((_, i) => (
                <div key={i} className="h-14 animate-pulse rounded-xl border border-border/70 bg-card" />
              ))
            ) : section.items.length === 0 ? (
              <p className="text-xs text-muted-foreground md:col-span-2">
                {section.title === "Datasets & starter files"
                  ? "No datasets published yet for this course."
                  : "Content will appear here once published."}
              </p>
            ) : (
              section.items.map((item) => {
                const Icon = item.icon;
                return (
                  <div
                    key={item.name}
                    className="flex items-center gap-3 rounded-xl border border-border/70 bg-card p-3.5 shadow-card transition-shadow hover:shadow-card-hover"
                  >
                    <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${item.tile}`}>
                      <Icon className="h-4 w-4" />
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-medium text-foreground">{item.name}</p>
                      <p className="truncate text-[11px] text-muted-foreground">{item.meta}</p>
                    </div>
                    {section.title === "Useful links" ? (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 gap-1 bg-card text-[11px]"
                        onClick={() => toast.info(`Opening ${item.name}…`)}
                      >
                        Open
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </Button>
                    ) : (
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 gap-1 bg-card text-[11px]"
                        onClick={() => download(item)}
                      >
                        <Download className="h-3 w-3" aria-hidden="true" />
                        Download
                      </Button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>
      ))}
    </div>
  );
}
