// Complete tasks from start to finish, as a person does them.
import { expect, test, type Browser, type Page } from "@playwright/test";
import { email, openMenu, password, signIn, signUp, typeLogin, unique } from "./person";

/** A second person on their own computer. */
const newVisitor = async (browser: Browser) => (await browser.newContext()).newPage();

async function changePassword(page: Page, from: string, to: string) {
  await openMenu(page, "Account security");
  await page.getByLabel("Current password").fill(from);
  await page.getByLabel("New password").fill(to);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("status")).toContainText("Password changed");
}

test("a new student signs up with a key from the admin, and a second person can't reuse it", async ({
  page,
  browser,
}) => {
  await signIn(page, "admin1");
  await openMenu(page, "Registration keys");
  await page.getByLabel("Role").selectOption("student");
  await page.getByRole("button", { name: "Generate key" }).click();
  const key = (await page.locator("code").first().innerText()).trim();

  const student = await newVisitor(browser);
  const mail = `new.${unique()}@example.com`;
  await signUp(student, "Student", key, mail);
  await student.waitForURL("**/verify-email**");
  await student.getByLabel("Six-digit code").fill(await email(mail, /is (\d{6})/));
  await student.keyboard.press("Enter");
  await expect(student.getByText(/confirmed|verified/i).first()).toBeVisible();
  await signIn(student, mail, "Good-Password-2026");

  const second = await newVisitor(browser);
  await signUp(second, "Student", key, `second.${unique()}@example.com`);
  await expect(second.getByText("has reached its usage limit")).toBeVisible();
});

test("wrong password shows a message, then the right one works", async ({ page }) => {
  await typeLogin(page, "student11", "not-my-password");
  await expect(page.getByRole("status")).not.toBeEmpty();
  expect(page.url()).toContain("/login");
  await signIn(page, "student11");
});

test("a visitor is sent to sign-in and then back to the page they wanted", async ({ page }) => {
  await page.goto("/alerts");
  await page.waitForURL("**/login?next=**");
  await page.getByLabel("Institutional email").fill("student12@example.com");
  await page.getByLabel("Password", { exact: true }).fill(password());
  await page.keyboard.press("Enter");
  await page.waitForURL("**/alerts");
});

test("after signing out, the Back button doesn't show the account", async ({ page }) => {
  await signIn(page, "student13");
  await openMenu(page, "Workload");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/login$/);
  await page.goBack();
  await expect(page.getByLabel("Institutional email")).toBeVisible();
});

test("signing in with the keyboard only", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Institutional email").focus();
  await page.keyboard.type("student14@example.com");
  await page.keyboard.press("Tab");
  await page.keyboard.type(password());
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.waitForURL("**/dashboard");
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => document.activeElement !== document.body)).toBe(true);
});

test("forgotten password: the emailed link sets a new one", async ({ page }) => {
  const mail = "student15@example.com";
  const changed = `Changed-${unique()}`;
  await page.goto("/login");
  await page.getByLabel("Institutional email").fill(mail);
  await page.getByRole("button", { name: "Forgot password?" }).click();
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status")).toContainText("reset link");

  const token = await email(mail, /#token=([\w-]+)/);
  await page.goto(`/reset-password#token=${token}`);
  await page.reload();
  await page.getByLabel("New password (12+ characters)").fill(changed);
  await page.getByLabel("Confirm new password").fill(changed);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();
  await signIn(page, mail, changed);
});

test("admin disables a user, who then can't sign in, and enables them again", async ({ page, browser }) => {
  page.on("dialog", (dialog) => dialog.accept());
  await signIn(page, "admin1");
  await openMenu(page, "Users");
  await page.getByLabel("Search name, email or role").fill("student16@example.com");
  await page.getByRole("button", { name: "Disable" }).click();
  await expect(page.getByRole("button", { name: "Enable" })).toBeVisible();

  const student = await newVisitor(browser);
  await typeLogin(student, "student16");
  await expect(student.getByRole("status")).not.toBeEmpty();

  await page.getByRole("button", { name: "Enable" }).click();
  await expect(page.getByRole("button", { name: "Disable" })).toBeVisible();
  await signIn(student, "student16");
});

test("student looks at the week, month and year", async ({ page }) => {
  await signIn(page, "student1");
  await openMenu(page, "Workload");
  await expect(page.getByRole("heading", { name: "This week by course" })).toBeVisible();
  for (const view of ["month", "year", "week"]) {
    const button = page.getByRole("button", { name: view, exact: true });
    await button.click();
    await expect(button).toHaveAttribute("aria-pressed", "true");
    if (view === "year") continue; // the year has no next or previous button
    await page.getByRole("button", { name: `Next ${view}` }).click();
    await page.getByRole("button", { name: `Previous ${view}` }).click();
  }
});

test("student runs a task board from start to finish", async ({ page }) => {
  const title = `Board ${unique()}`;
  const task = "Write the introduction";
  const board = page.locator(".board");
  const dialog = page.getByRole("dialog");
  page.on("dialog", (question) => question.accept());
  await signIn(page, "student17");
  await openMenu(page, "Projects");

  await page.getByRole("button", { name: "New board" }).click();
  await dialog.locator("input[name=title]").fill(title);
  await dialog.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  await page.getByRole("button", { name: "Add task" }).click();
  await dialog.getByLabel("Title").fill(task);
  await dialog.getByRole("button", { name: "Add task" }).click();
  await expect(board.getByText(task)).toBeVisible();

  await page.getByRole("button", { name: task, exact: true }).click();
  await dialog.getByLabel("Write a comment").fill("I start today");
  await dialog.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(dialog.getByText("I start today")).toBeVisible();
  await dialog.getByLabel("New checklist item").fill("Read the brief");
  await dialog.getByRole("button", { name: "Add item" }).click();
  await expect(dialog.getByLabel("Read the brief", { exact: true })).toBeVisible();

  await dialog.getByLabel("Column").selectOption({ label: "Done" });
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.locator(".column", { hasText: "Done" }).getByText(task)).toBeVisible();

  await page.getByRole("button", { name: task, exact: true }).click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(board.getByText(task)).toHaveCount(0);
});

test("instructor searches for a student and opens the early warning", async ({ page }) => {
  await signIn(page, "instructor3");
  await openMenu(page, "Early warning");
  const rows = page.locator("tbody tr");
  const student = rows.first().getByRole("button");
  await page.getByLabel("Search by name").fill(await student.innerText());
  await expect(rows).toHaveCount(1);
  await student.click();
  await expect(page.getByText("Suggested next steps")).toBeVisible();
});

test("changing the password: the old one stops working", async ({ page, browser }) => {
  const changed = "Another-Pass-2026";
  await signIn(page, "student18");
  await changePassword(page, password(), changed);

  const other = await newVisitor(browser);
  await typeLogin(other, "student18");
  await expect(other.getByRole("status")).not.toBeEmpty();
  await signIn(other, "student18", changed);
  await changePassword(other, changed, password()); // so the test can run again on the same data
});

for (const who of ["student19", "admin1"]) {
  test(`${who} on a phone: every page fits the screen`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 });
    await signIn(page, who);
    const links = await page.locator("nav a").evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
    for (const link of links) {
      await page.goto(link, { waitUntil: "networkidle" }); // a page can get wider when its data arrives
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const tooWide = await page.evaluate(() => document.scrollingElement!.scrollWidth - innerWidth);
      expect(tooWide, link).toBeLessThanOrEqual(1);
    }
  });
}
