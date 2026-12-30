import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/app/App";

function renderApp(initialEntries: string[] = ["/"]) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={initialEntries}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("CollectIQ authenticated workspace shell", () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders public CollectIQ marketing homepage when unauthenticated", () => {
    renderApp();
    expect(
      screen.getByText(/Know who to follow up with before cash runs short\./i),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Import existing invoices").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Understand customer replies").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Plan collections")).toBeInTheDocument();
  });

  it("keeps a session on transport failure and clears it on confirmed expiry", async () => {
    localStorage.setItem("collectiq_access_token", "test-token");
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockRejectedValueOnce(new Error("offline"))
        .mockResolvedValue({ status: 401, ok: false, text: async () => "{}" }),
    );
    renderApp();
    await screen.findByRole("alert");
    expect(localStorage.getItem("collectiq_access_token")).toBe("test-token");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(localStorage.getItem("collectiq_access_token")).toBeNull());
  });

  it("renders workspace overview after verifying an active session token", async () => {
    localStorage.setItem("collectiq_access_token", "test-token");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/api/v1/auth/me")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                user: { id: "u1", email: "owner@demo.in", full_name: "Demo Owner" },
                organization: {
                  id: "o1",
                  name: "Kulkarni Components",
                  legal_name: null,
                  gstin: null,
                  default_currency: "INR",
                  timezone: "Asia/Kolkata",
                  default_credit_terms_days: 30,
                },
                role: "owner",
                memberships: [],
              }),
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              as_of_date: "2026-12-23",
              timezone: "Asia/Kolkata",
              currency: "INR",
              total_customers: 2,
              open_invoices_count: 0,
              overdue_invoices_count: 0,
              total_outstanding: "0.00",
              total_overdue: "0.00",
              total_collected_mtd: "0.00",
              total_unallocated_payments: "0.00",
              aging_buckets: [],
              aging_reconciled: true,
            }),
        });
      }),
    );

    renderApp();
    expect(
      (await screen.findAllByText(/Kulkarni Components/i, {}, { timeout: 12000 })).length,
    ).toBeGreaterThan(0);
    expect(await screen.findByText("No open invoices yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Home" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Invoices" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Customers" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Follow-ups" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Payments" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cash Flow" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reports" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Help" })).toBeInTheDocument();
    expect(
      screen.queryByText(/PredictIQ|CustomerIQ|AgentIQ|RecoverIQ|CashIQ/),
    ).not.toBeInTheDocument();
  }, 15000);

  it("renders read-only RecoverIQ env status panel with no secret inputs and verifies connectivity", async () => {
    localStorage.setItem("collectiq_access_token", "test-token");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/api/v1/auth/me")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                user: { id: "u1", email: "demo@collectiq.example.in", full_name: "Demo Owner" },
                organization: {
                  id: "o1",
                  name: "CollectIQ Demo Manufacturing Co (SYNTHETIC)",
                  legal_name: null,
                  gstin: null,
                  default_currency: "INR",
                  timezone: "Asia/Kolkata",
                  default_credit_terms_days: 30,
                },
                role: "owner",
                memberships: [],
              }),
          });
        }
        if (url.includes("/api/v1/recoveriq/config?verify=true")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                configured: true,
                provider: "razorpay",
                mode: "test",
                live_mode_disabled: true,
                credential_source: "env",
                allowed_organization_configured: true,
                organization_allowed: true,
                key_id_masked: "rzp_…99",
                webhook_secret_configured: true,
                verified_at: "2026-12-23T17:00:00Z",
                status: "connected",
                status_label: "CONNECTED",
                message: "Verified read-only connection to Razorpay Test API.",
              }),
          });
        }
        if (url.includes("/api/v1/recoveriq/config")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                configured: true,
                provider: "razorpay",
                mode: "test",
                live_mode_disabled: true,
                credential_source: "env",
                allowed_organization_configured: true,
                organization_allowed: true,
                key_id_masked: "rzp_…99",
                webhook_secret_configured: false,
                verified_at: null,
                status: "configured",
                status_label: "CONFIGURED",
                message: "Razorpay test credentials are configured in backend .env.",
              }),
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () => JSON.stringify([]),
        });
      }),
    );

    const user = userEvent.setup();
    renderApp(["/recoveriq"]);
    expect(
      await screen.findByRole("heading", { name: "Razorpay Connection Status" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Backend Environment")).toBeInTheDocument();
    expect(screen.getByText("rzp_…99")).toBeInTheDocument();
    expect(screen.getByText("Disabled")).toBeInTheDocument();
    expect(screen.getByText("CONFIGURED")).toBeInTheDocument();
    expect(screen.queryByLabelText(/Key Secret/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Verify Connection/i }));
    await waitFor(() => expect(screen.getByText("CONNECTED")).toBeInTheDocument());
  });
});
