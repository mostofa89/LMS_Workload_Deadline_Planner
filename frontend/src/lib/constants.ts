// Shared — used by several features (not tied to one of F1–F25)

import type { Role, PermissionKey } from "@/types";

// ============================================================
// WorkloadHub — shared constants: palette, roles, navigation
// ============================================================

export const BRAND = {
  primary: "#1A56DB",
  secondary: "#2563EB",
  navy: "#0C2B64",
  background: "#F5F7FB",
  surface: "#FFFFFF",
  success: "#10B981",
  warning: "#F59E0B",
  danger: "#EF4444",
  purple: "#8B5CF6",
  muted: "#64748B",
} as const;

/** Course accent palette used consistently in charts, calendar & heatmaps */
export const COURSE_COLORS = [
  "#1A56DB", // teal
  "#2563EB", // blue
  "#8B5CF6", // purple
  "#F59E0B", // amber
  "#10B981", // emerald
  "#EF4444", // red
  "#0EA5E9", // sky
  "#D946EF", // fuchsia
] as const;

export interface RoleDefinition {
  role: Role;
  label: string;
  shortLabel: string;
  description: string;
  homeRoute: string;
  demoName: string;
  demoEmail: string;
}

export const ROLES: RoleDefinition[] = [
  {
    role: "student",
    label: "Student",
    shortLabel: "Student",
    description: "Manage coursework, deadlines and study workload",
    homeRoute: "/dashboard",
    demoName: "Amara Chen",
    demoEmail: "amara.chen@demo.example.edu",
  },
  {
    role: "instructor",
    label: "Instructor",
    shortLabel: "Faculty",
    description: "Coordinate assessments, grading and course delivery",
    homeRoute: "/instructor",
    demoName: "Dr. Elias Whitfield",
    demoEmail: "e.whitfield@demo.example.edu",
  },
  {
    role: "teaching_assistant",
    label: "Teaching Assistant",
    shortLabel: "TA",
    description: "Support grading, feedback and discussion moderation",
    homeRoute: "/teaching-assistant",
    demoName: "Priya Nair",
    demoEmail: "priya.nair@demo.example.edu",
  },
  {
    role: "coordinator",
    label: "Course Coordinator",
    shortLabel: "Coordinator",
    description: "Cross-course scheduling and deadline coordination",
    homeRoute: "/coordinator",
    demoName: "Marcus Oyelaran",
    demoEmail: "m.oyelaran@demo.example.edu",
  },
  {
    role: "department_head",
    label: "Department Head",
    shortLabel: "Dept Head",
    description: "Institutional workload and performance analytics",
    homeRoute: "/department-head",
    demoName: "Prof. Ingrid Halvorsen",
    demoEmail: "i.halvorsen@demo.example.edu",
  },
  {
    role: "advisor",
    label: "Academic Advisor",
    shortLabel: "Advisor",
    description: "Monitor student progress and intervene early",
    homeRoute: "/advisor",
    demoName: "Sofia Delgado",
    demoEmail: "s.delgado@demo.example.edu",
  },
  {
    role: "parent",
    label: "Parent / Guardian",
    shortLabel: "Guardian",
    description: "Read-only view of a linked student's progress",
    homeRoute: "/parent",
    demoName: "Wei Chen",
    demoEmail: "wei.chen@demo.example.edu",
  },
  {
    role: "exam_controller",
    label: "Exam Controller",
    shortLabel: "Exam Controller",
    description: "Read-only examination timetable",
    homeRoute: "/examinations",
    demoName: "Exam Controller",
    demoEmail: "exam_controller1@example.com",
  },
  {
    role: "registrar",
    label: "Registrar",
    shortLabel: "Registrar",
    description: "Examination scheduling, clashes and publication",
    homeRoute: "/registrar",
    demoName: "Harold Kimani",
    demoEmail: "h.kimani@demo.example.edu",
  },
  {
    role: "admin",
    label: "System Administrator",
    shortLabel: "Admin",
    description: "Users, roles, permissions and system configuration",
    homeRoute: "/admin",
    demoName: "Nadia Rahman",
    demoEmail: "n.rahman@demo.example.edu",
  },
  {
    role: "superadmin",
    label: "Super Administrator",
    shortLabel: "Super admin",
    description: "Everything an administrator can do, plus granting administrator access",
    homeRoute: "/super-admin",
    demoName: "Samira Haque",
    demoEmail: "super@demo.example.edu",
  },
  {
    role: "support",
    label: "Support / Helpdesk",
    shortLabel: "Support",
    description: "Tickets, disputes and read-only audit access",
    homeRoute: "/support",
    demoName: "Tomas Lindqvist",
    demoEmail: "t.lindqvist@demo.example.edu",
  },
];

export const roleDefinition = (role: Role): RoleDefinition =>
  ROLES.find((r) => r.role === role) ?? ROLES[0];

/** The role's display name, or the raw key if it isn't a known role. */
export const roleLabel = (role: string): string => ROLES.find((r) => r.role === role)?.label ?? role;

