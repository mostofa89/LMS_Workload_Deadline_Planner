"use client";

// Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { BookOpen, ClipboardList, Search, Sparkles } from "lucide-react";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { useNavItems } from "@/hooks/use-nav-items";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { useCapabilities } from "@/hooks/use-capabilities";
import type { NavItem } from "@/lib/constants";
import { NavIcon } from "./nav-icon";

export function GlobalSearch() {
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const { user } = useAuth();

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, []);

  const nav = useNavItems();
  // Course search needs courses.access (advisor / parent / support lack it)
  // — gate the query so the header never fires an avoidable 403.
  const { can } = useCapabilities();
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses, enabled: can("courses.access") });
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments, enabled: process.env.NEXT_PUBLIC_FULL_LMS === "true" });
  const courses = coursesQ.data ?? [];
  const assignments = assignmentsQ.data ?? [];

  const run = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="hidden h-9 w-56 items-center gap-2 rounded-full border border-border/80 bg-muted/50/80 px-3 text-xs text-muted-foreground transition-colors hover:bg-muted md:flex lg:w-72"
      >
        <Search className="h-3.5 w-3.5" />
        <span className="flex-1 text-left">Search courses, tasks…</span>
        <kbd className="rounded border border-border bg-card px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">⌘K</kbd>
      </button>
      <button
        onClick={() => setOpen(true)}
        className="flex h-9 w-9 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted md:hidden"
        aria-label="Search"
      >
        <Search className="h-[18px] w-[18px]" />
      </button>

      <CommandDialog open={open} onOpenChange={setOpen}>
        <CommandInput placeholder="Search pages and courses…" />
        <CommandList className="scroll-slim">
          <CommandEmpty>No results found.</CommandEmpty>
          {nav.length > 0 && (
            <CommandGroup heading="Modules">
              {nav.map((item) => (
                <CommandItem key={item.href} value={item.label} onSelect={() => run(item.href)}>
                  <NavIcon name={item.icon} className="h-4 w-4 text-brand" />
                  {item.label}
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          {can("courses.access") && courses.length > 0 && (
            <CommandGroup heading="Courses">
              {courses.slice(0, 6).map((c) => (
                <CommandItem key={c.id} value={`${c.code} ${c.name}`} onSelect={() => run(`/courses/${c.id}`)}>
                  <BookOpen className="h-4 w-4" style={{ color: c.color }} />
                  <span className="font-medium">{c.code}</span>
                  <span className="text-muted-foreground">— {c.name}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
          <CommandGroup heading="Assignments">
            {assignments.slice(0, 6).map((a) => (
              <CommandItem key={a.id} value={a.title} onSelect={() => run(`/assignments/${a.id}`)}>
                <ClipboardList className="h-4 w-4 text-muted-foreground" />
                {a.title}
              </CommandItem>
            ))}
          </CommandGroup>
          {process.env.NEXT_PUBLIC_FULL_LMS === "true" && <CommandGroup heading="Quick actions">
            <CommandItem onSelect={() => run("/planner?tab=planner")}>
              <Sparkles className="h-4 w-4 text-purple" /> Generate AI study plan
            </CommandItem>
          </CommandGroup>}
        </CommandList>
      </CommandDialog>
    </>
  );
}
