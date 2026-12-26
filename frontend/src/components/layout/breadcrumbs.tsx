"use client";

// Shared — used by several features (not tied to one of F1–F25)

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Fragment, useMemo } from "react";
import { ChevronRight, Home } from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";

// Human-friendly labels for known route segments
const LABELS: Record<string, string> = {
  dashboard: "Dashboard", courses: "Courses", assignments: "Assignments", calendar: "Calendar",
  planner: "Workload Planner", projects: "Group Projects", discussions: "Discussions",
  announcements: "Announcements", extensions: "Extensions", notifications: "Notifications",
  analytics: "Analytics", reports: "Reports", settings: "Settings", messages: "Messages",
  instructor: "Instructor", grading: "Gradebook", "teaching-assistant": "Teaching Assistant",
  coordinator: "Course Coordinator", "department-head": "Department Head", advisor: "Academic Advisor",
  parent: "Parent Portal", registrar: "Registrar", admin: "Administration", support: "Helpdesk",
  submit: "Submit", students: "Students", workload: "Workload", alerts: "Alerts", "early-warning": "Early Warning",
  users: "Users", terms: "Terms", assessments: "Assessments", advisees: "Advisees", examinations: "Examinations",
  "course-management": "Course Management", "registration-keys": "Registration Keys",
  "roles-permissions": "Roles & Permissions", "ml-models": "ML Models", "audit-log": "Audit Log",
  "super-admin": "Super Administration",
};

export function Breadcrumbs() {
  const pathname = usePathname();
  const { user } = useAuth();
  const home = user ? roleDefinition(user.role).homeRoute : "/";

  const crumbs = useMemo(() => {
    const parts = pathname.split("/").filter(Boolean);
    return parts.map((p, i) => ({
      label: LABELS[p] ?? (p.length < 8 ? p.toUpperCase() : p),
      href: "/" + parts.slice(0, i + 1).join("/"),
      isLast: i === parts.length - 1,
      isId: /^[acmekl]-|^\d|^s\d/.test(p), // course/assignment ids look technical
    }));
  }, [pathname]);

  if (crumbs.length === 0) return null;

  return (
    <Breadcrumb>
      <BreadcrumbList className="text-xs">
        <BreadcrumbItem>
          <BreadcrumbLink asChild>
            <Link href={home} aria-label="Home" className="flex items-center gap-1 text-muted-foreground hover:text-foreground">
              <Home className="h-3 w-3" />
            </Link>
          </BreadcrumbLink>
        </BreadcrumbItem>
        {crumbs.map((c) => (
          <Fragment key={c.href}>
            <BreadcrumbSeparator><ChevronRight className="h-3 w-3" /></BreadcrumbSeparator>
            <BreadcrumbItem>
              {c.isLast ? (
                <BreadcrumbPage className="font-medium text-foreground">{c.label}</BreadcrumbPage>
              ) : (
                <BreadcrumbLink asChild>
                  <Link href={c.href} className="text-muted-foreground hover:text-foreground">{c.label}</Link>
                </BreadcrumbLink>
              )}
            </BreadcrumbItem>
          </Fragment>
        ))}
      </BreadcrumbList>
    </Breadcrumb>
  );
}
