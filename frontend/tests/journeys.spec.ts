// Complete tasks from start to finish, as a person does them.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { email, openMenu, openSecurity, password, signIn, signUp, typeLogin, unique } from "./person";

/** A second person on their own computer. */
const newVisitor = async (browser: Browser) => (await browser.newContext()).newPage();

async function changePassword(page: Page, from: string, to: string) {
  await openSecurity(page);
  await page.getByLabel("Current password").fill(from);
  await page.getByLabel("New password (at least 12 characters)").fill(to);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByText("Password changed", { exact: true })).toBeVisible();
}

test("the chosen account type is readable on the sign-up page", async ({ page }) => {
  // Measure the final colors, not the partially transparent entrance animation.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/signup");
  for (const type of [/^Parent/, /^Staff/, /^Student/]) {
    await page.getByRole("radio", { name: type }).check();
    await page.waitForTimeout(300); // the colour changes gradually
    const result = await new AxeBuilder({ page: page as never }).include("main section").withRules(["color-contrast"]).analyze();
    expect(result.violations.flatMap((v) => v.nodes.map((n) => n.html))).toEqual([]);
  }
});

test("a new student signs up with a key from the admin, and a second person can't reuse it", async ({
  page,
  browser,
}) => {
  await signIn(page, "admin1");
  await openMenu(page, "Registration keys");
  await page.getByLabel("Role", { exact: true }).click();
  await page.getByRole("option", { name: "Student", exact: true }).click();
  await page.getByLabel("How many people can use the key").fill("1");
  await page.getByRole("button", { name: "Generate key" }).click();
  const key = (await page.locator("code").first().innerText()).trim();

  const student = await newVisitor(browser);
  const mail = `new.${unique()}@example.com`;
  await signUp(student, key, mail);
  await student.waitForURL("**/verify-email**");
  await expect(student.getByLabel("Email", { exact: true })).toHaveValue(mail);
  await student.getByLabel("Confirmation code").fill(await email(mail, /is (\d{6})/));
  await student.getByRole("button", { name: "Confirm email" }).click();
  await expect(student.getByText(/confirmed|verified/i).first()).toBeVisible();
  const next = student.getByRole("link", { name: "Continue to sign in" });
  await expect(next).toHaveCSS("color", "rgb(249, 250, 251)"); // light text: the button is black
  await signIn(student, mail, "Good-Password-2026");

  const second = await newVisitor(browser);
  await signUp(second, key, `second.${unique()}@example.com`);
  await expect(second.getByText("has reached its usage limit")).toBeVisible();
});

test("anyone joins as a student without a key where the institution allows it", async ({ page }) => {
  const mail = `open.${unique()}@example.com`;
  await page.goto("/signup");
  await page.getByLabel("Institution", { exact: true }).selectOption({ label: "Northfield University" });
  await expect(page.getByLabel("Student signup key")).toBeVisible();
  await page.getByLabel("Institution", { exact: true }).selectOption({ label: "Riverton University" });
  await expect(page.getByLabel("Student signup key")).toHaveCount(0);
  await page.getByLabel("Full name").fill("New Person");
  await page.getByLabel("Email", { exact: true }).fill(mail);
  await page.getByLabel("Password (at least 12 characters)").fill("Good-Password-2026");
  await page.getByLabel("Confirm password").fill("Good-Password-2026");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL("**/verify-email**");
  await page.getByLabel("Confirmation code").fill(await email(mail, /is (\d{6})/));
  await page.getByRole("button", { name: "Confirm email" }).click();
  await expect(page.getByText(/confirmed|verified/i).first()).toBeVisible();
  await signIn(page, mail, "Good-Password-2026");
  await expect(page).toHaveURL(/dashboard/);
});

test("wrong password shows a message, then the right one works", async ({ page }) => {
  await typeLogin(page, "student11", "not-my-password");
  await expect(page.locator("#password-error")).not.toBeEmpty();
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
  await page.getByRole("button", { name: /Amina|Rafi|Nadia|Tanvir|Sara|Student$/ }).last().click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL(/\/login$/);
  await page.goBack();
  await expect(page.getByText("401").or(page.getByLabel("Institutional email"))).toBeVisible();
  await expect(page.locator("aside nav a")).toHaveCount(0);
});

test("someone without an authenticator app gets a code by email on signing in", async ({ page }) => {
  await typeLogin(page, "instructor7");
  await expect(page.getByRole("heading", { name: "Two-step verification", exact: true })).toBeVisible(); // nothing to click: the code is on its way
  await expect(page.getByLabel("Authenticator key")).toHaveCount(0);
  const code = await email("instructor7@example.com", /sign-in code is (\d{6})/);

  await page.getByRole("button", { name: "Set up an authenticator app instead" }).click();
  await expect(page.getByLabel("Authenticator key")).toBeVisible();
  await page.getByRole("button", { name: "Email me a code instead" }).click(); // too soon for another one: the first still works
  await expect(page.getByRole("alert").filter({ hasText: "A code was just sent" })).toBeVisible();
  await page.getByLabel("Verification code").fill(code);
  await page.getByRole("button", { name: "Confirm and continue" }).click();
  await page.waitForURL("**/instructor");
});

