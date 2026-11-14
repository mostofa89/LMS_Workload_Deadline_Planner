"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronLeft, PanelLeftOpen } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAuth } from "@/contexts/auth-context";
import { cn } from "@/lib/utils";
import { NavIcon } from "./nav-icon";
import { AnimatePresence, motion } from "framer-motion";

// ============================================================
// Permission-driven sidebar (desktop). The groups come from the server (GET /app/me → nav),
// derived from the signed-in user's effective capabilities, including administrator overrides.
// Hiding a link is not the security boundary: the API refuses anything not allowed.
// ============================================================

export function Sidebar() {
  const { user, nav } = useAuth();
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(true);

  if (!user) return null;
  const groups = nav;

  return (
    <aside
      className={cn(
        "sticky top-14 hidden h-[calc(100vh-3.5rem)] shrink-0 flex-col border-r border-border/60 bg-card/70 backdrop-blur-md transition-[width] duration-200 lg:flex",
        expanded ? "w-60" : "w-14",
      )}
    >
      <button
        onClick={() => setExpanded((e) => !e)}
        className="flex items-center gap-2 border-b border-border/60 px-3.5 py-2.5 text-[11px] font-medium text-muted-foreground transition-colors hover:text-foreground"
      >
        {expanded ? (
          <>
            <ChevronLeft className="h-3.5 w-3.5" /> Collapse
          </>
        ) : (
          <>
            <PanelLeftOpen className="h-4 w-4" />
          </>
        )}
      </button>
      <nav className="flex-1 space-y-4 overflow-y-auto p-2 scroll-slim">
        {groups.map((group) => (
          <div key={group.title}>
            <p className={cn("px-2.5 pb-1.5 pt-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground/80", !expanded && "text-center")}>
              {expanded ? group.title : "•"}
            </p>
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const active = pathname === item.href.split("?")[0];
                const link = (
                  <Link
                    key={item.label}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "group/nav relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-all duration-150",
                      active
                        ? "bg-brand-soft font-semibold text-brand shadow-[inset_0_0_0_1px_color-mix(in_oklab,var(--brand)_18%,transparent)]"
                        : "text-foreground/70 hover:bg-muted hover:text-foreground",
                      !expanded && "justify-center px-0",
                    )}
                  >
                    {active && <span className="absolute inset-y-1.5 left-0 w-[3px] rounded-full bg-brand" aria-hidden="true" />}
                    <NavIcon name={item.icon} className={cn("h-4 w-4 shrink-0 transition-transform duration-150", !active && "group-hover/nav:scale-110")} />
                    {expanded && <span className="truncate">{item.label}</span>}
                  </Link>
                );
                return expanded ? (
                  link
                ) : (
                  <Tooltip key={item.label}>
                    <TooltipTrigger asChild>{link}</TooltipTrigger>
                    <TooltipContent side="right" className="text-xs">{item.label}</TooltipContent>
                  </Tooltip>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <AnimatePresence>
        {expanded && (
          <motion.div
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="border-t border-border/60 p-3"
          >
            <div className="flex items-center gap-2.5 rounded-xl border border-border/70 bg-muted/40 p-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#1a56db] to-[#0c2b64] text-[11px] font-bold text-white">
                {user.avatarInitials}
              </span>
              <div className="min-w-0">
                <p className="truncate text-xs font-semibold text-foreground">{user.name}</p>
                <p className="truncate text-[10px] text-muted-foreground">{user.roleName} · menu follows your permissions</p>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </aside>
  );
}
