import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DisputesPage } from "@/pages/DisputesPage";

vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "u1", full_name: "Demo Owner", email: "owner@example.com" },
    organization: {
      id: "org-1",
      name: "Sahyadri Precision Components",
      is_demo: true,
      available_cash: "320000.00",
    },
    role: "owner",
    canWrite: true,
    isAuthenticated: true,
    organizations: [],
    switchOrganization: vi.fn(),
    logout: vi.fn(),
  }),
}));

const mockListResp = {
  summary: {
    open_issues_count: 1,
    amount_under_dispute: "20000.00",
    eligible_for_recovery: "80000.00",
    waiting_for_customer_count: 0,
  },
  total: 1,
  page: 1,
  limit: 25,
  items: [
    {
      id: "d-1",
      customer_id: "c-1",
      customer_name: "Bharat Steel Traders",
      invoice_id: "i-1",
      invoice_number: "SPC-2027-0101",
      invoice_outstanding: "100000.00",
      category: "damaged_goods",
      categories: ["damaged_goods"],
      description: "20 damaged components reported",
      disputed_amount: "20000.00",
      confirmed_disputed_amount: null,
      eligible_collection_amount: "80000.00",
      disputed_quantity: "20.000",
      priority: "high",
      status: "open",
      status_label: "New issue",
      pause_reminders: true,
      partial_recovery_authorized: false,
      evidence_count: 0,
      has_pending_approval: false,
      age_days: 1,
      resolution_notes: null,
      last_activity_at: "2026-12-30T10:00:00Z",
      created_at: "2026-12-30T10:00:00Z",
    },
  ],
};

const mockDetailResp = {
  id: "d-1",
  customer_id: "c-1",
  customer_name: "Bharat Steel Traders",
  invoice_id: "i-1",
  invoice_number: "SPC-2027-0101",
  invoice_status: "issued",
  invoice_due_date: "2027-01-10",
  invoice_days_overdue: 0,
  category: "damaged_goods",
  categories: ["damaged_goods"],
  description: "20 damaged components reported",
  priority: "high",
  status: "open",
  status_label: "New issue",
  requested_resolution: "replacement",
  source_channel: "whatsapp",
  source_message: {
    id: "m-1",
    raw_text:
      "Bhai 100 pieces mein se 20 damaged hai, baaki ka payment Friday tak kar dunga. Replacement bhej dena.",
    language: "hinglish",
    message_timestamp: "2026-12-30T09:30:00Z",
  },
  pause_reminders: true,
  partial_recovery_authorized: false,
  partial_recovery_authorized_amount: null,
  partial_recovery_authorized_at: null,
  disputed_amount: "20000.00",
  confirmed_disputed_amount: null,
  eligible_collection_amount: "80000.00",
  resolution_notes: null,
  reopened_count: 0,
  age_days: 1,
  created_at: "2026-12-30T10:00:00Z",
  resolved_at: null,
  financial_summary: {
    invoice_total: "100000.00",
    posted_payments: "0.00",
    approved_credits: "0.00",
    outstanding_balance: "100000.00",
    other_active_disputed_amount: "0.00",
    calculation_basis: "line_item_verified",
    disputed_quantity: "20.000",
    claimed_disputed_amount: "20000.00",
    potentially_undisputed_amount: "80000.00",
    requires_review: false,
    flags: [],
    line_details: [],
  },
  invoice_line_items: [
    {
      id: "l-1",
      line_number: 1,
      description: "Industrial Component",
      quantity: "100.000",
      unit: "pcs",
      unit_price: "1000.00",
      discount_pct: "0.00",
      discount_amount: "0.00",
      tax_rate_pct: "0.00",
      tax_amount: "0.00",
      final_line_amount: "100000.00",
      delivered_quantity: null,
    },
  ],
  evidence_storage_configured: true,
  evidence_storage_backend: "local_private",
  evidence_checklist: {
    category: "damaged_goods",
    total_items: 4,
    received_count: 0,
    progress_label: "0 of 4 requested documents received.",
    items: [{ key: "damage_photos", label: "Damage photographs", required: true, received: false }],
  },
  evidence: [],
  recommendations: [
    {
      option_type: "request_evidence",
      label: "Request additional evidence",
      reason: "Collect supporting documents before adjustment.",
      evidence_available: [],
      evidence_required: ["Damage photographs"],
      potentially_recoverable_amount: "80000.00",
      cash_flow_impact_summary: "Potential immediate collection: ₹80000.00",
      requires_approval: false,
      uncertainty_note: "Scenario estimate only.",
    },
  ],
  proposals: [],
  communications: [],
  timeline: [
    {
      id: "e-1",
      actor_type: "customer",
      actor_name: "Bharat Steel Traders",
      source: "whatsapp",
      event_type: "dispute_created",
      from_status: null,
      to_status: "open",
      amount: "20000.00",
      summary: "Payment issue reported: damaged goods.",
      is_customer_visible: true,
      created_at: "2026-12-30T10:00:00Z",
    },
  ],
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DisputesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Payment Issues Resolution Workspace", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/financial-impact")) {
          return {
            ok: true,
            status: 200,
            text: async () =>
              JSON.stringify({
                dispute_id: "d-1",
                invoice_number: "SPC-2027-0101",
                affected_collection_goals: [],
                cash_flow_note: "Undisputed amounts are not guaranteed cash.",
              }),
          };
        }
        if (url.includes("/disputes/d-1")) {
          return {
            ok: true,
            status: 200,
            text: async () => JSON.stringify(mockDetailResp),
          };
        }
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(mockListResp),
        };
      }),
    );
  });

  it("renders summary KPIs and Bharat Steel Traders row", async () => {
    renderPage();
    await waitFor(() => {
      expect(screen.getByText("Bharat Steel Traders")).toBeInTheDocument();
    });
    expect(screen.getByText("Amount under dispute")).toBeInTheDocument();
    expect(screen.getByText("Eligible for recovery")).toBeInTheDocument();
    expect(screen.getAllByText(/20,000/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/80,000/).length).toBeGreaterThan(0);
  });

  it("opens dispute detail workspace with line items, checklist, and original message", async () => {
    const user = userEvent.setup();
    renderPage();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Resolve" })).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Resolve" }));
    await waitFor(() => {
      expect(screen.getByText("Recommended next step")).toBeInTheDocument();
    });
    expect(screen.getByText(/Bhai 100 pieces mein se 20 damaged hai/)).toBeInTheDocument();
    expect(screen.getByText("Approve partial payment request")).toBeInTheDocument();
  });
});