// ---------------- Navigation ----------------

export interface NavItem {
  label: string;
  href: string;
  icon: string;
  badge?: "notifications" | "assignments" | "grading" | "tickets";
  roles: Role[];
}

/**
 * Primary top navigation, filtered by the authenticated user's role.
 * `icon` is a Lucide icon name — see components/layout/nav-icon.tsx.
 */
export const NAV_ITEMS: NavItem[] = [
  { label: "Dashboard", href: "/dashboard", icon: "LayoutDashboard", roles: ["student"] },
  { label: "Courses", href: "/courses", icon: "BookOpen", roles: ["student", "instructor", "teaching_assistant", "coordinator", "department_head", "parent"] },
  { label: "Assignments", href: "/assignments", icon: "ClipboardList", roles: ["student", "parent"], badge: "assignments" },
  { label: "Calendar", href: "/calendar", icon: "CalendarDays", roles: ["student", "instructor", "teaching_assistant", "coordinator", "parent", "registrar"] },
  { label: "Workload Planner", href: "/planner", icon: "GanttChartSquare", roles: ["student"] },
  { label: "Projects", href: "/projects", icon: "KanbanSquare", roles: ["student"] },
  { label: "Discussions", href: "/discussions", icon: "MessagesSquare", roles: ["student", "instructor", "teaching_assistant"] },
  { label: "Announcements", href: "/announcements", icon: "Megaphone", roles: ["student", "instructor", "teaching_assistant", "coordinator", "department_head", "parent"] },
  { label: "Gradebook", href: "/instructor/grading", icon: "GraduationCap", roles: ["instructor", "teaching_assistant"], badge: "grading" },
  { label: "Extensions", href: "/extensions", icon: "FileClock", roles: ["student", "instructor", "teaching_assistant", "coordinator"] },
  { label: "Analytics", href: "/analytics", icon: "ChartColumnBig", roles: ["student", "instructor", "coordinator", "department_head", "advisor"] },
  { label: "Reports", href: "/reports", icon: "FileBarChart", roles: ["instructor", "coordinator", "department_head", "advisor", "registrar", "admin"] },
  { label: "Students", href: "/advisor", icon: "Users", roles: ["advisor"] },
  { label: "Examinations", href: "/registrar", icon: "FileSpreadsheet", roles: ["registrar"] },
  { label: "Administration", href: "/admin", icon: "ShieldCheck", roles: ["admin"] },
  { label: "Helpdesk", href: "/support", icon: "LifeBuoy", roles: ["support"], badge: "tickets" },
  { label: "Messages", href: "/messages", icon: "Mail", roles: ["student", "instructor", "teaching_assistant", "coordinator", "advisor", "department_head"] },
  { label: "Settings", href: "/settings", icon: "Settings", roles: ["student", "instructor", "teaching_assistant", "coordinator", "department_head", "advisor", "parent", "registrar", "admin", "support"] },
];

export const navForRole = (role: Role): NavItem[] => NAV_ITEMS.filter((n) => n.roles.includes(role));

/**
 * Permission-driven sidebar. The tree is the SAME for every role —
 * an item appears only when the signed-in user holds the capability
 * behind it (server-enforced; the backend refuses unauthorized API
 * calls and pages regardless of what the UI renders).
 */
export interface SidebarItem {
  label: string;
  href: string;
  icon: string;
  permission: PermissionKey;
  badge?: "notifications" | "assignments" | "grading" | "tickets";
  /** "Dashboard" resolves to the signed-in role's home route. */
  roleHome?: boolean;
}

export interface SidebarGroup {
  title: string;
  items: SidebarItem[];
}

