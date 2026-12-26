"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  CalendarRange, ChevronDown, GraduationCap, KeyRound, LifeBuoy, LogOut, Moon, Settings, Sun, UserRound, UserCog,
} from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ROLES, roleDefinition } from "@/lib/constants";
import { useQuery } from "@tanstack/react-query";
import { authApi } from "@/lib/api";
import { useSemester } from "@/hooks/use-semester";
import { useNavItems } from "@/hooks/use-nav-items";
import { useAuth } from "@/contexts/auth-context";
import { useIsMobile } from "@/hooks/use-mobile";
import { cn } from "@/lib/utils";
import { applyTheme, currentTheme } from "@/lib/theme";
import type { NavItem } from "@/lib/constants";
import { NavIcon } from "./nav-icon";
import { GlobalSearch } from "./global-search";
import { NotificationBell, useNotifications } from "./notification-center";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Menu } from "lucide-react";
import { Badge } from "@/components/ui/badge";

// ============================================================
// Top navigation — rounded floating pill bar (Reference 1)
// ============================================================

function Logo() {
  // Logo goes to the signed-in user's home screen (the public landing page lives at "/").
  const { user } = useAuth();
  const home = user ? roleDefinition(user.role).homeRoute : "/";
  return (
    <Link href={home} className="flex items-center gap-2.5" aria-label="WorkloadHub home">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-foreground text-background shadow-sm">
        <GraduationCap className="h-4.5 w-4.5" size={18} />
      </span>
      <span className="flex flex-col leading-none">
        <span className="text-[15px] font-bold tracking-tight text-foreground">WorkloadHub</span>
        <span className="text-[10px] font-medium text-muted-foreground">LMS Planner</span>
      </span>
    </Link>
  );
}

function TermChip() {
  const { semester } = useSemester();
  if (!semester) return null;
  return (
    <div className="ml-1 hidden items-center gap-1.5 rounded-full border border-border/70 bg-card px-3 py-1.5 md:flex">
      <CalendarRange className="h-3.5 w-3.5 text-brand" />
      <span className="whitespace-nowrap text-[12px] font-semibold text-foreground">{semester.current}</span>
      <span className="whitespace-nowrap text-[10px] text-muted-foreground">· {semester.academicYear}</span>
    </div>
  );
}

function MobileNav({ items }: { items: NavItem[] }) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="h-9 w-9 text-foreground/70 lg:hidden">
          <Menu className="h-5 w-5" />
        </Button>
      </SheetTrigger>
      <SheetContent side="left" className="w-72 p-0">
        <SheetTitle className="sr-only">Navigation</SheetTitle>
        <div className="flex h-full flex-col">
          <div className="border-b border-border p-4"><Logo /></div>
          <nav className="flex-1 space-y-1 overflow-y-auto p-3 scroll-slim">
            {items.map((item) => {
              const active = pathname === item.href || pathname.startsWith(item.href + "/");
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setOpen(false)}
                  className={cn(
                    "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
                    active ? "bg-brand-soft text-brand" : "text-foreground/70 hover:bg-muted",
                  )}
                >
                  <NavIcon name={item.icon} className="h-4 w-4" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>
      </SheetContent>
    </Sheet>
  );
}

