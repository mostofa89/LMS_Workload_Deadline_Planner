// Every role opens each page in its menu, and is kept out of the pages it doesn't have.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { signIn, unique } from "./person";

const COMMON = ["/notifications", "/projects", "/messages", "/announcements", "/support", "/early-warning"];
const TEACHING = ["/courses", "/calendar", "/workload", "/analytics", "/assessments", "/extensions", "/alerts"];
const ADMIN = ["/courses", "/analytics", "/reports", "/extensions", "/course-management", "/terms", "/users",
  "/registration-keys", "/roles-permissions", "/settings?tab=system", "/ml-models", "/audit-log", "/alerts"];

// The button on the sign-in page of a demo, the home page, what it greets with, and the rest of the menu.
const ROLES: Record<string, { button: string; home: string; shows: RegExp; menu: string[] }> = {
  student: { button: "Student", home: "/dashboard", shows: /Amina/,
    menu: [...COMMON, "/courses", "/calendar", "/workload", "/planner", "/assessments", "/extensions", "/alerts"] },
  instructor: { button: "Instructor", home: "/instructor", shows: /Amina|Instructor/,
    menu: [...COMMON, ...TEACHING, "/reports", "/course-management"] },
  teaching_assistant: { button: "Teaching Assistant", home: "/teaching-assistant", shows: /Teaching/,
    menu: [...COMMON, ...TEACHING] },
  coordinator: { button: "Course Coordinator", home: "/coordinator", shows: /Coordinator/i,
    menu: [...COMMON, ...TEACHING, "/reports"] },
  department_head: { button: "Department Head", home: "/department-head", shows: /Department/,
    menu: [...COMMON, ...TEACHING.filter((path) => path !== "/extensions"), "/reports"] },
  advisor: { button: "Academic Advisor", home: "/advisor", shows: /Advis/,
    menu: [...COMMON.filter((path) => path !== "/announcements"), "/analytics", "/reports", "/advisees"] },
  parent: { button: "Parent / Guardian", home: "/parent", shows: /Family|child|Parent/i,
    menu: ["/reports", "/notifications", "/support", "/early-warning"] },
  exam_controller: { button: "Exam Controller", home: "/examinations", shows: /Examination/,
    menu: [...COMMON, "/courses", "/calendar", "/alerts"] },
  registrar: { button: "Registrar", home: "/registrar", shows: /Examination|Registrar/,
    menu: [...COMMON, "/courses", "/calendar", "/examinations", "/terms", "/users", "/registration-keys", "/alerts"] },
  support: { button: "Support / Helpdesk", home: "/support", shows: /Support|Helpdesk/,
    menu: ["/notifications", "/audit-log", "/early-warning"] },
  admin: { button: "System Administrator", home: "/admin", shows: /Admin/, menu: [...COMMON, ...ADMIN] },
  superadmin: { button: "Super Administrator", home: "/super-admin", shows: /Admin/, menu: [...COMMON, ...ADMIN] },
};
// Pages that some roles have and others don't.
const LIMITED = ["/planner", "/users", "/roles-permissions", "/audit-log", "/advisees", "/terms", "/courses", "/alerts"];

/** The API calls that failed while the page was used, and errors of the page itself. */
function problemsOf(page: Page) {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("response", (response) => {
    const path = new URL(response.url()).pathname;
    if (!path.startsWith("/api/") || response.status() < 400 || path.endsWith("/auth/refresh")) return;
    // Teaching assistants and department heads see totals only: the page explains this answer.
    if (path.endsWith("/students-at-risk") && response.status() === 403) return;
    problems.push(`${response.status()} ${path}`);
  });
  return problems;
}

async function demoSignIn(page: Page, role: string) {
  await page.goto("/login");
  await page.getByRole("button", { name: ROLES[role].button, exact: true }).click();
  await page.waitForURL(`**${ROLES[role].home}`);
}

for (const [role, { home, shows, menu }] of Object.entries(ROLES)) {
  test(`${role} opens every menu page and is kept out of the others`, async ({ page }) => {
    await signIn(page, `${role}1`);
    const problems = problemsOf(page);
    await page.waitForURL(`**${home}`);
    await expect(page.locator("main")).toContainText(shows, { timeout: 20_000 });

    const links = page.locator("aside nav a");
    const shown = await links.evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
    expect([...new Set(shown)].sort()).toEqual([home, ...menu].sort());
    for (const path of menu) {
      await page.locator(`aside nav a[href="${path}"]`).first().click();
      await page.waitForURL(`**${path}`);
      await expect(page.locator("main").getByRole("heading", { level: 1 }).first()).toBeVisible();
      await page.waitForLoadState("networkidle");
    }
    expect(problems).toEqual([]);

    // A page the role can't use shows a 403 status page instead of rendering.
    const hidden = LIMITED.find((path) => path !== home && !menu.includes(path));
    if (!hidden) return;
    await page.goto(hidden);
    await expect(page.locator("section[role=alert]")).toContainText("403");
    await expect(page.getByRole("link", { name: "Go to my dashboard" })).toHaveAttribute("href", home);
  });

  test(`${role} lands on its home page from the demo button`, async ({ page }) => {
    const problems = problemsOf(page);
    await demoSignIn(page, role);
    await expect(page.locator("main")).toContainText(shows, { timeout: 20_000 });
    await page.waitForLoadState("networkidle");
    expect(problems).toEqual([]);
  });
}

test("login page has no serious accessibility violations", async ({ page }) => {
  await page.goto("/login");
  const result = await new AxeBuilder({ page: page as never }).analyze();
  expect(result.violations.filter((v) => v.impact === "critical")).toEqual([]);
});

test("the API refuses data without a session, whatever headers the browser sends", async ({ request }) => {
  const response = await request.get("/api/v1/app/users", { headers: { "X-Role": "admin" } });
  expect(response.status()).toBe(401);
});

test("student settings, notifications and security tabs load live data", async ({ page }) => {
  const problems = problemsOf(page);
  await demoSignIn(page, "student");
  for (const tab of ["", "?tab=notifications", "?tab=security", "?tab=integrations"]) {
    await page.goto(`/settings${tab}`);
    await page.waitForLoadState("networkidle");
  }
  await expect(page.getByText(/simulated/i).first()).toBeVisible();
  expect(problems).toEqual([]);
});

test("student sends a direct message from the Messages page", async ({ page }) => {
  await demoSignIn(page, "student");
  const text = `Hello ${unique()}`;
  const status = await page.evaluate(async () => (await fetch("/api/v1/app/directory")).status);
  expect(status).toBe(401); // a bare fetch has no access token: the API requires one
  await page.goto("/messages");
  await page.getByRole("textbox").last().fill(text);
  await page.keyboard.press("Enter");
  await expect(page.getByText(text).first()).toBeVisible({ timeout: 10_000 });
});
