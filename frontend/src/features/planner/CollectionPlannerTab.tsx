import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  GitCompare,
  History,
  Plus,
  RefreshCw,
  ShieldCheck,
  Target,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Modal } from "@/components/ui/Overlay";
import {
  Button,
  Card,
  Field,
  Input,
  InsightPanel,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest } from "@/services/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

interface ObligationOption {
  id: string;
  name: string;
  amount: string;
  due_date: string;
}

interface PlanItem {
  id: string;
  customer_id: string;
  customer_name: string;
  invoice_id: string;
  invoice_number: string;
  action_type: string;
  outstanding_at_plan: string;
  requested_amount: string;
  baseline_expected_before_deadline: string;
  potentially_accelerated_amount: string;
  recommended_date: string;
  ranking_score: number;
  reason_text: string;
  restriction_flags: string[];
  status: string;
  linked_task_id: string | null;
}

interface FundingBreakdown {
  opening_cash: string | null;
  opening_cash_status: "provided" | "unknown";
  reserved_cash: string;
  other_goals_reserved_cash: string;
  eligible_opening_cash: string | null;
  target_amount: string;
  other_obligations_through_deadline: string;
  minimum_cash_buffer: string;
  total_required_funds: string;
  existing_expected_receipts: string;
  additional_cash_required: string | null;
  note: string;
}

interface GoalDetail {
  id: string;
  name: string;
  purpose: string;
  target_amount: string;
  currency: string;
  deadline: string;
  opening_cash_source: string;
  reserved_cash: string;
  minimum_cash_buffer: string;
  linked_obligation_id: string | null;
  strategy: string;
  status: string;
  active_version: number;
  notes: string | null;
  progress: {
    verified_received: string;
    allocated_amount: string;
    active_promised: string;
    promised_is_not_received_note: string;
  };
  current_plan: {
    id: string;
    version: number;
    strategy: string;
    status: string;
    revision_reason: string | null;
    expires_at: string | null;
    snapshot: {
      distinct_customers: number;
      follow_up_count: number;
      total_requested: string;
      total_potentially_accelerated: string;
      remaining_funding_gap: string;
      promise_dependencies: number;
      issues_requiring_review: number;
      early_shortfall_before_deadline?: boolean;
      funding_breakdown?: FundingBreakdown;
      flagged_issues?: Array<{
        invoice_number: string;
        customer_name: string;
        outstanding_amount: string;
        reason: string;
      }>;
      excluded?: Array<{
        invoice_number: string;
        customer_name: string;
        reason: string;
      }>;
    };
    items: PlanItem[];
  } | null;
  revisions: Array<{
    id: string;
    from_version: number | null;
    to_version: number;
    trigger_type: string;
    reason: string;
    created_at: string;
  }>;
}

interface StrategyComparison {
  goal_id: string;
  additional_cash_required: string | null;
  strategies: Array<{
    strategy: string;
    distinct_customers: number;
    follow_up_count: number;
    total_requested: string;
    total_potentially_accelerated: string;
    remaining_funding_gap: string;
    promise_dependencies: number;
    issues_requiring_review: number;
  }>;
}

const STRATEGY_LABELS: Record<string, string> = {
  balanced: "Balanced",
  faster_collection: "Faster collection",
  fewer_customer_contacts: "Fewer customer contacts",
  protect_relationships: "Protect relationships",
};

const PURPOSE_LABELS: Record<string, string> = {
  employee_salaries: "Employee salaries",
  supplier_payment: "Supplier payment",
  rent: "Rent",
  raw_material: "Raw material purchase",
  tax_payment: "Tax payment",
  loan_instalment: "Loan instalment",
  emergency_expense: "Emergency expense",
  custom: "Custom goal",
};

const ACTION_LABELS: Record<string, string> = {
  follow_up_missed_promise: "Follow up on missed promise",
  confirm_promised_payment: "Confirm promised payment",
  request_partial_payment: "Request partial payment",
  schedule_follow_up: "Schedule follow-up",
  protect_expected_payment: "Check-in before due date",
  early_settlement_request: "Request early settlement",
};

function defaultDeadlineIso(): string {
  const d = new Date();
  d.setDate(d.getDate() + 14);
  return d.toISOString().slice(0, 10);
}

