import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CollectionPlannerTab } from "@/features/planner/CollectionPlannerTab";

vi.mock("@/features/auth/AuthContext", () => ({
  useAuth: () => ({
    canWrite: true,
    organization: { id: "org-1", name: "Test Mfg", available_cash: "200000.00" },
  }),
}));

const sampleGoal = {
  id: "g-1",
  name: "Upcoming Staff Payroll",
  purpose: "employee_salaries",
  target_amount: "500000.00",
  currency: "INR",
  deadline: "2027-01-15",
  opening_cash_source: "organization",
  reserved_cash: "0.00",
  minimum_cash_buffer: "0.00",
  linked_obligation_id: "obl-1",
  strategy: "balanced",
  status: "needs_attention",
  active_version: 1,
  notes: null,
  progress: {
    verified_received: "0.00",
    allocated_amount: "0.00",
    active_promised: "50000.00",
    promised_is_not_received_note: "Promises are not received payments.",
  },
  current_plan: {
    id: "p-1",
    version: 1,
    strategy: "balanced",
    status: "proposed",
    revision_reason: "Initial plan",
    expires_at: null,
    snapshot: {
      distinct_customers: 1,
      follow_up_count: 1,
      total_requested: "220000.00",
      total_potentially_accelerated: "150000.00",
      remaining_funding_gap: "0.00",
      promise_dependencies: 0,
      issues_requiring_review: 0,
      funding_breakdown: {
        opening_cash: "200000.00",
        opening_cash_status: "provided",
        reserved_cash: "0.00",
        other_goals_reserved_cash: "0.00",
        eligible_opening_cash: "200000.00",
        target_amount: "500000.00",
        other_obligations_through_deadline: "0.00",
        minimum_cash_buffer: "0.00",
        total_required_funds: "500000.00",
        existing_expected_receipts: "80000.00",
        additional_cash_required: "220000.00",
        note: "Expected receipts are estimates, not secured cash.",
      },
      flagged_issues: [],
      excluded: [],
    },
    items: [
      {
        id: "it-1",
        customer_id: "c-1",
        customer_name: "Bharat Auto Components",
        invoice_id: "inv-1",
        invoice_number: "INV-2026-101",
        action_type: "request_partial_payment",
        outstanding_at_plan: "250000.00",
        requested_amount: "220000.00",
        baseline_expected_before_deadline: "70000.00",
        potentially_accelerated_amount: "150000.00",
        recommended_date: "2027-01-05",
        ranking_score: 0.85,
        reason_text: "₹2,50,000 is 14 days overdue with no open payment issue.",
        restriction_flags: [],
        status: "proposed",
        linked_task_id: null,
      },
    ],
  },
  revisions: [
    {
      id: "r-1",
      from_version: null,
      to_version: 1,
      trigger_type: "initial_plan",
      reason: "Initial collection plan generated for goal.",
      created_at: "2026-12-30T08:00:00Z",
    },
  ],
};

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("CollectionPlannerTab", () => {
  it("renders empty state and opens create goal modal", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify([]),
        json: async () => [],
        headers: new Headers({ "content-type": "application/json" }),
      }),
    );
    wrap(<CollectionPlannerTab obligations={[]} />);
    expect(await screen.findByText(/No collection goals created yet/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /New collection goal/i }));
    expect(screen.getByText(/Create collection goal/i)).toBeInTheDocument();
  });

  it("renders goal funding breakdown, safety notice, and allows selecting actions", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        text: async () => JSON.stringify([sampleGoal]),
        json: async () => [sampleGoal],
        headers: new Headers({ "content-type": "application/json" }),
      }),
    );
    wrap(<CollectionPlannerTab obligations={[]} />);
    expect(await screen.findByText(/Bharat Auto Components/i)).toBeInTheDocument();
    expect(screen.getByText(/Creating a plan never changes invoice balances/i)).toBeInTheDocument();
    const cb = screen.getByRole("checkbox", { name: /Select INV-2026-101/i });
    await userEvent.click(cb);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Approve selected \(1\)/i })).toBeEnabled();
    });
  });
});
