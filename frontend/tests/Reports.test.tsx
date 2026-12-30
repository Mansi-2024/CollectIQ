import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { ReportsPage } from "@/pages/ReportsPage";

function renderReports() {
  localStorage.setItem("collectiq_access_token", "test-token");
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/reports"]}>
        <AuthProvider>
          <ReportsPage />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ReportsPage filters and CSV export", () => {
  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders filtered receivables report and switches to Payment collections", async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes("/api/v1/auth/me")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              user: { id: "u1", email: "owner@demo.in", full_name: "Demo Owner" },
              organization: {
                id: "o1",
                name: "Test MSME",
                default_currency: "INR",
                timezone: "Asia/Kolkata",
                default_credit_terms_days: 30,
              },
              role: "owner",
              memberships: [],
            }),
        });
      }
      if (url.includes("/api/v1/customers")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              items: [{ id: "c1", display_name: "Bharat Steel Traders" }],
              total: 1,
            }),
        });
      }
      if (url.includes("/api/v1/reports?report_type=collections")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              report_type: "collections",
              as_of_date: "2026-12-30",
              date_filter_basis: "payment_date",
              summary: {
                record_count: 1,
                total_collected: "25000.00",
                total_unallocated: "0.00",
              },
              columns: [
                { key: "payment_date", label: "Date" },
                { key: "customer_name", label: "Customer" },
                { key: "amount", label: "Amount (INR)" },
              ],
              rows: [
                {
                  id: "p1",
                  payment_date: "2026-12-28",
                  customer_name: "Bharat Steel Traders",
                  amount: "25000.00",
                },
              ],
              buckets: [],
            }),
        });
      }
      if (url.includes("/api/v1/reports?report_type=receivables")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              report_type: "receivables",
              as_of_date: "2026-12-30",
              date_filter_basis: "invoice_date",
              summary: {
                record_count: 1,
                total_billed: "100000.00",
                total_paid: "20000.00",
                total_outstanding: "80000.00",
                total_overdue: "80000.00",
              },
              columns: [
                { key: "invoice_number", label: "Invoice #" },
                { key: "customer_name", label: "Customer" },
                { key: "outstanding_amount", label: "Outstanding (INR)" },
                { key: "status", label: "Status" },
              ],
              rows: [
                {
                  id: "i1",
                  invoice_number: "INV-101",
                  customer_name: "Bharat Steel Traders",
                  outstanding_amount: "80000.00",
                  status: "overdue",
                },
              ],
              buckets: [],
            }),
        });
      }
      return Promise.resolve({ ok: true, status: 200, text: async () => JSON.stringify({}) });
    });
    vi.stubGlobal("fetch", fetchMock);

    const user = userEvent.setup();
    renderReports();
    expect(await screen.findByText("INV-101")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export CSV/i })).toBeEnabled();

    await user.click(screen.getByRole("tab", { name: "Payment collections" }));
    await waitFor(() => expect(screen.getByText("Total collected")).toBeInTheDocument());
    expect(screen.getAllByText("₹25,000.00")).toHaveLength(2);
  });
});
