import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

async function expectNoSidewaysScroll(page: Page) {
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(extra).toBe(0);
}

async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.target}`)).toEqual([]);
}

test("look up an app, choose a path and work through it", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("App name or website").fill("https://slack.com/apps");
  await expect(page.locator("#library").getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Get the guide" }).click();
  await expect(page).toHaveURL(/\/guides\/slack$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Slack");

  const tabs = page.getByRole("tab");
  const other = tabs.and(page.locator("[aria-selected=false]")).first();
  const name = await other.locator("span").first().innerText();
  await other.click();
  await expect(page).toHaveURL(/path=/);
  await expect(page.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");

  const first = page.getByRole("checkbox").first();
  await first.check();
  await expect(page.getByText(/^1 of \d+ done/)).toBeVisible();
  // A reload keeps both the path and the progress.
  await page.reload();
  await expect(page.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("checkbox").first()).toBeChecked();
});

test("every statement can be traced to a quote and a source", async ({ page }) => {
  await page.goto("/guides/gmail");
  await page.getByRole("button", { name: /Show evidence/ }).first().click();
  const popover = page.getByRole("dialog");
  await expect(popover.locator("blockquote").first()).not.toBeEmpty();
  await expect(popover.getByRole("link").first()).toHaveAttribute("href", /^https:\/\//);
  await page.keyboard.press("Escape");
  await expect(popover).toBeHidden();
});

test("a guide can be taken away as Markdown", async ({ request }) => {
  const response = await request.get("/api/guides/github.md");
  expect(response.headers()["content-type"]).toContain("text/markdown");
  const text = await response.text();
  expect(text).toContain("# GitHub: OAuth setup and approval");
  expect(text).toContain("## Evidence");
});

test("filters narrow the library and can be cleared", async ({ page }) => {
  await page.goto("/");
  const rows = page.locator("#library").getByRole("listitem");
  const all = await rows.count();
  await page.getByLabel("Review").selectOption("none");
  expect(await rows.count()).toBeLessThan(all);
  await page.getByLabel("Category").selectOption("hr");
  await expect(page.getByText("No guide matches")).toBeVisible();
  await page.getByRole("button", { name: "Clear search and filters" }).click();
  await expect(rows).toHaveCount(all);
});

test("an unknown app is explained when live research is off", async ({ page, request }) => {
  const meta = (await (await request.get("/api/meta")).json()) as { live_research: boolean };
  // On a deployed site with a key, pressing the button would start a real, paid run.
  test.skip(meta.live_research, "live research is on here");
  await page.goto("/");
  await page.getByLabel("App name or website").fill("Xero");
  await expect(page.locator("#app-hint")).toContainText(/Live research (is turned off|needs)/);
  await page.getByRole("button", { name: "Get the guide" }).click();
  await expect(page.locator("#app-hint")).toContainText(/Live research (is turned off|needs)/);
  await expect(page).toHaveURL(/\/$/);
});

test("a recorded run shows how a guide was made", async ({ page }) => {
  await page.goto("/guides/webflow");
  await page.getByRole("link", { name: "See how it was researched" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Webflow");
  await expect(page.getByText(/^Guide ready/)).toBeVisible();
  // Rebuilt in the browser from the stored event stream.
  await expect(page.getByText("Claims recorded").locator("..")).toContainText("87");
  await page.getByRole("button", { name: /Research approval/ }).click();
  await expect(page.getByRole("heading", { name: "Research approval" })).toBeVisible();
  await expectNoSidewaysScroll(page);
  await expectAccessible(page);
});

test("a wrong address is explained", async ({ page }) => {
  for (const path of ["/guides/nope", "/runs/nope", "/nowhere"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "There's nothing at this address",
    );
  }
});

for (const path of ["/", "/guides/instagram", "/guides/gmail", "/how-it-works"]) {
  test(`${path} fits the screen and passes accessibility checks`, async ({ page }) => {
    await page.goto(path);
    await expectNoSidewaysScroll(page);
    await expectAccessible(page);
    await page.emulateMedia({ colorScheme: "dark" });
    await expectAccessible(page);
  });
}
