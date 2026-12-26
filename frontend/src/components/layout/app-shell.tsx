"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { usePathname } from "next/navigation";
import { Loader2 } from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";
import { checkAccess } from "@/lib/access";
import { StatusPage } from "@/components/common/status-page";
import { useSemester } from "@/hooks/use-semester";
import { TopNav } from "./top-nav";
import { Sidebar } from "./sidebar";
import { Breadcrumbs } from "./breadcrumbs";
import { PageTransition } from "./page-transition";
import { FloatingModelChat } from "@/components/features/ml/model-chat";

// ============================================================
// Application shell: top nav + contextual sidebar + content
// Includes the access guard (src/lib/access.ts): signed-out visitors
// get a 401 page, signed-in users on a page their role can't use get
// a 403 page inside the normal layout.
// ============================================================

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, permissions } = useAuth();
  const pathname = usePathname();
  const { semester } = useSemester();
  const access = checkAccess(pathname, user, permissions);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="flex flex-col items-center gap-3">
          <Loader2 className="h-6 w-6 animate-spin text-brand" />
          <p className="text-xs text-muted-foreground">Loading WorkloadHub…</p>
        </div>
      </div>
    );
  }

  if (!user) return <StatusPage code={401} path={pathname} fullScreen />;

  const def = roleDefinition(user.role);

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-lg focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:shadow-lg">
        Skip to content
      </a>
      <TopNav />
      <div className="mx-auto flex w-full max-w-[1600px] flex-1">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex items-center justify-between gap-3 px-4 pb-1 pt-4 lg:px-6">
            <Breadcrumbs />
            <p className="hidden text-[11px] font-medium text-muted-foreground sm:block">
              {def.label} workspace{semester ? <> · <span className="text-brand">{semester.current}</span></> : null}
            </p>
          </div>
          <main id="main-content" className="min-w-0 flex-1 px-4 pb-24 pt-2 lg:px-6">
            {access.status === 403 ? (
              <StatusPage code={403} reason={access.reason} path={pathname} homeHref={def.homeRoute} />
            ) : (
              <PageTransition>{children}</PageTransition>
            )}
          </main>
          <footer className="mt-auto border-t border-border/60 bg-card/50">
            <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-2 px-4 py-3 text-[11px] text-muted-foreground lg:px-6">
              <p>© 2026 WorkloadHub · Academic Workload & Deadline Planner</p>
              <p className="flex items-center gap-3">
                {semester && semester.weeksTotal > 0 && <span>{semester.current} · Week {semester.weeksElapsed} of {semester.weeksTotal}</span>}
              </p>
            </div>
          </footer>
        </div>
      </div>
      <FloatingModelChat key={user.id} role={user.role} />
    </div>
  );
}
