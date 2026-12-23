import { expect, test } from "@playwright/test";

// Needs the stack started against backend/tests/fake_linkedin.py. See "Develop" in the README.
const FAKE = process.env.FAKE_LINKEDIN;
const shots = process.env.SCREENSHOT_DIR;

test("connecting a real Page withdraws approvals, then posts only what is approved again", async ({ page, request }) => {
  test.skip(!FAKE, "FAKE_LINKEDIN is not set");
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(e.message));
  const shot = async (name: string) => {
    if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
  };

  await page.goto("/login");
  await page.getByLabel("Email").fill("owner@codedock.example");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Brand", exact: true }).click();

  // A separate client, so other brands stay simulated.
  const name = `LinkedIn test ${Date.now()}`;
  const add = page.locator("section", { has: page.getByRole("heading", { name: "Add a brand" }) });
  await add.getByLabel("Brand name").fill(name);
  await add.getByLabel("Client").selectOption("new");
  await add.getByRole("button", { name: "Add brand" }).click();
  await expect(page.getByRole("heading", { name: `People at ${name}` })).toBeVisible();

  await page.getByRole("link", { name: "Dashboard" }).click();
  await page.getByRole("link", { name: "New campaign" }).click();
  await page.getByLabel("What should this campaign achieve?").fill("Explain what we do");
  await page.getByLabel("Number of posts").fill("1");
  await page.getByRole("button", { name: "Start campaign" }).click();
  await expect(page.getByText("Needs review")).toHaveCount(1);
  await page.getByRole("main").locator("a[href^='/review/']").first().click();
  await page.getByRole("tab", { name: /LinkedIn/ }).click();
  await page.getByRole("button", { name: "Approve LinkedIn" }).click();
  await expect(page.getByText(/Approved by/)).toBeVisible();
  const post = page.url();

  await page.getByRole("link", { name: "Brand", exact: true }).click();
  await page.getByRole("button", { name: "Connect LinkedIn" }).click();
  await expect(page.getByRole("button", { name: "Continue to LinkedIn" })).toBeDisabled();
  await page.getByLabel(/I agree to this use/).check();
  await shot("linkedin-0-consent");
  await page.getByRole("button", { name: "Continue to LinkedIn" }).click();
  await page.getByLabel("CodeDock Test Page").check();
  await shot("linkedin-1-choose");
  await page.getByRole("button", { name: "Connect this Page" }).click();
  await expect(page.getByText("1 post went back to review")).toBeVisible();
  await expect(page.getByText("Approved posts are published here for real.")).toBeVisible();
  await shot("linkedin-2-connected");

  await page.goto(post);
  await expect(page.getByText(/Approved by/)).toHaveCount(0);
  await expect(page.getByText(/You are approving this for CodeDock Test Page on LinkedIn/)).toBeVisible();
  await page.getByRole("button", { name: "Approve LinkedIn" }).click();
  await expect(page.getByText("This is a real post.")).toBeVisible();
  const before = (await (await request.get(`${FAKE}/_posts`)).json()).length;
  await page.getByRole("button", { name: "Publish now" }).click();
  await shot("linkedin-3-publish");
  await page.getByRole("button", { name: "Yes, publish to CodeDock Test Page" }).click();
  await expect(page.getByRole("link", { name: "View post" })).toHaveAttribute("href", /linkedin\.com\/feed\/update/);
  await expect(page.getByText(/Simulated/)).toHaveCount(0);
  expect((await (await request.get(`${FAKE}/_posts`)).json()).length).toBe(before + 1);

  await page.getByRole("link", { name: "Brand", exact: true }).click();
  await page.getByRole("button", { name: "Delete LinkedIn data" }).click();
  await page.getByRole("button", { name: "Yes, delete it" }).click();
  await expect(page.getByText("LinkedIn data was deleted.")).toBeVisible();
  await expect(page.getByText("Not connected. LinkedIn posts are simulated.")).toBeVisible();

  await page.getByRole("button", { name: "Delete this client" }).click();
  await expect(page.getByRole("button", { name: "Delete forever" })).toBeDisabled();
  await page.getByLabel(`Type ${name} to confirm`).fill(name);
  await shot("linkedin-4-delete");
  await page.getByRole("button", { name: "Delete forever" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByLabel("Brand").locator("option", { hasText: name })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "CodeDock", exact: true })).toBeVisible();

  // Someone with no records of their own can leave completely.
  await page.context().clearCookies();
  await page.goto("/login");
  const email = `leaver-${Date.now()}@codedock.example`;
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Add your first brand" })).toBeVisible();
  await page.getByRole("button", { name: "Delete my account" }).click();
  await page.getByLabel(`Type ${email} to confirm`).fill(email);
  await page.getByRole("button", { name: "Delete forever" }).click();
  await expect(page).toHaveURL(/login/);
  expect(problems).toEqual([]);
});
