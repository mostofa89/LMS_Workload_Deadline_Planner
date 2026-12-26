"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { LayoutGrid, List, SearchX } from "lucide-react";
import { api } from "@/lib/api";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CourseCard, CourseCardSkeleton, CourseRow } from "@/components/features/courses/course-card";
import { cn } from "@/lib/utils";
import { useAuth } from "@/contexts/auth-context";
import { errorMessage } from "@/lib/api";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// Courses listing — search + semester/department/status
// filters with functional grid / list view toggle.
// ============================================================

type ViewMode = "grid" | "list";
type StatusFilter = "all" | "active" | "completed" | "upcoming";

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "active", label: "In progress" },
  { value: "completed", label: "Completed" },
  { value: "upcoming", label: "Upcoming" },
];

export default function CoursesPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const isStudent = user?.role === "student";
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const catalogQ = useQuery({ queryKey: ["course-catalog"], queryFn: api.getCourseCatalog, enabled: isStudent });
  const enroll = useMutation({
    mutationFn: (sectionId: string) => api.enrollInCourse(sectionId),
    onSuccess: () => {
      toast.success("Course enrollment successful");
      void queryClient.invalidateQueries({ queryKey: ["calendar-events"] });
      queryClient.invalidateQueries({ queryKey: ["courses"] });
      queryClient.invalidateQueries({ queryKey: ["course-catalog"] });
    },
    onError: (error) => toast.error("Could not enroll in the course", { description: errorMessage(error) }),
  });
  const courses = isStudent ? (catalogQ.data ?? []) : (coursesQ.data ?? []);

  const [search, setSearch] = useState("");
  const [semester, setSemester] = useState("all");
  const [department, setDepartment] = useState("all");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [view, setView] = useState<ViewMode>("grid");

  const departments = useMemo(
    () => [...new Set(courses.map((c) => c.department))].sort(),
    [courses],
  );
  const semesters = useMemo(() => [...new Set(courses.map((c) => c.semester))].sort(), [courses]);

  const filtered = useMemo(() => {
    return courses.filter((c) => {
      if (!matchesSearch(search, c.name, c.code)) return false;
      if (semester !== "all" && c.semester !== semester) return false;
      if (department !== "all" && c.department !== department) return false;
      if (status !== "all" && c.status !== status) return false;
      return true;
    });
  }, [courses, search, semester, department, status]);
  const paged = usePagination(filtered, `${search}|${semester}|${department}|${status}`);

  const hasActiveFilters = search !== "" || semester !== "all" || department !== "all" || status !== "all";

  const clearFilters = () => {
    setSearch("");
    setSemester("all");
    setDepartment("all");
    setStatus("all");
  };

  return (
    <div className="space-y-4">
      {(coursesQ.isError || catalogQ.isError) && <p role="alert">{errorMessage(coursesQ.error ?? catalogQ.error)}</p>}
      <PageHeader
        title={isStudent ? "Course catalog" : "My Courses"}
        subtitle={isStudent ? "Browse all active courses and enroll in the sections you want to take" : "Browse your enrollments, track completion and jump back into learning"}
      />

      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div className="flex flex-1 flex-col gap-2 sm:flex-row sm:items-center">
          <SearchInput value={search} onChange={setSearch} placeholder="Search by name or code…" label="Search courses" size="md" className="flex-1 sm:max-w-xs" />
          <div className="flex flex-wrap items-center gap-2">
            <Select value={semester} onValueChange={setSemester}>
              <SelectTrigger className="h-9 w-[130px] text-xs" aria-label="Filter by semester">
                <SelectValue placeholder="Semester" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all" className="text-xs">All semesters</SelectItem>
                {semesters.map((s) => (
                  <SelectItem key={s} value={s} className="text-xs">{s}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={department} onValueChange={setDepartment}>
              <SelectTrigger className="h-9 w-[150px] text-xs" aria-label="Filter by department">
                <SelectValue placeholder="Department" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all" className="text-xs">All departments</SelectItem>
                {departments.map((d) => (
                  <SelectItem key={d} value={d} className="text-xs">{d}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={status} onValueChange={(v) => setStatus(v as StatusFilter)}>
              <SelectTrigger className="h-9 w-[130px] text-xs" aria-label="Filter by status">
                <SelectValue placeholder="Status" />
              </SelectTrigger>
              <SelectContent>
                {STATUS_OPTIONS.map((o) => (
                  <SelectItem key={o.value} value={o.value} className="text-xs">{o.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        <div className="flex items-center justify-between gap-2 sm:justify-end">
          <p className="text-xs text-muted-foreground sm:hidden" aria-live="polite">
            {filtered.length} result{filtered.length === 1 ? "" : "s"}
          </p>
          <div
            className="flex items-center rounded-lg border border-border/70 bg-muted/40 p-0.5"
            role="tablist"
            aria-label="View mode"
          >
            <button
              type="button"
              role="tab"
              aria-selected={view === "grid"}
              aria-label="Grid view"
              onClick={() => setView("grid")}
              className={cn(
                "rounded-md p-1.5 transition-colors",
                view === "grid" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === "list"}
              aria-label="List view"
              onClick={() => setView("list")}
              className={cn(
                "rounded-md p-1.5 transition-colors",
                view === "list" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              <List className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      <p className="hidden text-xs text-muted-foreground sm:block" aria-live="polite">
        Showing {filtered.length} of {courses.length} courses
        {hasActiveFilters && " · filters applied"}
      </p>

      {coursesQ.isLoading ? (
        view === "grid" ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <CourseCardSkeleton key={i} />
            ))}
          </div>
        ) : (
          <div className="space-y-3">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-16 animate-pulse rounded-xl border border-border/70 bg-card" />
            ))}
          </div>
        )
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={SearchX}
          title="No courses match your filters"
          description="Try adjusting your search terms or clearing the active filters to see all enrollments."
          action={
            hasActiveFilters ? (
              <Button variant="outline" size="sm" onClick={clearFilters}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : view === "grid" ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {paged.items.map((course) => (
            <CourseCard key={course.id} course={course} onEnroll={(c) => enroll.mutate(c.id)} enrolling={enroll.isPending && enroll.variables === course.id} />
          ))}
        </div>
      ) : (
        <div className="space-y-3">
          {paged.items.map((course) => (
            <CourseRow key={course.id} course={course} onEnroll={(c) => enroll.mutate(c.id)} enrolling={enroll.isPending && enroll.variables === course.id} />
          ))}
        </div>
      )}
      <PaginationBar {...paged} onPageChange={paged.setPage} noun="courses" />
    </div>
  );
}