export const SIDEBAR_TREE: SidebarGroup[] = [
  {
    title: "Overview",
    items: [
      { label: "Dashboard", href: "/dashboard", icon: "LayoutDashboard", permission: "dashboard.access", roleHome: true },
      { label: "Courses", href: "/courses", icon: "BookOpen", permission: "courses.access" },
      { label: "Calendar", href: "/calendar", icon: "CalendarDays", permission: "calendar.access" },
      { label: "Workload", href: "/workload", icon: "Gauge", permission: "workload.access" },
      { label: "Planner", href: "/planner", icon: "GanttChartSquare", permission: "planner.access" },
      { label: "Analytics", href: "/analytics", icon: "ChartColumnBig", permission: "analytics.access" },
      { label: "Notifications", href: "/notifications", icon: "Bell", permission: "notifications.access", badge: "notifications" },
    ],
  },
  {
    title: "Teaching & learning",
    items: [
      { label: "Assessments", href: "/assessments", icon: "ClipboardList", permission: "assessments.access", badge: "grading" },
      { label: "Extensions", href: "/extensions", icon: "FileClock", permission: "extensions.access" },
      { label: "Project boards", href: "/projects", icon: "KanbanSquare", permission: "projects.access" },
      { label: "Groups", href: "/projects", icon: "Users", permission: "projects.access" },
      { label: "Messages", href: "/messages", icon: "Mail", permission: "messages.access" },
      { label: "Advisees", href: "/advisees", icon: "Users", permission: "advisees.access" },
      { label: "Announcements", href: "/announcements", icon: "Megaphone", permission: "announcements.access" },
    ],
  },
  {
    title: "Administration",
    items: [
      { label: "Examinations", href: "/examinations", icon: "FileSpreadsheet", permission: "exams.access" },
      { label: "Super admin", href: "/super-admin", icon: "Crown", permission: "admins.manage" },
      { label: "Course management", href: "/course-management", icon: "LibraryBig", permission: "courses.manage" },
      { label: "Terms & holidays", href: "/terms", icon: "CalendarRange", permission: "terms.access" },
      { label: "Users", href: "/users", icon: "Users", permission: "users.access" },
      { label: "Registration keys", href: "/registration-keys", icon: "KeyRound", permission: "regkeys.access" },
      { label: "Roles & permissions", href: "/roles-permissions", icon: "ShieldCheck", permission: "roles.access" },
      { label: "System settings", href: "/settings", icon: "Settings", permission: "settings.manage" },
      { label: "ML models", href: "/ml-models", icon: "BrainCircuit", permission: "ml.access" },
      { label: "Audit log", href: "/audit-log", icon: "ScrollText", permission: "audit.access" },
      { label: "Support", href: "/support", icon: "LifeBuoy", permission: "support.access", badge: "tickets" },
    ],
  },
];

// ---------------- Permissions matrix (mirrors FastAPI RBAC) ----------------
// The backend is the source of truth; these constants are the offline
// fallback so the UI still renders when the API is unreachable.

export const PERMISSION_KEYS: { key: PermissionKey; label: string }[] = [
  { key: "dashboard.access", label: "Dashboard" },
  { key: "courses.access", label: "Courses" },
  { key: "calendar.access", label: "Calendar" },
  { key: "workload.access", label: "Workload" },
  { key: "planner.access", label: "Workload Planner" },
  { key: "analytics.access", label: "Analytics" },
  { key: "notifications.access", label: "Notifications" },
  { key: "assessments.access", label: "Assessments" },
  { key: "extensions.access", label: "Extensions" },
  { key: "projects.access", label: "Project boards" },
  { key: "messages.access", label: "Messages" },
  { key: "announcements.access", label: "Announcements" },
  { key: "advisees.access", label: "Advisees" },
  { key: "exams.access", label: "Examinations" },
  { key: "terms.access", label: "Terms & holidays" },
  { key: "courses.manage", label: "Course management" },
  { key: "admins.manage", label: "Manage administrators" },
  { key: "users.access", label: "Users" },
  { key: "regkeys.access", label: "Registration keys" },
  { key: "roles.access", label: "Roles & permissions" },
  { key: "settings.access", label: "Personal settings" },
  { key: "settings.manage", label: "System settings" },
  { key: "ml.access", label: "ML models" },
  { key: "audit.access", label: "Audit log" },
  { key: "support.access", label: "Support" },
  { key: "grading.grade", label: "Grade submissions" },
  { key: "extensions.review", label: "Review extensions" },
  { key: "exams.publish", label: "Publish exam schedule" },
  { key: "report_export", label: "Export reports" },
  { key: "extensions.advise", label: "Review extensions (advisory)" },
  { key: "latepolicy.manage", label: "Configure late policies" },
  { key: "timelogs.advisee", label: "Advisee time logs" },
];

// The permission matrix lives on the server only (GET /api/v1/app/me returns the signed-in user's
// effective permissions; administrators edit them on the Roles & permissions page).

// Page → permission needed to open it. Used for a friendly redirect only; the API is the boundary.
export const PAGE_PERMISSIONS: [string, PermissionKey][] = [
  ["/workload", "workload.access"],
  ["/planner", "planner.access"],
  ["/assessments", "assessments.access"],
  ["/extensions", "extensions.access"],
  ["/projects", "projects.access"],
  ["/advisees", "advisees.access"],
  ["/examinations", "exams.access"],
  ["/terms", "terms.access"],
  ["/course-management", "courses.manage"],
  ["/super-admin", "admins.manage"],
  ["/users", "users.access"],
  ["/registration-keys", "regkeys.access"],
  ["/roles-permissions", "roles.access"],
  ["/ml-models", "ml.access"],
  ["/audit-log", "audit.access"],
  ["/analytics", "analytics.access"],
  ["/courses", "courses.access"],
  ["/calendar", "calendar.access"],
  ["/reports", "report_export"],
  ["/notifications", "notifications.access"],
];

// ---------------- Misc -------------------

export const SEMESTER: {
  current: string;
  academicYear: string;
  weeksElapsed: number;
  weeksTotal: number;
  options: string[];
} = {
  current: "Fall 2026",
  academicYear: "2026 / 2027",
  weeksElapsed: 8,
  weeksTotal: 15,
  options: ["Fall 2026", "Spring 2027", "Summer 2027"],
};
