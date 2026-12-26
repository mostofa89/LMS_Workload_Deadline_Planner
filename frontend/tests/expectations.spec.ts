// What a person would expect.
import { expect, test } from "@playwright/test";
import { menuLink, openMenu, openSecurity, signIn, unique } from "./person";

const link = { timeout: 2_000 };

test("'Sign out other sessions' keeps me signed in", async ({ page, browser }) => {
  const phone = await (await browser.newContext()).newPage();
  await signIn(phone, "student21");
  await signIn(page, "student21");
  await openSecurity(page);
  const answer = page.waitForResponse((response) => response.request().method() !== "GET");
  await page.getByRole("button", { name: "Sign out everywhere else" }).click();
  await answer;

  await phone.goto("/settings");
  await expect(phone.getByText("401")).toBeVisible();
  await phone.getByRole("link", { name: "Sign in" }).click();
  await expect(phone.getByLabel("Institutional email")).toBeVisible();
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.getByText("Signed-in sessions")).toBeVisible();
});

test("a parent can see how their child is doing", async ({ page }) => {
  await signIn(page, "parent2");
  await expect(page.locator("aside nav").getByRole("link", { name: /warning|child|student/i })).toHaveCount(1, link);
});

test("a student can see their own early-warning score", async ({ page }) => {
  await signIn(page, "student22");
  await expect(menuLink(page, "Early warning")).toHaveCount(1, link);
});

test("support can look up an account", async ({ page }) => {
  await signIn(page, "support1");
  await page.getByRole("tab", { name: "User Lookup" }).click();
  await page.getByLabel("Search users").fill("student1@example.com");
  await expect(page.getByText("student1@example.com", { exact: true })).toBeVisible();
});

test("a registrar can make a student key", async ({ page }) => {
  await signIn(page, "registrar1");
  await openMenu(page, "Registration keys");
  await page.getByLabel("Role", { exact: true }).click();
  await page.getByRole("option", { name: "Student", exact: true }).click();
  await page.getByRole("button", { name: "Generate key" }).click();
  await expect(page.getByText("copy it now")).toBeVisible();
});

test("a department head isn't offered buttons that fail", async ({ page }) => {
  await signIn(page, "department_head2");
  await expect(menuLink(page, "Roles & permissions")).toHaveCount(0, link);
  await page.goto("/roles-permissions");
  await expect(page.getByText("403")).toBeVisible();
  await expect(page.locator("tbody input:enabled")).toHaveCount(0, link);
});

test("a teammate's new task appears without reloading", async ({ page, browser }) => {
  const title = `Shared task ${unique()}`;
  await signIn(page, "student23");
  await openMenu(page, "Project boards");
  await expect(page.getByLabel("To Do column")).toBeVisible();

  const other = await (await browser.newContext()).newPage();
  await signIn(other, "student23");
  await openMenu(other, "Project boards");
  await other.getByRole("button", { name: "Add task" }).click();
  const dialog = other.getByRole("dialog");
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByRole("button", { name: "Create task" }).click();
  await expect(other.getByLabel(`Task: ${title}`)).toBeVisible();

  await expect(page.getByLabel(`Task: ${title}`)).toBeVisible({ timeout: 32_000 });
});

test("an admin can give someone a role", async ({ page }) => {
  await signIn(page, "admin1");
  await openMenu(page, "Users");
  await page.getByLabel("Search users").fill("teaching_assistant2@example.com");
  await expect(page.getByRole("switch", { name: /^Account active/ })).toHaveCount(1);
  await page.getByRole("button", { name: "Edit roles" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("listitem")).toHaveCount(1);
  await dialog.getByLabel("New role").selectOption({ label: "Registrar" });
  await dialog.getByRole("button", { name: "Add role" }).click();
  await expect(dialog.getByRole("listitem")).toHaveCount(2);
  await dialog.getByRole("button", { name: "Remove Registrar" }).click();
  await expect(dialog.getByRole("listitem")).toHaveCount(1);
});
