"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Eye, Heart, MessageSquare, MessageSquarePlus, Pin } from "lucide-react";
import { formatDistanceToNow } from "date-fns";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { PageHeader } from "@/components/common/page-header";
import { api } from "@/lib/api";
import type { Discussion } from "@/types";
import { DiscussionThreadDialog } from "@/components/features/discussions/discussion-thread-dialog";
import { NewDiscussionDialog } from "@/components/features/discussions/new-discussion-dialog";
import { ROLE_META, type ForumRole } from "@/components/features/discussions/role-meta";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";
import { initialsOf } from "@/components/features/instructor/instructor-shared";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// /discussions — course forum threads with search, course
// filter, sorting, pinning and accepted-answer flows.
// ============================================================

type SortKey = "latest" | "liked" | "replies";

export default function DiscussionsPage() {
  const discussionsQuery = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });
  const coursesQuery = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  const [search, setSearch] = useState("");
  const [courseFilter, setCourseFilter] = useState("all");
  const [sort, setSort] = useState<SortKey>("latest");
  const [openId, setOpenId] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);

  const courses = coursesQuery.data ?? [];

  const threads = useMemo(() => {
    const list = discussionsQuery.data ?? [];
    const filtered = list.filter((d) => {
      if (courseFilter !== "all" && d.courseId !== courseFilter) return false;
      return matchesSearch(search, d.title, d.body, d.tags);
    });
    const sorted = [...filtered].sort((a, b) => {
      if (sort === "liked") return b.likes - a.likes;
      if (sort === "replies") return b.replies.length - a.replies.length;
      return new Date(b.at).getTime() - new Date(a.at).getTime();
    });
    // Pinned threads always float to the top.
    return sorted.sort((a, b) => Number(b.pinned ?? false) - Number(a.pinned ?? false));
  }, [discussionsQuery.data, search, courseFilter, sort]);
  const paged = usePagination(threads, `${search}|${courseFilter}`);

  const openThread = openId ? (discussionsQuery.data ?? []).find((d) => d.id === openId) ?? null : null;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Discussions"
        subtitle="Course forums — ask questions, compare notes and mark accepted answers."
        actions={
          <Button className="bg-brand text-white hover:bg-brand/90" onClick={() => setNewOpen(true)}>
            <MessageSquarePlus className="h-4 w-4" /> New discussion
          </Button>
        }
      />

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={search} onChange={setSearch} placeholder="Search titles, bodies, tags…" label="Search discussions" size="md" className="min-w-[220px] flex-1" />
        <CourseSelect value={courseFilter} onValueChange={setCourseFilter} courses={courses} allOption triggerClassName="h-9 w-44 bg-card text-xs" />
        <Select value={sort} onValueChange={(v) => setSort(v as SortKey)}>
          <SelectTrigger className="h-9 w-36 bg-card text-xs"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="latest">Latest</SelectItem>
            <SelectItem value="liked">Most liked</SelectItem>
            <SelectItem value="replies">Most replies</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {/* Thread list */}
      {discussionsQuery.isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28 w-full rounded-xl" />)}
        </div>
      ) : threads.length === 0 ? (
        <EmptyState
          icon={MessageSquare}
          title="No discussions found"
          description="Try a different search or course filter — or start the conversation yourself."
          action={
            <Button className="bg-brand text-white hover:bg-brand/90" onClick={() => setNewOpen(true)}>
              <MessageSquarePlus className="h-4 w-4" /> New discussion
            </Button>
          }
        />
      ) : (
        <div className="space-y-3">
          {paged.items.map((d) => {
            const hasAccepted = d.replies.some((r) => r.accepted);
            return (
              <Card
                key={d.id}
                role="button"
                tabIndex={0}
                onClick={() => setOpenId(d.id)}
                onKeyDown={(e) => { if (e.key === "Enter") setOpenId(d.id); }}
                className="cursor-pointer rounded-xl border-border/70 shadow-card transition-all hover:border-brand/40 hover:shadow-card-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40"
              >
                <CardContent className="p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    {d.pinned && <Pin className="h-3.5 w-3.5 text-brand" />}
                    <StatusBadge tone="brand">{d.courseCode}</StatusBadge>
                    {hasAccepted && <StatusBadge tone="success"><CheckCircle2 className="h-3 w-3" /> Answered</StatusBadge>}
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {formatDistanceToNow(new Date(d.at), { addSuffix: true })}
                    </span>
                  </div>

                  <h3 className="mt-1.5 text-sm font-semibold text-foreground">{d.title}</h3>
                  <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-muted-foreground">{d.body}</p>

                  <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <span className="flex items-center gap-1.5">
                      <Avatar className="h-5 w-5">
                        <AvatarFallback className="bg-muted text-[8px] font-bold text-foreground/70">{initialsOf(d.author)}</AvatarFallback>
                      </Avatar>
                      <span className="text-[11px] font-medium text-foreground">{d.author}</span>
                      <StatusBadge tone={ROLE_META[d.authorRole as ForumRole].tone} dot={false}>
                        {ROLE_META[d.authorRole as ForumRole].label}
                      </StatusBadge>
                    </span>
                    {d.tags.map((t) => (
                      <span key={t} className="rounded-full border border-border px-1.5 py-px text-[10px] text-muted-foreground">#{t}</span>
                    ))}
                    <span className="ml-auto flex items-center gap-3 text-[11px] text-muted-foreground">
                      <span className="flex items-center gap-1"><MessageSquare className="h-3 w-3" /> {d.replies.length}</span>
                      <span className="flex items-center gap-1"><Heart className="h-3 w-3" /> {d.likes}</span>
                      <span className="flex items-center gap-1"><Eye className="h-3 w-3" /> {d.views}</span>
                    </span>
                  </div>
                </CardContent>
              </Card>
            );
          })}
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="discussions" />
        </div>
      )}

      <DiscussionThreadDialog
        discussion={openThread}
        open={openId !== null}
        onOpenChange={(o) => { if (!o) setOpenId(null); }}
      />
      <NewDiscussionDialog open={newOpen} onOpenChange={setNewOpen} courses={courses} />
    </div>
  );
}