test("signing in with the keyboard only", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Institutional email").focus();
  await page.keyboard.type("student14@example.com");
  await page.keyboard.press("Tab");
  await page.keyboard.type(password());
  const button = page.getByRole("button", { name: "Sign in", exact: true });
  while (!(await button.evaluate((el) => el === document.activeElement))) await page.keyboard.press("Tab");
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
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await expect(page.getByRole("heading", { name: "Forgot your password?" })).toBeVisible();
  await page.getByLabel("Institutional email").fill(mail);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status")).toContainText("reset link");

  const token = await email(mail, /#token=([\w-]+)/);
  await page.goto(`/reset-password#token=${token}`);
  await page.reload();
  await page.getByLabel("New password (at least 12 characters)").fill(changed);
  await page.getByLabel("Confirm new password").fill(changed);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();
  await signIn(page, mail, changed);
});

test("admin disables a user, who then can't sign in, and enables them again", async ({ page, browser }) => {
  await signIn(page, "admin1");
  await openMenu(page, "Users");
  await page.getByLabel("Search users").fill("student16@example.com");
  const active = page.getByRole("switch", { name: /^Account active/ });
  await expect(active).toHaveCount(1);
  await active.click();
  await expect(active).not.toBeChecked();

  const student = await newVisitor(browser);
  await typeLogin(student, "student16");
  await expect(student.locator("#password-error")).not.toBeEmpty();

  await active.click();
  await expect(active).toBeChecked();
  await signIn(student, "student16");
});

test("student looks at the week, month and year", async ({ page }) => {
  await signIn(page, "student1");
  await openMenu(page, "Workload");
  await expect(page.getByRole("heading", { name: "Workload Distribution" })).toBeVisible();
  for (const view of ["month", "year", "week"]) {
    const button = page.getByRole("button", { name: view, exact: true });
    await button.click();
    await expect(button).toHaveAttribute("aria-pressed", "true");
    if (view === "year") continue; // the year has no next or previous button
    await page.getByRole("button", { name: /^Next/ }).click();
    await page.getByRole("button", { name: /^Previous/ }).click();
  }
});

test("student runs a task board from start to finish", async ({ page }) => {
  const title = `Board ${unique()}`;
  const task = "Write the introduction";
  const dialog = page.getByRole("dialog");
  await signIn(page, "student17");
  await openMenu(page, "Project boards");

  await page.getByRole("button", { name: "New board" }).click();
  await dialog.getByLabel("Project name").fill(title);
  await dialog.getByRole("button", { name: "Create board" }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

  await page.getByRole("button", { name: "Add task" }).click();
  await dialog.getByLabel("Title").fill(task);
  await dialog.getByRole("button", { name: "Create task" }).click();
  const card = page.getByLabel(`Task: ${task}`);
  await expect(card).toBeVisible();

  await card.click();
  await dialog.getByLabel("Write a comment").fill("I start today");
  await dialog.getByRole("button", { name: "Send comment" }).click();
  await expect(dialog.getByText("I start today")).toBeVisible();
  await dialog.getByLabel("New checklist item").fill("Read the brief");
  await dialog.getByRole("button", { name: "Add item" }).click();
  await expect(dialog.getByLabel("Read the brief", { exact: true })).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  const done = page.getByLabel("Completed column");
  await done.scrollIntoViewIfNeeded();
  const [from, to] = [(await card.boundingBox())!, (await done.boundingBox())!];
  await page.mouse.move(from.x + 40, from.y + 20);
  await page.mouse.down();
  await page.mouse.move(from.x + 80, from.y + 40, { steps: 5 });
  await page.mouse.move(to.x + to.width / 2, to.y + 120, { steps: 15 });
  await page.waitForTimeout(200); // the board needs a moment to notice the column under the pointer
  await page.mouse.up();
  await expect(page.getByText("Moved to Completed")).toBeVisible();
  await expect(done.getByLabel(`Task: ${task}`)).toBeVisible();
  await page.reload();
  await expect(done.getByLabel(`Task: ${task}`)).toBeVisible();

  await card.click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: /Delete/ }).click();
  await expect(card).toHaveCount(0);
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
  await expect(other.locator("#password-error")).not.toBeEmpty();
  await signIn(other, "student18", changed);
  await changePassword(other, changed, password()); // so the test can run again on the same data
});

for (const who of ["student19", "admin1"]) {
  test(`${who} on a phone: every page fits the screen`, async ({ page }) => {
    await signIn(page, who);
    await page.setViewportSize({ width: 360, height: 740 });
    const links = await page.locator("aside nav a").evaluateAll((all) => all.map((a) => a.getAttribute("href")!));
    for (const link of links) {
      await page.goto(link, { waitUntil: "networkidle" }); // a page can get wider when its data arrives
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const tooWide = await page.evaluate(() => document.scrollingElement!.scrollWidth - innerWidth);
      expect(tooWide, link).toBeLessThanOrEqual(1);
    }
  });
}
