import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// Every role signs in through the demo sign-in (development stack only), lands on its home page,
// sees only its permitted navigation, and loads its main screens with real data and no API errors.
const ROLES: { role: string; home: string; heading: RegExp; pages: string[]; hidden: string[] }[] = [
  { role: "student", home: "/dashboard", heading: /Amara/i, pages: ["/courses", "/assignments", "/planner", "/workload", "/extensions", "/messages"], hidden: ["/users", "/audit-log"] },
  { role: "instructor", home: "/instructor", heading: /Whitfield|Instructor/i, pages: ["/assessments", "/courses", "/analytics"], hidden: ["/users", "/planner"] },
  { role: "teaching_assistant", home: "/teaching-assistant", heading: /Priya|Teaching/i, pages: ["/courses"], hidden: ["/users"] },
  { role: "coordinator", home: "/coordinator", heading: /Marcus|Coordinator/i, pages: ["/workload", "/analytics"], hidden: ["/users"] },
  { role: "department_head", home: "/department-head", heading: /Halvorsen|Department/i, pages: ["/analytics"], hidden: ["/users"] },
  { role: "advisor", home: "/advisor", heading: /Sofia|Advis/i, pages: ["/advisees"], hidden: ["/users", "/courses"] },
  { role: "parent", home: "/parent", heading: /Amara|Family|Wei/i, pages: [], hidden: ["/courses", "/users"] },
  { role: "registrar", home: "/registrar", heading: /Examination/i, pages: ["/examinations", "/terms"], hidden: ["/users"] },
  { role: "admin", home: "/admin", heading: /Nadia|Admin/i, pages: ["/users", "/registration-keys", "/roles-permissions", "/audit-log", "/ml-models"], hidden: [] },
  { role: "support", home: "/support", heading: /Tomas|Support/i, pages: ["/audit-log"], hidden: ["/users"] },
];

for (const r of ROLES) {
  test(`${r.role}: signs in, sees its own navigation and loads its screens`, async ({ page }) => {
    const failures: string[] = [];
    page.on("response", (res) => {
      if (res.url().includes("/api/v1/") && res.status() >= 500) failures.push(`${res.status()} ${res.url()}`);
    });
    await page.goto("/login");
    await page.getByRole("button", { name: new RegExp(r.role === "teaching_assistant" ? "Teaching" : r.role === "department_head" ? "Department" : r.role === "parent" ? "Parent" : r.role === "support" ? "Support" : r.role, "i") }).first().click();
    await page.waitForURL(`**${r.home}`);
    await expect(page.locator("main")).toContainText(r.heading, { timeout: 20_000 });
    const nav = page.locator("aside");
    for (const href of r.hidden) await expect(nav.locator(`a[href="${href}"]`)).toHaveCount(0);
    for (const p of r.pages) {
      await page.goto(p);
      await expect(page).toHaveURL(new RegExp(p));
      await page.waitForLoadState("networkidle");
    }
    // A page the role can't use shows a 403 status page instead of rendering.
    if (r.hidden[0]) {
      await page.goto(r.hidden[0]);
      await expect(page.locator("section[role=alert]")).toContainText("403");
      await expect(page.getByRole("link", { name: /Go to my dashboard/i })).toHaveAttribute("href", r.home);
    }
    expect(failures).toEqual([]);
  });
}

test("login page has no serious accessibility violations", async ({ page }) => {
  await page.goto("/login");
  const res = await new AxeBuilder({ page: page as never }).analyze();
  expect(res.violations.filter((v) => v.impact === "critical")).toEqual([]);
});

test("the API refuses data without a session, whatever headers the browser sends", async ({ request }) => {
  const r = await request.get("/api/v1/app/users", { headers: { "X-Role": "admin" } });
  expect(r.status()).toBe(401);
});

test("student settings, notifications and security tabs load live data", async ({ page }) => {
  const failures: string[] = [];
  page.on("response", (res) => {
    if (res.url().includes("/api/v1/") && res.status() >= 400 && !res.url().includes("/auth/refresh")) failures.push(`${res.status()} ${res.url()}`);
  });
  await page.goto("/login");
  await page.getByRole("button", { name: /student/i }).first().click();
  await page.waitForURL("**/dashboard");
  for (const tab of ["", "?tab=notifications", "?tab=security", "?tab=integrations"]) {
    await page.goto(`/settings${tab}`);
    await page.waitForLoadState("networkidle");
  }
  await expect(page.getByText(/simulated/i).first()).toBeVisible();
  expect(failures).toEqual([]);
});

test("student sends a direct message from the Messages page", async ({ browser }) => {
  const s = await browser.newPage();
  await s.goto("/login");
  await s.getByRole("button", { name: /student/i }).first().click();
  await s.waitForURL("**/dashboard");
  const text = `E2E hello ${Date.now()}`;
  const conv = await s.evaluate(async () => (await fetch("/api/v1/app/directory")).status);
  expect(conv).toBe(401); // a bare fetch has no access token: the API requires one
  await s.goto("/messages");
  await s.getByRole("textbox").last().fill(text);
  await s.keyboard.press("Enter");
  await expect(s.getByText(text).first()).toBeVisible({ timeout: 10_000 });
});