export function CollectionPlannerTab({ obligations }: { obligations: ObligationOption[] }) {
  const { canWrite, organization } = useAuth();
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();

  const [selectedGoalId, setSelectedGoalId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [selectedItemIds, setSelectedItemIds] = useState<Record<string, boolean>>({});
  const [editedAmounts, setEditedAmounts] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  // Create form state
  const [gName, setGName] = useState("");
  const [gPurpose, setGPurpose] = useState("employee_salaries");
  const [gAmount, setGAmount] = useState("");
  const [gDeadline, setGDeadline] = useState(defaultDeadlineIso());
  const [gCashSource, setGCashSource] = useState("organization");
  const [gCashOverride, setGCashOverride] = useState("");
  const [gReserved, setGReserved] = useState("0");
  const [gBuffer, setGBuffer] = useState("0");
  const [gLinkedObl, setGLinkedObl] = useState("");
  const [gStrategy, setGStrategy] = useState("balanced");
  const [gMaxContacts, setGMaxContacts] = useState("");
  const [gNotes, setGNotes] = useState("");
  const [searchParams, setSearchParams] = useSearchParams();

  useEffect(() => {
    const tgt = searchParams.get("target_amount");
    const dl = searchParams.get("deadline");
    const isNetGap = searchParams.get("is_net_gap") === "true";
    if (!tgt && !dl) return;
    if (tgt) setGAmount(tgt);
    if (dl) setGDeadline(dl);
    setGName(isNetGap ? "Cover upcoming cash shortage" : "Collection goal");
    setGPurpose("emergency_expense");
    if (isNetGap) {
      // Prevent double-subtracting opening cash / expected inflows from a net shortfall gap!
      setGCashSource("none");
      setGNotes("Pre-filled from projected net cash shortage (opening cash not subtracted twice).");
    }
    setShowCreate(true);
    const next = new URLSearchParams(searchParams);
    next.delete("target_amount");
    next.delete("deadline");
    next.delete("purpose");
    next.delete("is_net_gap");
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams]);

  const goalsQuery = useQuery({
    queryKey: ["planner-goals", orgId],
    queryFn: () => apiRequest<GoalDetail[]>("/api/v1/planner/goals"),
  });

  const goals = goalsQuery.data ?? [];
  const defaultGoal =
    goals.find(
      (g) => Number(g.current_plan?.snapshot.funding_breakdown?.additional_cash_required ?? 0) > 0,
    ) ??
    goals[0] ??
    null;
  const activeGoal = goals.find((g) => g.id === selectedGoalId) ?? defaultGoal;

  const compareQuery = useQuery({
    queryKey: ["planner-compare", orgId, activeGoal?.id],
    queryFn: () =>
      apiRequest<StrategyComparison>(`/api/v1/planner/goals/${activeGoal?.id}/compare`),
    enabled: Boolean(showCompare && activeGoal?.id),
  });

  const createGoalMutation = useMutation({
    mutationFn: () =>
      apiRequest<GoalDetail>("/api/v1/planner/goals", {
        method: "POST",
        body: JSON.stringify({
          name: gName.trim(),
          purpose: gPurpose,
          target_amount: gAmount,
          deadline: gDeadline,
          opening_cash_source: gCashSource,
          opening_cash_override: gCashSource === "custom" && gCashOverride ? gCashOverride : null,
          reserved_cash: gReserved || "0.00",
          minimum_cash_buffer: gBuffer || "0.00",
          linked_obligation_id: gLinkedObl || null,
          strategy: gStrategy,
          max_customer_contacts: gMaxContacts ? Number(gMaxContacts) : null,
          notes: gNotes.trim() || null,
        }),
      }),
    onSuccess: (created) => {
      setShowCreate(false);
      setErrMsg(null);
      setSelectedGoalId(created.id);
      setGName("");
      setGAmount("");
      setGNotes("");
      setGLinkedObl("");
      setFeedback(`Created collection goal "${created.name}" with an initial plan.`);
      queryClient.invalidateQueries({ queryKey: ["planner-goals", orgId] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not create goal."),
  });

  const replanMutation = useMutation({
    mutationFn: (vars: {
      goalId: string;
      strategy?: string;
      reason: string;
      excludeCustomerId?: string;
    }) =>
      apiRequest<GoalDetail>(`/api/v1/planner/goals/${vars.goalId}/replan`, {
        method: "POST",
        body: JSON.stringify({
          strategy: vars.strategy,
          reason: vars.reason,
          add_excluded_customer_id: vars.excludeCustomerId,
        }),
      }),
    onSuccess: (updated) => {
      setErrMsg(null);
      setSelectedItemIds({});
      setShowCompare(false);
      setFeedback(
        `Created revised plan v${updated.active_version} (${STRATEGY_LABELS[updated.strategy] ?? updated.strategy}).`,
      );
      queryClient.invalidateQueries({ queryKey: ["planner-goals", orgId] });
      queryClient.invalidateQueries({ queryKey: ["planner-compare", orgId, updated.id] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not replan goal."),
  });

  const approveMutation = useMutation({
    mutationFn: (vars: { goalId: string; itemIds: string[] }) =>
      apiRequest<{
        created_tasks: number;
        skipped_duplicates: number;
        invalidated_item_ids: string[];
      }>(`/api/v1/planner/goals/${vars.goalId}/approve`, {
        method: "POST",
        body: JSON.stringify({
          item_ids: vars.itemIds,
          adjusted_amounts: Object.fromEntries(
            vars.itemIds.filter((id) => editedAmounts[id]).map((id) => [id, editedAmounts[id]]),
          ),
        }),
      }),
    onSuccess: (res) => {
      setSelectedItemIds({});
      setErrMsg(null);
      setFeedback(
        `Approved follow-ups: ${res.created_tasks} task(s) scheduled, ${res.skipped_duplicates} already active${
          res.invalidated_item_ids.length > 0
            ? `, ${res.invalidated_item_ids.length} skipped because balance/status changed`
            : ""
        }.`,
      );
      queryClient.invalidateQueries({ queryKey: ["planner-goals", orgId] });
      queryClient.invalidateQueries({ queryKey: ["collections-tasks"] });
      queryClient.invalidateQueries({ queryKey: ["home-priorities", orgId] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Approval failed."),
  });

  const plan = activeGoal?.current_plan ?? null;
  const funding = plan?.snapshot.funding_breakdown;
  const items = plan?.items ?? [];
  const chosenIds = items
    .filter((i) => selectedItemIds[i.id] && i.status === "proposed")
    .map((i) => i.id);

  function handleSelectLinkedObl(oblId: string) {
    setGLinkedObl(oblId);
    const match = obligations.find((o) => o.id === oblId);
    if (match) {
      if (!gName.trim()) setGName(match.name);
      if (!gAmount.trim()) setGAmount(match.amount);
      if (match.due_date >= todayIsoDate()) setGDeadline(match.due_date);
    }
  }

  return (
    <div className="space-y-5">
      {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
      {errMsg && <ErrorBanner message={errMsg} />}

      <Card>
        <SectionHeader
          title="Collection Planner"
          description="Set a cash target and deadline to see which customers to follow up with first—without affecting your live ledger."
          actions={
            canWrite && (
              <Button variant="primary" size="md" onClick={() => setShowCreate(true)}>
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                New collection goal
              </Button>
            )
          }
        />
        {goals.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-t border-[#E2E8F0] px-5 py-3">
            {goals.map((g) => (
              <button
                key={g.id}
                type="button"
                onClick={() => {
                  setSelectedGoalId(g.id);
                  setSelectedItemIds({});
                  setShowCompare(false);
                }}
                className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                  activeGoal?.id === g.id
                    ? "border-[#2563EB] bg-[#EFF6FF] text-[#1D4ED8]"
                    : "border-[#E2E8F0] bg-white text-[#475569] hover:border-[#CBD5E1]"
                }`}
              >
                <Target className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{g.name}</span>
                <span className="tabular-nums text-[11px] opacity-80">
                  {formatINR(g.target_amount)}
                </span>
              </button>
            ))}
          </div>
        )}
      </Card>

      {goalsQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
      {goalsQuery.isError && (
        <ErrorBanner
          message="Could not load collection goals."
          onRetry={() => goalsQuery.refetch()}
        />
      )}

      {!goalsQuery.isLoading && !goalsQuery.isError && !activeGoal && (
        <EmptyState
          icon={<Target className="h-5 w-5" aria-hidden="true" />}
          title="No collection goals created yet"
          description="Need money for salaries, suppliers, rent, or GST before a specific date? Create a goal to get a recommended collection plan based on your open invoices."
          action={
            canWrite ? (
              <Button variant="primary" size="md" onClick={() => setShowCreate(true)}>
                Create your first goal
              </Button>
            ) : undefined
          }
        />
      )}

      {activeGoal && plan && (
        <>
          {/* Goal Summary Cards */}
          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label="Target amount"
              value={formatINR(activeGoal.target_amount)}
              meta={`Due ${formatShortDate(activeGoal.deadline)} · ${PURPOSE_LABELS[activeGoal.purpose] ?? activeGoal.purpose}`}
            />
            <KpiCard
              label="Available funds"
              value={
                funding?.eligible_opening_cash !== null &&
                funding?.eligible_opening_cash !== undefined
                  ? formatINR(funding.eligible_opening_cash)
                  : "Not set"
              }
              meta={
                funding?.opening_cash_status === "unknown"
                  ? "Set available cash to compute gap"
                  : `After ₹${Number(funding?.reserved_cash ?? 0).toLocaleString("en-IN")} reserved`
              }
            />
            <KpiCard
              label="Existing expected receipts"
              value={formatINR(funding?.existing_expected_receipts ?? "0")}
              tone="primary"
              meta="Estimate (not yet secured cash)"
            />
            <KpiCard
              label="Additional collections needed"
              value={
                funding?.additional_cash_required !== null &&
                funding?.additional_cash_required !== undefined
                  ? formatINR(funding.additional_cash_required)
                  : "Not set"
              }
              tone={
                funding?.additional_cash_required && Number(funding.additional_cash_required) > 0
                  ? "danger"
                  : "success"
              }
              meta={
                funding?.additional_cash_required && Number(funding.additional_cash_required) > 0
                  ? "Collection plan required"
                  : activeGoal.status === "projected_covered"
                    ? "Projected to be covered"
                    : activeGoal.status === "achieved"
                      ? "Fully funded"
                      : activeGoal.status.replace(/_/g, " ")
              }
            />
          </section>

          {/* Progress & Funding Breakdown */}
          <Card>
            <SectionHeader
              title={`${activeGoal.name} · Plan v${plan.version} (${STRATEGY_LABELS[plan.strategy] ?? plan.strategy})`}
              description={plan.snapshot.funding_breakdown?.note ?? ""}
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={activeGoal.status} />
                  <Button variant="secondary" onClick={() => setShowCompare((s) => !s)}>
                    <GitCompare className="h-3.5 w-3.5" aria-hidden="true" />
                    {showCompare ? "Hide comparison" : "Compare strategies"}
                  </Button>
                  {canWrite && (
                    <Button
                      variant="secondary"
                      disabled={replanMutation.isPending}
                      onClick={() =>
                        replanMutation.mutate({
                          goalId: activeGoal.id,
                          reason: "Manual refresh using latest invoices, payments, and promises.",
                        })
                      }
                    >
                      <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                      Replan
                    </Button>
                  )}
                </div>
              }
            />
            <div className="grid grid-cols-1 gap-4 border-t border-[#E2E8F0] p-5 text-xs md:grid-cols-3">
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
                <p className="font-semibold text-[#0F172A]">Verified progress</p>
                <p className="tabular-nums mt-1 text-lg font-bold text-[#16A34A]">
                  {formatINR(activeGoal.progress.verified_received)}
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B]">
                  Active promises: {formatINR(activeGoal.progress.active_promised)} (not counted as
                  received)
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
                <p className="font-semibold text-[#0F172A]">Plan coverage</p>
                <p className="tabular-nums mt-1 text-lg font-bold text-[#2563EB]">
                  {formatINR(plan.snapshot.total_requested)}
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B]">
                  {plan.snapshot.distinct_customers} customer(s) · Potentially accelerated:{" "}
                  {formatINR(plan.snapshot.total_potentially_accelerated)}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
                <p className="font-semibold text-[#0F172A]">Remaining shortage</p>
                <p
                  className={`tabular-nums mt-1 text-lg font-bold ${
                    Number(plan.snapshot.remaining_funding_gap) > 0
                      ? "text-[#DC2626]"
                      : "text-[#16A34A]"
                  }`}
                >
                  {formatINR(plan.snapshot.remaining_funding_gap)}
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B]">
                  {plan.snapshot.issues_requiring_review} invoice(s) paused due to open issues
                </p>
              </div>
            </div>
            <div className="border-t border-[#E2E8F0] bg-[#EFF6FF] px-5 py-2.5 text-[11px] text-[#1E3A8A]">
              <div className="flex items-start gap-2">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <p className="leading-relaxed">
                  If the selected customers pay the requested amounts by the planned dates, your
                  projected shortage could reduce by up to{" "}
                  <strong>{formatINR(plan.snapshot.total_potentially_accelerated)}</strong>.
                  Creating a plan never changes invoice balances or records payments.
                </p>
              </div>
            </div>
          </Card>

          {/* Side-by-Side Strategy Comparison */}
          {showCompare && (
            <Card>
              <SectionHeader
                title="Compare strategies"
                description="Choose the approach that best balances cash speed, contact count, and customer relationships."
              />
              {compareQuery.isLoading ? (
                <div className="p-5">
                  <SkeletonTable rows={4} cols={6} />
                </div>
              ) : compareQuery.data ? (
                <TableShell>
                  <table className="w-full min-w-[760px] text-left text-xs">
                    <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                      <tr>
                        <th className="px-4 py-2.5">Strategy</th>
                        <th className="px-4 py-2.5 text-right">Customers</th>
                        <th className="px-4 py-2.5 text-right">Follow-ups</th>
                        <th className="px-4 py-2.5 text-right">Total requested</th>
                        <th className="px-4 py-2.5 text-right">Potentially accelerated</th>
                        <th className="px-4 py-2.5 text-right">Remaining gap</th>
                        <th className="px-4 py-2.5 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {compareQuery.data.strategies.map((st) => (
                        <tr key={st.strategy} className="hover:bg-[#F8FAFC]">
                          <td className="px-4 py-2.5 font-semibold text-[#0F172A]">
                            {STRATEGY_LABELS[st.strategy] ?? st.strategy}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right">
                            {st.distinct_customers}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right">
                            {st.follow_up_count}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-medium">
                            {formatINR(st.total_requested)}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#2563EB]">
                            {formatINR(st.total_potentially_accelerated)}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#B91C1C]">
                            {formatINR(st.remaining_funding_gap)}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {activeGoal.strategy === st.strategy ? (
                              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#16A34A]">
                                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                                Active
                              </span>
                            ) : (
                              canWrite && (
                                <Button
                                  variant="secondary"
                                  disabled={replanMutation.isPending}
                                  onClick={() =>
                                    replanMutation.mutate({
                                      goalId: activeGoal.id,
                                      strategy: st.strategy,
                                      reason: `Switched strategy to ${STRATEGY_LABELS[st.strategy] ?? st.strategy}.`,
                                    })
                                  }
                                >
                                  Use plan
                                </Button>
                              )
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableShell>
              ) : null}
            </Card>
          )}

          {/* Recommended Actions Table */}
          <Card>
            <SectionHeader
              title="Recommended collection actions"
              description="Review amounts, exclude customers if needed, and approve selected items to schedule follow-up tasks."
              actions={
                canWrite && (
                  <Button
                    variant="primary"
                    size="md"
                    disabled={chosenIds.length === 0 || approveMutation.isPending}
                    onClick={() =>
                      approveMutation.mutate({ goalId: activeGoal.id, itemIds: chosenIds })
                    }
                  >
                    {approveMutation.isPending
                      ? "Approving…"
                      : `Approve selected (${chosenIds.length})`}
                  </Button>
                )
              }
            />
            {items.length === 0 ? (
              <div className="p-6 text-center text-xs text-[#64748B]">
                No eligible open invoices are available for this goal right now. Check flagged
                payment issues below or adjust excluded customers.
              </div>
            ) : (
              <TableShell>
                <table className="w-full min-w-[960px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="w-10 px-4 py-2.5">Sel.</th>
                      <th className="px-4 py-2.5">Customer &amp; invoice</th>
                      <th className="px-4 py-2.5 text-right">Outstanding</th>
                      <th className="px-4 py-2.5 text-right">Requested amount</th>
                      <th className="px-4 py-2.5">Suggested action &amp; reason</th>
                      <th className="px-4 py-2.5">Date</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5 text-right">Manage</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {items.map((it) => (
                      <tr key={it.id} className="align-top hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <input
                            type="checkbox"
                            aria-label={`Select ${it.invoice_number}`}
                            disabled={it.status !== "proposed"}
                            checked={Boolean(selectedItemIds[it.id])}
                            onChange={(e) =>
                              setSelectedItemIds((prev) => ({
                                ...prev,
                                [it.id]: e.target.checked,
                              }))
                            }
                            className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                          />
                        </td>
                        <td className="px-4 py-3">
                          <Link
                            to={`/customers`}
                            className="font-semibold text-[#0F172A] hover:text-[#2563EB]"
                          >
                            {it.customer_name}
                          </Link>
                          <p className="font-mono text-[11px] text-[#64748B]">
                            {it.invoice_number}
                          </p>
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                          {formatINR(it.outstanding_at_plan)}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <Input
                            aria-label={`Requested amount for ${it.invoice_number}`}
                            type="number"
                            disabled={it.status !== "proposed"}
                            className="ml-auto w-28 text-right"
                            value={editedAmounts[it.id] ?? it.requested_amount}
                            onChange={(e) =>
                              setEditedAmounts((prev) => ({ ...prev, [it.id]: e.target.value }))
                            }
                          />
                        </td>
                        <td className="max-w-xs px-4 py-3">
                          <p className="font-semibold text-[#0F172A]">
                            {ACTION_LABELS[it.action_type] ?? it.action_type.replace(/_/g, " ")}
                          </p>
                          <p className="mt-0.5 text-[11px] text-[#475569]">{it.reason_text}</p>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-[#64748B]">
                          {formatShortDate(it.recommended_date)}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge
                            status={
                              it.status === "approved"
                                ? "confirmed"
                                : it.status === "invalidated"
                                  ? "failed"
                                  : "pending"
                            }
                            label={
                              it.status === "approved"
                                ? "Scheduled"
                                : it.status === "invalidated"
                                  ? "Needs replan"
                                  : "Proposed"
                            }
                          />
                        </td>
                        <td className="px-4 py-3 text-right">
                          {canWrite && it.status === "proposed" && (
                            <button
                              type="button"
                              onClick={() =>
                                replanMutation.mutate({
                                  goalId: activeGoal.id,
                                  reason: `Excluded ${it.customer_name} from this goal plan.`,
                                  excludeCustomerId: it.customer_id,
                                })
                              }
                              className="text-[11px] font-medium text-[#64748B] hover:text-[#DC2626]"
                            >
                              Exclude
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </Card>

          {/* Flagged Payment Issues */}
          {(plan.snapshot.flagged_issues?.length ?? 0) > 0 && (
            <InsightPanel tone="warning" title="Invoices skipped due to open payment issues">
              <p className="mb-1.5">
                Routine payment requests are paused on disputed bills. Resolve these issues first:
              </p>
              <ul className="list-disc space-y-0.5 pl-4">
                {plan.snapshot.flagged_issues?.slice(0, 5).map((fi) => (
                  <li key={fi.invoice_number}>
                    <strong>{fi.customer_name}</strong> ({fi.invoice_number},{" "}
                    {formatINR(fi.outstanding_amount)}): {fi.reason}
                  </li>
                ))}
              </ul>
            </InsightPanel>
          )}

          {/* Plan Revision History */}
          {activeGoal.revisions.length > 0 && (
            <Card>
              <SectionHeader
                title="Plan change history"
                description="Audit trail of every plan generation and revision."
              />
              <ul className="divide-y divide-[#E2E8F0] px-5 py-1 text-xs">
                {activeGoal.revisions.map((rev) => (
                  <li
                    key={rev.id}
                    className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                  >
                    <span className="inline-flex items-center gap-2 text-[#0F172A]">
                      <History className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                      <strong>
                        {rev.from_version
                          ? `v${rev.from_version} → v${rev.to_version}`
                          : `v${rev.to_version}`}
                      </strong>
                      <span className="text-[#475569]">{rev.reason}</span>
                    </span>
                    <span className="text-[11px] text-[#64748B]">
                      {formatShortDate(rev.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}

      {/* Create Goal Modal */}
      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Create collection goal"
        maxWidth="max-w-lg"
      >
        <div className="space-y-3 text-xs">
          <Field label="Goal name" htmlFor="pg-name" required>
            <Input
              id="pg-name"
              value={gName}
              onChange={(e) => setGName(e.target.value)}
              placeholder="e.g. Monthly Staff Payroll"
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Purpose" htmlFor="pg-purpose">
              <Select
                id="pg-purpose"
                value={gPurpose}
                onChange={(e) => setGPurpose(e.target.value)}
              >
                {Object.entries(PURPOSE_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Strategy" htmlFor="pg-strat">
              <Select
                id="pg-strat"
                value={gStrategy}
                onChange={(e) => setGStrategy(e.target.value)}
              >
                {Object.entries(STRATEGY_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field
            label="Link to an existing upcoming expense (prevents double-counting)"
            htmlFor="pg-obl"
          >
            <Select
              id="pg-obl"
              value={gLinkedObl}
              onChange={(e) => handleSelectLinkedObl(e.target.value)}
            >
              <option value="">None (treat as a new target)</option>
              {obligations.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name} — {formatINR(o.amount)} (due {formatShortDate(o.due_date)})
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Required amount (INR)" htmlFor="pg-amt" required>
              <Input
                id="pg-amt"
                type="number"
                min="1"
                value={gAmount}
                onChange={(e) => setGAmount(e.target.value)}
                placeholder="500000"
              />
            </Field>
            <Field label="Deadline" htmlFor="pg-due" required>
              <Input
                id="pg-due"
                type="date"
                min={todayIsoDate()}
                value={gDeadline}
                onChange={(e) => setGDeadline(e.target.value)}
              />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Available cash source" htmlFor="pg-src">
              <Select
                id="pg-src"
                value={gCashSource}
                onChange={(e) => setGCashSource(e.target.value)}
              >
                <option value="organization">Workspace recorded balance</option>
                <option value="custom">Enter custom balance</option>
                <option value="none">Leave unknown</option>
              </Select>
            </Field>
            {gCashSource === "custom" ? (
              <Field label="Custom cash today (INR)" htmlFor="pg-cash-ov">
                <Input
                  id="pg-cash-ov"
                  type="number"
                  min="0"
                  value={gCashOverride}
                  onChange={(e) => setGCashOverride(e.target.value)}
                  placeholder="200000"
                />
              </Field>
            ) : (
              <Field label="Max customers to contact" htmlFor="pg-maxc">
                <Input
                  id="pg-maxc"
                  type="number"
                  min="1"
                  max="100"
                  value={gMaxContacts}
                  onChange={(e) => setGMaxContacts(e.target.value)}
                  placeholder="Optional"
                />
              </Field>
            )}
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Reserved cash (INR)" htmlFor="pg-res">
              <Input
                id="pg-res"
                type="number"
                min="0"
                value={gReserved}
                onChange={(e) => setGReserved(e.target.value)}
              />
            </Field>
            <Field label="Minimum cash buffer (INR)" htmlFor="pg-buf">
              <Input
                id="pg-buf"
                type="number"
                min="0"
                value={gBuffer}
                onChange={(e) => setGBuffer(e.target.value)}
              />
            </Field>
          </div>
          <Field label="Notes (optional)" htmlFor="pg-notes">
            <Textarea
              id="pg-notes"
              rows={2}
              value={gNotes}
              onChange={(e) => setGNotes(e.target.value)}
              placeholder="Any context for your finance team…"
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={
                gName.trim().length < 2 ||
                !gAmount ||
                Number(gAmount) <= 0 ||
                createGoalMutation.isPending
              }
              onClick={() => createGoalMutation.mutate()}
            >
              {createGoalMutation.isPending ? "Generating plan…" : "Create & generate plan"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
