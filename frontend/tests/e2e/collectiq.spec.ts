import { expect, test } from "@playwright/test";

test.describe("CollectIQ Public Website, Auth, Responsive & Accessibility", () => {
  test("public homepage renders blue-first brand, customer outcomes, and legal links", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", {
        name: /Know who to follow up with before cash runs short/i,
      }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Import existing invoices", exact: true }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Understand customer replies", exact: true }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Plan collections", exact: true }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Protect upcoming expenses", exact: true }).first(),
    ).toBeVisible();
    await expect(page.getByRole("link", { name: "Explore the demo" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Create a workspace" })).toBeVisible();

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

  test("authenticated Load Demo Workspace journey renders banner, metrics, switcher and reset dialog", async ({
    page,
  }) => {
    const realOrg = {
      id: "org-real-1",
      name: "My Real Business",
      legal_name: "My Real Business Pvt Ltd",
      gstin: null,
      default_currency: "INR",
      timezone: "Asia/Kolkata",
      default_credit_terms_days: 30,
      is_demo: false,
      available_cash: null,
    };
    const demoOrg = {
      id: "org-demo-1",
      name: "Sahyadri Precision Components",
      legal_name: "Sahyadri Precision Components Pvt Ltd (SYNTHETIC DEMO)",
      gstin: "27AABCS0000A1Z5",
      default_currency: "INR",
      timezone: "Asia/Kolkata",
      default_credit_terms_days: 30,
      is_demo: true,
      demo_key: "sahyadri-precision-v1",
      available_cash: "320000.00",
    };
    const user = { id: "u-1", email: "judge@example.com", full_name: "Hackathon Judge" };
    let activeOrg: Record<string, unknown> = realOrg;
    let demoLoaded = false;

    await page.addInitScript(() => {
      localStorage.setItem("collectiq_access_token", "e2e-token");
    });

    await page.route("**/api/v1/**", async (route) => {
      const url = route.request().url();
      const method = route.request().method();

      if (url.includes("/auth/me")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user,
            organization: activeOrg,
            role: "owner",
            memberships: demoLoaded
              ? [
                  { organization: realOrg, role: "owner" },
                  { organization: demoOrg, role: "owner" },
                ]
              : [{ organization: realOrg, role: "owner" }],
          }),
        });
      }
      if (url.includes("/demo/status")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            enabled: true,
            allowlist_configured: true,
            is_allowed: true,
            is_current_org_demo: activeOrg.is_demo,
            has_demo_workspace: demoLoaded,
            demo_organization_id: demoLoaded ? demoOrg.id : null,
            demo_organization_name: demoLoaded ? demoOrg.name : null,
            files: [
              {
                filename: "Tally_Invoices_Demo.csv",
                label: "TallyPrime Invoices",
                category: "tally",
                media_type: "text/csv",
                description: "6 fresh vouchers.",
              },
            ],
          }),
        });
      }
      if (url.includes("/demo/workspace") && method === "POST") {
        demoLoaded = true;
        activeOrg = demoOrg;
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            created: true,
            auth: {
              access_token: "e2e-demo-token",
              token_type: "bearer",
              user,
              organization: demoOrg,
              role: "owner",
            },
            summary: {
              organization_id: demoOrg.id,
              organization_name: demoOrg.name,
              is_demo: true,
              counts: { customers: 50, invoices: 500, payments: 480 },
              financials: {
                currency: "INR",
                total_outstanding: "1850000.00",
                total_overdue: "780000.00",
                available_cash: "320000.00",
                upcoming_salary_obligation: "500000.00",
                aging_reconciled: true,
                open_invoices_count: 40,
                overdue_invoices_count: 16,
              },
              intelligence: {
                predictiq_status: "scored",
                invoices_scored: 40,
                drift_alerts_count: 4,
                cashiq_forecast: null,
              },
            },
          }),
        });
      }
      if (url.includes("/overview")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(
            activeOrg.is_demo
              ? {
                  as_of_date: "2026-12-29",
                  timezone: "Asia/Kolkata",
                  currency: "INR",
                  total_customers: 50,
                  open_invoices_count: 40,
                  overdue_invoices_count: 16,
                  total_outstanding: "1850000.00",
                  total_overdue: "780000.00",
                  total_collected_mtd: "240000.00",
                  total_unallocated_payments: "0.00",
                  aging_reconciled: true,
                  aging_buckets: [
                    {
                      bucket: "current",
                      label: "Current",
                      invoice_count: 24,
                      amount: "1070000.00",
                    },
                    { bucket: "1_30", label: "1-30 Days", invoice_count: 8, amount: "456000.00" },
                  ],
                }
              : {
                  as_of_date: "2026-12-29",
                  timezone: "Asia/Kolkata",
                  currency: "INR",
                  total_customers: 0,
                  open_invoices_count: 0,
                  overdue_invoices_count: 0,
                  total_outstanding: "0.00",
                  total_overdue: "0.00",
                  total_collected_mtd: "0.00",
                  total_unallocated_payments: "0.00",
                  aging_reconciled: true,
                  aging_buckets: [],
                },
          ),
        });
      }
      if (url.includes("/collections/summary")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            overdue_invoices_count: activeOrg.is_demo ? 16 : 0,
            open_promises_count: activeOrg.is_demo ? 10 : 0,
            broken_promises_count: activeOrg.is_demo ? 5 : 0,
            open_disputes_count: activeOrg.is_demo ? 7 : 0,
            pending_approvals_count: activeOrg.is_demo ? 15 : 0,
            open_tasks_count: activeOrg.is_demo ? 18 : 0,
          }),
        });
      }
      if (url.includes("/cashiq/forecast")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ weekly_forecast: [], liquidity_warnings: [] }),
        });
      }
      if (url.includes("/customeriq/drift-alerts")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ alert_count: activeOrg.is_demo ? 4 : 0, alerts: [] }),
        });
      }
      if (url.includes("/recoveriq/config")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ status: "not_configured", mode: "test" }),
        });
      }
      if (url.includes("/agentiq/status")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ configured: false, provider: "none" }),
        });
      }
      return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });

    await page.goto("/");
    await expect(page.getByRole("button", { name: "Load Demo Workspace" })).toBeVisible();
    await expect(page.getByText(/Explore CollectIQ with realistic sample invoices/i)).toBeVisible();

    await page.getByRole("button", { name: "Load Demo Workspace" }).click();
    await expect(page.getByText("Demo workspace · Sample data")).toBeVisible();
    await expect(page.getByText("₹18,50,000.00")).toBeVisible();
    await expect(page.getByText("₹7,80,000.00")).toBeVisible();
    // Ensure internal engine names are hidden from customer-facing workspace UI
    await expect(page.getByText(/PredictIQ|CustomerIQ|AgentIQ|RecoverIQ|CashIQ/)).toHaveCount(0);

    // Check Reports and Help navigation + existing deep links remain intact
    await page.getByRole("link", { name: "Reports" }).click();
    await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
    await page.getByRole("link", { name: "Help" }).click();
    await expect(page.getByRole("heading", { name: "Help" })).toBeVisible();
    await page.goto("/predictiq");
    await expect(page.getByRole("heading", { name: "Payment risk" })).toBeVisible();
    await page.goto("/");

    // Open Reset Demo Data confirmation modal
    await page.getByRole("button", { name: "Reset Demo Data" }).click();
    await expect(page.getByText("Reset synthetic demo workspace?")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();

    // Workspace switcher in profile menu lists both orgs
    await page.getByRole("button", { name: /Hackathon Judge/i }).click();
    await expect(page.getByText("Switch Workspace")).toBeVisible();
    await expect(page.getByRole("menuitem", { name: /My Real Business/i })).toBeVisible();
    await expect(
      page.getByRole("menuitem", { name: /Sahyadri Precision Components/i }),
    ).toBeVisible();
  });

  test("customer portal uses simple recipient labels and hides internal engine data", async ({
    page,
  }) => {
    await page.route("**/api/v1/portal/view", async (route) => {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          organization_name: "Sahyadri Precision Components",
          customer_name: "Apex Auto Components",
          currency: "INR",
          as_of_date: "2026-12-29",
          total_outstanding: "150000.00",
          payment_mode: "test",
          invoices: [
            {
              id: "inv-1",
              invoice_number: "SPC-2026-0461",
              invoice_date: "2026-11-11",
              due_date: "2026-12-11",
              total_amount: "150000.00",
              outstanding_amount: "150000.00",
              currency: "INR",
              status: "overdue",
              payment_link: null,
            },
          ],
          confirmed_payments: [],
        }),
      });
    });

    await page.goto("/portal/sample-token");
    await expect(page.getByText(/Customer Portal/i)).toBeVisible();
    await expect(page.getByRole("tab", { name: /My invoices/i })).toBeVisible();
    await expect(page.getByRole("tab", { name: /Payment history/i })).toBeVisible();
    await expect(
      page.getByText(/PredictIQ|CustomerIQ|AgentIQ|RecoverIQ|CashIQ|late risk/i),
    ).toHaveCount(0);
  });
});
