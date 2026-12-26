// Every role opens each page in its menu, and is kept out of the pages it doesn't have.
import { expect, test } from "@playwright/test";
import { menuLink, signIn } from "./person";

const PAGES: Record<string, string> = {
  Workload: "/workload",
  Alerts: "/alerts",
  Projects: "/projects",
  "Early warning": "/early-warning",
  "Account security": "/settings",
  Users: "/users",
  "Registration keys": "/registration-keys",
  "Roles & permissions": "/roles-permissions",
};
const ALL = Object.keys(PAGES);

const MENU: Record<string, string[]> = {
  student: ["Workload", "Alerts", "Projects", "Account security"],
  parent: ["Account security"],
  instructor: ["Workload", "Alerts", "Projects", "Early warning", "Account security"],
  teaching_assistant: ["Workload", "Alerts", "Projects", "Early warning", "Account security"],
  coordinator: ["Workload", "Alerts", "Early warning", "Account security"],
  department_head: ["Workload", "Alerts", "Early warning", "Account security", "Roles & permissions"],
  advisor: ["Workload", "Alerts", "Early warning", "Account security"],
  exam_controller: ["Workload", "Alerts", "Early warning", "Account security"],
  registrar: ["Workload", "Alerts", "Early warning", "Account security", "Users", "Registration keys"],
  support: ["Early warning", "Account security"],
  admin: ALL.filter((name) => name !== "Projects"),
  superadmin: ALL.filter((name) => name !== "Projects"),
};

for (const [role, names] of Object.entries(MENU)) {
  test(`${role} opens every menu page and is kept out of the others`, async ({ page }) => {
    const problems: string[] = [];
    page.on("pageerror", (error) => problems.push(error.message));
    await signIn(page, `${role}1`);
    page.on("response", (response) => {
      const path = new URL(response.url()).pathname;
      if (path.startsWith("/api/") && response.status() >= 400) problems.push(`${response.status()} ${path}`);
    });

    for (const name of names) {
      await menuLink(page, name).click();
      await page.waitForURL(`**${PAGES[name]}`);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page.getByText(/^Loading/)).toHaveCount(0);
    }
    expect(problems).toEqual([]);

    const others = ALL.filter((name) => !names.includes(name));
    for (const name of others) await expect(menuLink(page, name)).toHaveCount(0);
    await page.goto(PAGES[others[0]]);
    await expect(page.getByRole("heading", { name: "Access denied" })).toBeVisible();
  });
}
