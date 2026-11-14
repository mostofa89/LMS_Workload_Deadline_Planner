"use client";

// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/common/states";
import { StatusBadge, PriorityBadge, ROLE_TONES } from "@/components/common/badges";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { LifeBuoy } from "lucide-react";
import { TicketDetail } from "./ticket-detail";
import { CATEGORY_LABELS, STATUS_LABELS, STATUS_TONES, type TicketCategory, TICKET_STATUSES } from "./support-shared";
import { timeAgo } from "@/components/features/instructor/instructor-shared";
import { cn } from "@/lib/utils";
import type { SupportTicket } from "@/types";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// Support — tickets workspace
// Left: filterable ticket list · Right: conversation & actions
// ============================================================

const CATEGORY_TABS: { value: string; label: string }[] = [
  { value: "all", label: "All" },
  { value: "extension_dispute", label: "Extension disputes" },
  { value: "login_problem", label: "Login problems" },
  { value: "access_problem", label: "Access problems" },
  { value: "grade_issue", label: "Grade issues" },
];

export function TicketsWorkspace() {
  const ticketsQ = useQuery({ queryKey: ["tickets"], queryFn: () => api.getTickets() });
  const { user } = useAuth();
  const agentName = user?.role === "support" && user.name ? user.name : "Tomas Lindqvist";

  const [category, setCategory] = useState<string>("all");
  const [status, setStatus] = useState<string>("all");
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const tickets = ticketsQ.data ?? [];

  const filtered = useMemo(() => {
    return tickets.filter((t) => {
      if (category !== "all" && t.category !== category) return false;
      if (status !== "all" && t.status !== status) return false;
      if (!matchesSearch(search, t.id, t.subject, t.userName)) return false;
      return true;
    });
  }, [tickets, category, status, search]);
  const paged = usePagination(filtered, `${search}|${category}|${status}`);

  const selected: SupportTicket | null =
    filtered.find((t) => t.id === selectedId) ?? tickets.find((t) => t.id === selectedId) ?? filtered[0] ?? null;

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <Tabs value={category} onValueChange={setCategory}>
          <TabsList className="h-8 bg-card p-0.5 shadow-card">
            {CATEGORY_TABS.map((c) => (
              <TabsTrigger key={c.value} value={c.value} className="px-2.5 text-[11px]">
                {c.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <Select value={status} onValueChange={setStatus}>
          <SelectTrigger className="ml-auto h-8 w-[130px] bg-card text-xs" aria-label="Filter by status">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All statuses</SelectItem>
            {TICKET_STATUSES.map((s) => (
              <SelectItem key={s} value={s} className="text-xs">{STATUS_LABELS[s]}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <SearchInput value={search} onChange={setSearch} placeholder="Search id, subject, user…" label="Search tickets" size="sm" inputClassName="w-52" />
      </div>

      {/* Two-pane workspace */}
      <div className="grid gap-4 lg:grid-cols-[minmax(300px,380px)_1fr]">
        {/* Left — list */}
        <div className="max-h-[560px] space-y-2 overflow-y-auto scroll-slim pr-1">
          {ticketsQ.isLoading ? (
            Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)
          ) : filtered.length ? (
            paged.items.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setSelectedId(t.id)}
                aria-pressed={selected?.id === t.id}
                className={cn(
                  "w-full rounded-xl border p-3 text-left shadow-card transition-all",
                  selected?.id === t.id
                    ? "border-brand/50 bg-brand-soft/40 ring-1 ring-brand/30"
                    : "border-border/70 bg-card hover:shadow-card-hover",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-semibold text-brand">{t.id}</span>
                  <span className="text-[10px] text-muted-foreground">{timeAgo(t.updatedAt)}</span>
                </div>
                <p className="mt-1 truncate text-xs font-semibold text-foreground">{t.subject}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <StatusBadge tone={STATUS_TONES[t.status]}>{STATUS_LABELS[t.status]}</StatusBadge>
                  <PriorityBadge priority={t.priority} />
                  <StatusBadge tone={ROLE_TONES[t.userRole]} dot={false} className="capitalize">{t.userName}</StatusBadge>
                  <span className="text-[10px] text-muted-foreground">{CATEGORY_LABELS[t.category as TicketCategory]}</span>
                </div>
              </button>
            ))
          ) : (
            <EmptyState
              icon={LifeBuoy}
              title="No tickets match"
              description="Try a different category, status or search term."
              className="py-8"
            />
          )}
          <PaginationBar {...paged} onPageChange={paged.setPage} noun="tickets" />
        </div>

        {/* Right — detail */}
        <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
          {ticketsQ.isLoading || !selected ? (
            <Skeleton className="h-96 w-full" />
          ) : (
            <TicketDetail ticket={selected} agentName={agentName} />
          )}
        </div>
      </div>
    </div>
  );
}
