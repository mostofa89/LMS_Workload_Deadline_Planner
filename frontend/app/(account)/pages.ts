import type { Profile } from "./account";

const STAFF = [
  "advisor",
  "instructor",
  "teaching_assistant",
  "coordinator",
  "department_head",
  "exam_controller",
  "registrar",
  "support",
  "admin",
  "superadmin",
];

// Path, label, required capability, and the roles it is for (everyone if left out).
export const pages: [string, string, string, string[]?][] = [
  ["/dashboard", "Dashboard", ""],

  ["/workload", "Workload", "courses.read"],

  ["/alerts", "Alerts", "courses.read"],

  [
    "/projects",
    "Projects",
    "",
    ["student", "instructor", "teaching_assistant"],
  ],

  ["/early-warning", "Early warning", "", STAFF],

  ["/settings", "Account security", ""],

  ["/users", "Users", "users.write"],

  [
    "/registration-keys",
    "Registration keys",
    "regkeys.manage",
  ],

  [
    "/roles-permissions",
    "Roles & permissions",
    "roles.read",
  ],
];

/** The pages this account may open. */
export function pagesFor(me: Profile | null) {
  return pages.filter(
    ([, , capability, roles]) =>
      (!capability ||
        me?.capabilities.includes(capability)) &&
      (!roles ||
        me?.roles.some((role) => roles.includes(role)))
  );
}
