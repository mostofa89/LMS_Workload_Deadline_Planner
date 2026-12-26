// What a person would expect. Some of these fail until the later stages of the plan are done.
import { expect, test } from "@playwright/test";
import { menuLink, openMenu, signIn, unique } from "./person";

const link = { timeout: 2_000 };

test("'Sign out other sessions' keeps me signed in", async ({ page, browser }) => {
  const phone = await (await browser.newContext()).newPage();
  await signIn(phone, "student21");
  await signIn(page, "student21");
  await openMenu(page, "Account security");
  const answer = page.waitForResponse((response) => response.request().method() !== "GET");
  await page.getByRole("button", { name: "Sign out other sessions" }).click();
  await answer;

  await phone.goto("/settings");
  await expect(phone.getByLabel("Institutional email")).toBeVisible();
  await page.goto("/settings", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "Account security" })).toBeVisible();
});

test("a parent can see how their child is doing", async ({ page }) => {
  await signIn(page, "parent2");
  await expect(page.locator("nav").getByRole("link", { name: /warning|child|student/i })).toHaveCount(1, link);
});

test("a student can see their own early-warning score", async ({ page }) => {
  await signIn(page, "student22");
  await expect(menuLink(page, "Early warning")).toHaveCount(1, link);
});

test("support can look up an account", async ({ page }) => {
  await signIn(page, "support1");
  await expect(page.locator("nav").getByRole("link", { name: /account help|users|accounts/i })).toHaveCount(1, link);
});

test("a registrar can make a student key", async ({ page }) => {
  await signIn(page, "registrar1");
  await openMenu(page, "Registration keys");
  await page.getByLabel("Role").selectOption("student");
  await page.getByRole("button", { name: "Generate key" }).click();
  await expect(page.getByText("Copy this key now")).toBeVisible();
});

test("a department head isn't offered buttons that fail", async ({ page }) => {
  await signIn(page, "department_head2");
  await openMenu(page, "Roles & permissions");
  await expect(page.locator("tbody tr").first()).toBeVisible();
  await expect(page.locator("tbody input:enabled")).toHaveCount(0, link);
});

test("a teammate's new task appears without reloading", async ({ page, browser }) => {
  const title = `Shared task ${unique()}`;
  await signIn(page, "student23");
  await openMenu(page, "Projects");
  await expect(page.locator(".board")).toBeVisible();

  const other = await (await browser.newContext()).newPage();
  await signIn(other, "student23");
  await openMenu(other, "Projects");
  await other.getByRole("button", { name: "Add task" }).click();
  const dialog = other.getByRole("dialog");
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByRole("button", { name: "Add task" }).click();
  await expect(other.locator(".board").getByText(title)).toBeVisible();

  await expect(page.locator(".board").getByText(title)).toBeVisible({ timeout: 32_000 });
});

test("an admin can give someone a role", async ({ page }) => {
  await signIn(page, "admin1");
  await openMenu(page, "Users");
  await expect(page.getByRole("button", { name: "Disable" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /role/i }).first()).toBeVisible(link);
});