function ProfileMenu() {
  const { user, logout, loginAsRole } = useAuth();
  const demo = useQuery({ queryKey: ["demo-mode"], queryFn: authApi.demoMode, enabled: process.env.NEXT_PUBLIC_FULL_LMS === "true", staleTime: Infinity });
  const router = useRouter();
  const pathname = usePathname();
  const isMobile = useIsMobile();
  const [dark, setDark] = useState(false);
  if (!user) return null;
  const def = roleDefinition(user.role);

  const toggleTheme = () => {
    const next = currentTheme() === "dark" ? "light" : "dark";
    applyTheme(next);
    setDark(next === "dark");
  };

  return (
    <DropdownMenu onOpenChange={(open) => { if (open) setDark(currentTheme() === "dark"); }}>
      <DropdownMenuTrigger className="flex items-center gap-2 rounded-full py-1 pl-1 pr-2 transition-colors hover:bg-muted outline-none">
        <Avatar className="h-8 w-8 border border-border/60">
          <AvatarFallback className="bg-navy text-[11px] font-semibold text-white">{user.avatarInitials}</AvatarFallback>
        </Avatar>
        <div className={cn("hidden text-left leading-tight sm:block", isMobile && "hidden")}>
          <p className="text-xs font-semibold text-foreground">{user.name}</p>
          <p className="text-[10px] text-muted-foreground">{def.shortLabel}</p>
        </div>
        <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel>
          <div className="flex items-center gap-2.5">
            <Avatar className="h-9 w-9">
              <AvatarFallback className="bg-navy text-xs font-semibold text-white">{user.avatarInitials}</AvatarFallback>
            </Avatar>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">{user.name}</p>
              <p className="truncate text-[11px] font-normal text-muted-foreground">{user.email}</p>
              <p className="mt-0.5 text-[11px] font-normal text-brand">{def.label}{user.department ? ` · ${user.department}` : ""}</p>
            </div>
          </div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => router.push("/settings")}>
          <UserRound className="h-4 w-4" /> Profile & preferences
        </DropdownMenuItem>
        <DropdownMenuItem onClick={() => router.push("/settings?tab=notifications")}>
          <Settings className="h-4 w-4" /> Notification settings
        </DropdownMenuItem>
        <DropdownMenuItem onClick={() => router.push("/settings?tab=integrations")}>
          <KeyRound className="h-4 w-4" /> Calendar integrations
        </DropdownMenuItem>
        <DropdownMenuItem onClick={toggleTheme}>
          {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />} {dark ? "Light" : "Dark"} appearance
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        {demo.data?.enabled && (
          <>
        <DropdownMenuLabel className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
          Switch demo role
        </DropdownMenuLabel>
        <div className="max-h-48 overflow-y-auto scroll-slim">
          {ROLES.filter((r) => demo.data?.roles.includes(r.role)).map((r) => (
            <DropdownMenuItem
              key={r.role}
              onClick={() => void loginAsRole(r.role)}
              className={cn("gap-2", r.role === user.role && "bg-brand-soft/60")}
            >
              <UserCog className="h-3.5 w-3.5 text-muted-foreground" />
              <span className="flex-1 text-xs">{r.label}</span>
              {r.role === user.role && <Badge variant="secondary" className="h-4 px-1 text-[9px]">current</Badge>}
            </DropdownMenuItem>
          ))}
        </div>
        <DropdownMenuSeparator />
          </>
        )}
        <DropdownMenuItem onClick={() => void logout()} className="text-danger focus:text-danger">
          <LogOut className="h-4 w-4" /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function TopNav() {
  const { user, permissions } = useAuth();
  // Staff with helpdesk access go to the helpdesk; everyone else to the help/FAQ section.
  const helpHref = permissions["support.access"] ? "/support" : "/#faq";
  const { unread } = useNotifications();
  const items = useNavItems();

  // Header is identical for every role: search · current term · bell · help · profile.
  // Navigation lives in the permission-driven sidebar (desktop) / sheet (mobile).
  return (
    <header className="sticky top-0 z-40 border-b border-border/60 bg-background/85 backdrop-blur-md">
      <div className="mx-auto flex h-14 max-w-[1600px] items-center gap-3 px-4 lg:px-6">
        <MobileNav items={items} />
        <Logo />
        <TermChip />
        <div className="ml-auto flex items-center gap-1.5">
          <GlobalSearch />
          {/* Help — same for every role (header, not sidebar) */}
          <a
            href={helpHref}
            aria-label="Help and support"
            title="Help and support"
            className="hidden h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground sm:flex"
          >
            <LifeBuoy className="h-4 w-4" />
          </a>
          {process.env.NEXT_PUBLIC_FULL_LMS === "true" && <NotificationBell unreadCount={unread} />}
          <ProfileMenu />
        </div>
      </div>
    </header>
  );
}
