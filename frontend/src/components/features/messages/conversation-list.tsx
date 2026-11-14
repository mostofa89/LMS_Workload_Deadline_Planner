"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { SquarePen } from "lucide-react";
import { format, isToday } from "date-fns";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { cn } from "@/lib/utils";
import type { Conversation } from "./message-types";
import { SearchInput } from "@/components/common/search-input";
import { matchesSearch } from "@/lib/search";
import { usePagination } from "@/lib/pagination";
import { PaginationBar } from "@/components/common/pagination-bar";

// ============================================================
// Conversation list — searchable, unread badges, online dots.
// ============================================================

export function ConversationList({
  conversations, selectedId, onSelect, search, onSearchChange, onCompose,
}: {
  conversations: Conversation[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  search: string;
  onSearchChange: (v: string) => void;
  onCompose: () => void;
}) {
  const filtered = conversations.filter((c) => matchesSearch(search, c.withName, c.lastMessage));
  const paged = usePagination(filtered, search);

  const fmtTime = (iso: string) => {
    const d = new Date(iso);
    return isToday(d) ? format(d, "HH:mm") : format(d, "d MMM");
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b border-border/60 p-3">
        <SearchInput value={search} onChange={onSearchChange} placeholder="Search conversations…" label="Search conversations" size="sm" className="flex-1" />
        <button
          onClick={onCompose}
          aria-label="New message"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand text-white transition-colors hover:bg-brand/90"
        >
          <SquarePen className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto scroll-slim">
        {filtered.length === 0 ? (
          <p className="px-4 py-8 text-center text-xs text-muted-foreground">No conversations match your search.</p>
        ) : (
          paged.items.map((c) => (
            <button
              key={c.id}
              onClick={() => onSelect(c.id)}
              className={cn(
                "flex w-full items-start gap-3 border-b border-border/50 px-3 py-3 text-left transition-colors hover:bg-muted/50",
                selectedId === c.id && "bg-brand-soft/40",
              )}
              aria-current={selectedId === c.id}
            >
              <span className="relative shrink-0">
                <Avatar className="h-9 w-9 border border-border/60">
                  <AvatarFallback className="text-[11px] font-bold text-white" style={{ backgroundColor: c.color }}>
                    {c.initials}
                  </AvatarFallback>
                </Avatar>
                {c.online && (
                  <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-success" aria-label="Online" />
                )}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-semibold text-foreground">{c.withName}</span>
                  <span className="shrink-0 text-[10px] text-muted-foreground">{fmtTime(c.lastAt)}</span>
                </span>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{c.role}</span>
                <span className="mt-1 flex items-center justify-between gap-2">
                  <span className="truncate text-xs text-foreground/70">{c.lastMessage}</span>
                  {c.unread > 0 && (
                    <span className="flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-semibold text-white">
                      {c.unread}
                    </span>
                  )}
                </span>
              </span>
            </button>
          ))
        )}
        <PaginationBar {...paged} onPageChange={paged.setPage} noun="conversations" className="px-3" />
      </div>
    </div>
  );
}
