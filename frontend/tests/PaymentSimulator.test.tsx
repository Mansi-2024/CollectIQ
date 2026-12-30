import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "@/app/App";
import { CheckoutPage } from "@/pages/CheckoutPage";

function renderCheckout(token = "demo_opaque_token_1234567890") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/pay/${token}`]}>
        <Routes>
          <Route path="/pay/:token" element={<CheckoutPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Stage 2.2 Payment Simulator UI", () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders standalone demo checkout with zero real card/CVV inputs and settles simulated payment", async () => {
    let paid = false;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string, init?: RequestInit) => {
        if (url.includes("/simulate") && init?.method === "POST") {
          paid = true;
          return Promise.resolve({
            ok: true,
            status: 200,
            json: async () => ({
              attempt_id: "att-1",
              attempt_ref: "SIM-PAY-ABCD1234",
              event_id: "sim_evt_1",
              method: "upi",
              amount: "240000.00",
              status: "succeeded",
              outcome: "success",
              link_status: "paid",
              receipt_number: "SIM-RCPT-9999",
              reconciliation_ref: "SIM-REC-8888",
              remaining_after_payment: "0.00",
              failure_reason: null,
              reconciled_at: "2026-12-30T10:00:00Z",
            }),
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({
            status: paid ? "paid" : "created",
            is_simulated: true,
            banner_text: "Demo checkout · No real money will be transferred.",
            merchant_name: "Sahyadri Precision Components",
            invoice_number: "INV-2026-461",
            invoice_date: "2026-12-01",
            due_date: "2026-12-20",
            description: "Flagship overdue invoice",
            currency: "INR",
            requested_amount: "240000.00",
            paid_amount: paid ? "240000.00" : "0.00",
            remaining_amount: paid ? "0.00" : "240000.00",
            eligible_balance: paid ? "0.00" : "240000.00",
            has_disputed_hold: false,
            allow_partial_payments: true,
            expires_at: "2027-01-10T00:00:00Z",
            methods: [
              { id: "upi", label: "UPI", subtitle: "Illustrative UPI app flow (demo only)" },
              {
                id: "card",
                label: "Debit or Credit Card",
                subtitle: "Preconfigured fictional demo card",
              },
            ],
            pending_attempt: null,
            latest_receipt: paid
              ? {
                  attempt_id: "att-1",
                  receipt_number: "SIM-RCPT-9999",
                  attempt_ref: "SIM-PAY-ABCD1234",
                  reconciliation_ref: "SIM-REC-8888",
                  method: "upi",
                  amount: "240000.00",
                  remaining_after_payment: "0.00",
                  reconciled_at: "2026-12-30T10:00:00Z",
                }
              : null,
            recent_attempts: [],
          }),
        });
      }),
    );

    const user = userEvent.setup();
    renderCheckout();

    expect(
      await screen.findByText(/Demo checkout · No real money will be transferred/i),
    ).toBeInTheDocument();
    expect(await screen.findByText("INV-2026-461")).toBeInTheDocument();

    // Switch to Card and verify NO editable card number / CVV / OTP inputs exist
    await user.click(screen.getByRole("radio", { name: /Debit or Credit Card/i }));
    expect(screen.getByText("XXXX XXXX XXXX 0000")).toBeInTheDocument();
    expect(screen.queryByLabelText(/CVV/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Card number/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/OTP/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /UPI/i }));
    await user.click(screen.getByRole("button", { name: /Simulate UPI Payment/i }));

    await waitFor(() =>
      expect(screen.getByText("Simulated payment successful")).toBeInTheDocument(),
    );
    expect(screen.getByText("SIM-RCPT-9999")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Download demo receipt/i })).toBeInTheDocument();
  });

  it("renders simulator-mode Payment Links dashboard when simulator status is active", async () => {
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
                user: { id: "u1", email: "demo@example.in", full_name: "Mansi" },
                organization: {
                  id: "o1",
                  name: "Sahyadri Precision Components",
                  legal_name: null,
                  gstin: null,
                  default_currency: "INR",
                  timezone: "Asia/Kolkata",
                  default_credit_terms_days: 30,
                  is_demo: true,
                },
                role: "owner",
                memberships: [],
              }),
          });
        }
        if (url.includes("/api/v1/simulator/status")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                provider: "simulator",
                payment_mode: "test",
                simulator_enabled: true,
                demo_only: true,
                is_demo_workspace: true,
                can_create_links: true,
                live_mode_disabled: true,
                status_label: "Demo payments enabled",
                message: "Demo payments enabled. No real money will be transferred.",
                public_frontend_url: "http://localhost:5173",
              }),
          });
        }
        if (url.includes("/api/v1/simulator/payment-links")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                summary: {
                  active_links: 2,
                  awaiting_payment: "235000.00",
                  payments_received: "0.00",
                  payments_received_count: 0,
                  expired_links: 1,
                },
                items: [
                  {
                    id: "l1",
                    invoice_id: "i1",
                    customer_id: "c1",
                    customer_name: "Apex Auto Components",
                    invoice_number: "INV-2026-461",
                    invoice_due_date: "2026-12-12",
                    invoice_outstanding: "150000.00",
                    disputed_amount: "0.00",
                    eligible_amount: "150000.00",
                    provider: "simulator",
                    mode: "test",
                    is_simulated: true,
                    provider_link_id: "sim_plink_1",
                    short_url: "http://localhost:5173/pay/sampletoken123456",
                    amount: "150000.00",
                    paid_amount: "0.00",
                    remaining_amount: "150000.00",
                    allow_partial_payments: true,
                    currency: "INR",
                    status: "created",
                    last_outcome: null,
                    latest_attempt_status: null,
                    latest_attempt_id: null,
                    receipt_number: null,
                    has_pending_attempt: false,
                    attempt_count: 0,
                    payment_id: null,
                    expires_at: "2027-01-06T00:00:00Z",
                    created_at: "2026-12-30T00:00:00Z",
                  },
                ],
              }),
          });
        }
        return Promise.resolve({ ok: true, status: 200, text: async () => "[]" });
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/recoveriq"]}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText("Demo payments enabled", {}, { timeout: 10000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Active links")).toBeInTheDocument();
    expect(screen.getByText("Awaiting payment")).toBeInTheDocument();
    expect(
      await screen.findByText("Apex Auto Components", {}, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Create payment link/i })).toBeInTheDocument();
    expect(screen.queryByText(/Backend Environment/i)).not.toBeInTheDocument();
  }, 15000);
});
