import { expect, test, type Page } from "@playwright/test";

const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);
const shots = process.env.SCREENSHOT_DIR;
async function shot(page: Page, name: string) {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}

test("a post goes from idea to simulated publishing only after a person approves it", async ({ page }) => {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));

  await page.goto("/");
  await expect(page).toHaveURL(/login/);
  await page.getByLabel("Email").fill("owner@codedock.example");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "CodeDock", exact: true })).toBeVisible();
  await expect(page.getByText("Demo AI.")).toBeVisible();

  await page.getByRole("link", { name: "New campaign" }).click();
  const goal = `Help founders plan their first AI feature ${Date.now()}`;
  await page.getByLabel("What should this campaign achieve?").fill(goal);
  await expect(page.getByText("cannot cite sources")).toBeVisible();
  await page.getByLabel("Links to learn from").fill("https://example.com/report\nhttps://example.com/unreadable");
  await page.getByRole("button", { name: "Find links" }).click();
  await page.getByLabel("Sample article 2").uncheck();
  await shot(page, "0-find-links");
  await page.getByRole("button", { name: "Add 2 links" }).click();
  await expect(page.getByLabel("Links to learn from")).toHaveValue(/unreadable\nhttps:\/\/example.com\/sample-1\nhttps:\/\/example.org\/sample-3$/);
  await page.getByLabel("Notes").fill("Customers often ask where to start.");
  await page.getByLabel("Number of posts").fill("2");
  await shot(page, "0-new-campaign");
  await page.getByRole("button", { name: "Start campaign" }).click();
  await expect(page.getByRole("heading", { name: goal })).toBeVisible();
  await expect(page.getByText("Needs review")).toHaveCount(2);
  await expect(page.getByText("Could not be read, so it was not used")).toHaveCount(1);
  await expect(page.getByRole("link", { name: "example.com: report" }).first()).toBeVisible();
  await shot(page, "1-campaign");

  await page.getByRole("main").locator("a[href^='/review/']").first().click();
  await page.getByRole("tab", { name: /LinkedIn/ }).click();
  await expect(page.getByRole("button", { name: "Schedule", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Publish now" })).toHaveCount(0);
  await shot(page, "2-review");

  await page.getByRole("button", { name: "Approve LinkedIn" }).click();
  await expect(page.getByText(/Approved by/)).toBeVisible();

  // An edit after approval must withdraw it.
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByText("Saving a change withdraws the approval")).toBeVisible();
  const caption = page.getByLabel("Caption", { exact: false }).first();
  await caption.fill("Pick one small, real problem.");
  await page.getByRole("button", { name: "Improve caption" }).click();
  await expect(caption).toHaveValue("Start small. Pick one small, real problem.");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(caption).toHaveValue("Pick one small, real problem.");
  await page.getByRole("button", { name: "Create image" }).click();
  await expect(page.getByLabel("Alt text", { exact: false })).toHaveValue(/Demo alt text/);
  const image = Buffer.concat([PNG, Buffer.alloc(12_000_000)]); // larger than the proxy's default limit
  await page.getByLabel("Images and video").setInputFiles({ name: "chart.png", mimeType: "image/png", buffer: image });
  await expect(page.getByText("chart.png")).toBeVisible();
  await page.getByLabel("Alt text", { exact: false }).nth(1).fill("A chart with three steps");
  await shot(page, "2-edit");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("img", { name: "A chart with three steps" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve LinkedIn" })).toBeVisible();
  await expect(page.getByText(/Approved by/)).toHaveCount(0);
  await expect(page.getByText(/facts were not/)).toBeVisible();
  await expect(page.getByText("Made with AI", { exact: true })).toHaveCount(1);
  // The score follows the edit: the new caption no longer has steps.
  await expect(page.getByText("Missed: Steps or a list that is easy to lift out")).toBeVisible();
  await shot(page, "2-review-images");
  if (shots) {
    const size = page.viewportSize()!;
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "2-review-phone");
    await page.setViewportSize(size);
  }

  await page.getByRole("button", { name: "Approve LinkedIn" }).click();
  await page.locator("button[aria-pressed]").first().click();
  await shot(page, "3-approved");
  await page.getByRole("button", { name: "Schedule", exact: true }).click();
  await expect(page.getByText(/Scheduled for/)).toBeVisible();

  await page.getByRole("link", { name: "Calendar" }).click();
  await expect(page.getByRole("heading", { name: "Scheduled" })).toBeVisible();
  await shot(page, "4-calendar");
  await page.getByRole("main").locator("a[href*='platform=linkedin']").first().click();

  await page.getByRole("button", { name: "Publish now" }).click();
  await page.getByRole("button", { name: "Yes, publish now" }).click();
  await expect(page.getByText("Simulated. Nothing was posted to LinkedIn.")).toBeVisible();

  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByText("Simulated numbers.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Engagement rate by platform" })).toBeVisible();
  await expect(page.getByText("highest engagement rate so far")).toBeVisible();
  await shot(page, "5-analytics");

  await page.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByRole("heading", { name: "Waiting for your approval" })).toBeVisible();
  await expect(page.getByRole("main").locator("a[href^='/review/']").first()).toBeVisible();
  await shot(page, "6-dashboard");
  await page.getByRole("link", { name: "Brand", exact: true }).click();
  await expect(page.getByText("This is placeholder text")).toBeVisible();
  // The caption edited above teaches a rule, which counts only once a person accepts it.
  await page.getByRole("button", { name: "Suggest rules from my edits" }).click();
  await expect(page.getByLabel("Suggested rule")).toHaveValue(/keep captions short/);
  await shot(page, "7-brand");
  const rule = `Use plain words ${Date.now()}.`;
  await page.getByLabel("Suggested rule").fill(rule);
  await page.getByRole("button", { name: "Use this rule" }).click();
  await expect(page.getByRole("button", { name: `Remove rule: ${rule}` })).toBeVisible();
  await expect(page.getByText("Nothing new to learn from")).toBeVisible();
  await page.getByRole("button", { name: `Remove rule: ${rule}` }).click();
  await expect(page.getByText(rule)).toHaveCount(0);

  // The audit must never open a private address.
  await page.getByRole("link", { name: "Website", exact: true }).click();
  await page.getByLabel("Website address").fill("http://127.0.0.1");
  await page.getByRole("button", { name: "Audit website" }).click();
  await expect(page.getByText("127.0.0.1 is not a public website.")).toBeVisible({ timeout: 20_000 });
  expect(problems).toEqual([]);
});
