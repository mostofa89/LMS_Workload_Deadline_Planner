// What a person can do on the site: sign in, open a menu page, read their email.
import { createHmac } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, type Page } from "@playwright/test";

const DATA = join(__dirname, ".data"); // written by api.py

/** The password of every sample account. */
export const password = () => readFileSync(join(DATA, "password"), "utf8");

/** The institution of every sample account: the first one that seed_demo.py makes. */
const institution = () => {
  const seed = readFileSync(join(__dirname, "../../backend/scripts/seed_demo.py"), "utf8");
  const first = (list: string) => seed.match(new RegExp(`^${list} = \\(?\\[?"([^"]+)"`, "m"))![1];
  return `${first("PLACES")} ${first("KINDS")}`;
};

export const unique = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

const currentStep = () => Math.floor(Date.now() / 30_000);

/** What an authenticator app shows for this key during a 30-second step. */
function appCode(key: string, step: number) {
  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...key].map((c) => letters.indexOf(c).toString(2).padStart(5, "0")).join("");
  const secret = Buffer.from(bits.match(/.{8}/g)!.map((byte) => parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", secret).update(counter).digest();
  const number = digest.readUInt32BE(digest[19] & 15) & 0x7fffffff;
  return String(number % 1_000_000).padStart(6, "0");
}

/** Waits for an email in the log of the API and returns the part that `find` captures. */
export async function email(to: string, find: RegExp) {
  let found: string | undefined;
  await expect(() => {
    const log = readFileSync(join(DATA, "api.log"), "utf8");
    const start = log.lastIndexOf(to);
    expect(start, `an email to ${to}`).toBeGreaterThan(-1);
    found = log.slice(start, start + 1500).match(find)?.[1];
    expect(found, `${find} in the email to ${to}`).toBeTruthy();
  }).toPass({ timeout: 8_000 });
  return found!;
}

export async function typeLogin(page: Page, who: string, secret = password()) {
  await page.goto("/login");
  await page.getByLabel("Institutional email").fill(who.includes("@") ? who : `${who}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill(secret);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

/** Sets up the authenticator app the first time and uses it after that. A code works only once. */
async function confirmWithApp(page: Page, who: string) {
  const app = join(DATA, `app-${who}.json`);
  const code = page.getByLabel("Verification code");
  const confirm = page.getByRole("button", { name: "Confirm and continue" });
  await expect(code).toBeVisible();

  if (existsSync(app)) {
    const { key, used } = JSON.parse(readFileSync(app, "utf8"));
    const step = Math.max(used + 1, currentStep());
    while (step > currentStep() + 1) await page.waitForTimeout(500);
    writeFileSync(app, JSON.stringify({ key, used: step }));
    await code.fill(appCode(key, step));
    await confirm.click();
    return;
  }

  await page.getByRole("button", { name: "Set up an authenticator app instead" }).click();
  const text = await page.getByText(/[A-Z2-7]{32}/).first().innerText();
  const key = text.match(/[A-Z2-7]{32}/)![0];
  const step = currentStep();
  writeFileSync(app, JSON.stringify({ key, used: step }));
  await code.fill(appCode(key, step));
  await confirm.click();
  await expect(page.getByRole("heading", { name: "Save your recovery codes" })).toBeVisible();
  await page.getByRole("button", { name: "I've saved them, continue" }).click();
}

export async function signIn(page: Page, who: string, secret = password()) {
  await typeLogin(page, who, secret);
  await page.waitForURL((url) => url.pathname !== "/login");
  if (page.url().includes("two-factor")) await confirmWithApp(page, who);
  await expect(page.locator("aside nav a").first()).toBeAttached({ timeout: 15_000 });
}

export const menuLink = (page: Page, name: string) =>
  page.locator("aside nav").getByRole("link", { name, exact: true });

export const openMenu = (page: Page, name: string) => menuLink(page, name).click();

/** The page with the password and the sessions. */
export async function openSecurity(page: Page) {
  await page.goto("/settings?tab=security");
  await expect(page.getByLabel("Current password")).toBeVisible();
}

/** Signs up as a student of the first institution of the sample data. */
export async function signUp(page: Page, key: string, mail: string, secret = "Good-Password-2026") {
  await page.goto("/signup");
  await page.getByRole("radio", { name: /^Student/ }).check();
  await page.getByLabel("Full name").fill("New Person");
  await page.getByLabel("Email", { exact: true }).fill(mail);
  await page.getByLabel("Institution", { exact: true }).selectOption({ label: institution() });
  await page.getByLabel("Student signup key").fill(key);
  await page.getByLabel("Password (at least 12 characters)").fill(secret);
  await page.getByLabel("Confirm password").fill(secret);
  await page.getByRole("button", { name: "Create account" }).click();
}
