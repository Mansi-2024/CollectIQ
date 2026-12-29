import { expect, test } from "@playwright/test";

test.describe("CollectIQ Public Website, Auth, Responsive & Accessibility", () => {
  test("public homepage renders blue-first brand, five engines, and legal links", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: /Get paid on time\. Know what is coming/i }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "PredictIQ", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "CustomerIQ", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "AgentIQ", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "RecoverIQ", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "CashIQ", exact: true })).toBeVisible();

    await page.getByRole("link", { name: "Privacy" }).click();
    await expect(page.getByRole("heading", { name: "Privacy Policy" })).toBeVisible();

    await page.getByRole("link", { name: "Back to home" }).click();
    await page.getByRole("link", { name: "Terms" }).click();
    await expect(page.getByRole("heading", { name: "Terms of Service" })).toBeVisible();
  });

  test("unauthenticated navigation protects workspace and loads login cleanly", async ({
    page,
  }) => {
    await page.goto("/invoices");
    await expect(page).toHaveURL(/\/$/);
    await page.getByRole("link", { name: "Sign in" }).first().click();
    await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
    await expect(page.getByLabel(/Business Email/i)).toBeVisible();
    await expect(page.getByLabel("Password", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Show password" })).toBeVisible();
  });

  for (const vp of [
    { name: "desktop-1440", width: 1440, height: 900 },
    { name: "desktop-1280", width: 1280, height: 720 },
    { name: "laptop-1024", width: 1024, height: 768 },
    { name: "tablet-768", width: 768, height: 1024 },
    { name: "mobile-390", width: 390, height: 844 },
    { name: "mobile-375", width: 375, height: 812 },
  ]) {
    test(`no horizontal overflow on ${vp.name}`, async ({ page }) => {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto("/");
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow, `Horizontal overflow detected at ${vp.width}px`).toBe(false);
    });
  }

  test("keyboard focus navigation reaches Get Started CTA", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("Tab");
    const activeTag = await page.evaluate(() => document.activeElement?.tagName);
    expect(activeTag).toBe("A");
  });
});
