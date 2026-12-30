import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  FlaskConical,
  LifeBuoy,
  Plus,
  ShieldCheck,
  Trash2,
  Wallet,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useSearchParams } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { z } from "zod";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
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
  Tabs,
  ToastBanner,
} from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { CollectionPlannerTab } from "@/features/planner/CollectionPlannerTab";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

interface ForecastResponse {
  forecast_version?: string;
  as_of_date: string;
  scenario: string;
  horizon_weeks: number;
  precision?: "daily" | "weekly";
  same_day_ordering?: string;
  opening_cash?: string | null;
  opening_cash_status?: "provided" | "unknown";
  disclaimer: string;
  assumptions?: string[];
  in_horizon_probability?: number;
  eventual_recovery_probability?: number | null;
  eventual_recovery_note?: string;
  invoices_promise_adjusted?: number;
  invoices_disputed_delayed?: number;
  dispute_impact?: {
    affected_invoices_count: number;
    under_dispute_amount: string;
    eligible_undisputed_amount: string;
    pending_resolution_unknown_amount: string;
    note: string;
  };
  total_outstanding_receivables: string;
  total_expected_inflow: string;
  beyond_horizon_inflow: string;
  total_upcoming_obligations: string;
  net_cash_movement?: string;
  projected_closing_balance?: string | null;
  closing_shortfall_amount?: string | null;
  minimum_projected_balance?: string | null;
  minimum_balance_date?: string | null;
  peak_shortfall_date?: string | null;
  peak_shortfall_amount?: string | null;
  first_shortfall_date?: string | null;
  recommended_collection_deadline?: string | null;
  prediction_init_needed?: boolean;
  intraweek_shortfall_detected?: boolean;
  projected_net_position: string;
  invoices_using_ml_model: number;
  invoices_using_historical_baseline: number;
  no_double_counting_verified: boolean;
  weekly_forecast: Array<{
    week: number;
    label: string;
    expected_inflow: string;
    obligations: string;
    net_cash: string;
    cumulative_net_cash: string;
    closing_balance?: string | null;
    shortfall_amount?: string | null;
    negative_movement?: boolean;
    is_shortfall?: boolean;
  }>;
  liquidity_warnings: Array<{ week: number; message: string }>;
  movement_warnings?: Array<{ week: number; message: string }>;
}

interface ObligationItem {
  id: string;
  name: string;
  category: string;
  amount: string;
  due_date: string;
  recurrence: string;
  status: string;
}

interface RescueAction {
  rank: number;
  action_key: string;
  action_type: string;
  invoice_id: string;
  invoice_number: string;
  customer_id: string;
  customer_name: string;
  due_date: string;
  days_past_due: number;
  outstanding_amount: string;
  target_amount: string;
  priority_score: number;
  effort_level: number;
  customer_reliability: number;
  reliability_confidence: string;
  late_probability: number | null;
  has_active_dispute: boolean;
  requires_approval: boolean;
  rationale: string;
  uncertainty_note: string;
}

interface RescuePlanResponse {
  planner_version: string;
  as_of_date: string;
  horizon_weeks: number;
  precision?: "daily" | "weekly";
  same_day_ordering?: string;
  opening_cash: string | null;
  opening_cash_status?: "provided" | "unknown";
  minimum_projected_balance: string | null;
  minimum_balance_date: string;
  first_shortfall_date?: string | null;
  peak_shortfall_amount: string | null;
  closing_shortfall_amount?: string | null;
  net_cash_movement?: string;
  projected_closing_balance?: string | null;
  shortfalls: Array<{
    week: number;
    label: string;
    deadline_date: string;
    projected_balance: string;
    shortfall_amount: string;
    obligations_due: string;
    intraweek_only?: boolean;
  }>;
  base_expected_inflow: string;
  total_upcoming_obligations: string;
  targeted_action_exposure: string;
  assumed_incremental_receipts: string;
  remaining_projected_shortfall: string | null;
  double_counting_note: string;
  recommended_actions: RescueAction[];
  excluded_actions: Array<{
    invoice_id: string;
    invoice_number: string;
    customer_name: string;
    reason: string;
  }>;
}

interface TwinSimulateResponse {
  simulator_version: string;
  scenario_name: string;
  hypothetical_only: boolean;
  ledger_modified: boolean;
  opening_cash: string;
  horizon_weeks: number;
  collection_capacity_pct: number;
  baseline_ending_balance: string;
  simulated_ending_balance: string;
  balance_difference: string;
  minimum_projected_balance: string;
  shortfall_dates: string[];
  beyond_horizon_inflow: string;
  weekly_comparison: Array<{
    week: number;
    label: string;
    week_end: string;
    baseline_balance: string;
    simulated_balance: string;
    delta_balance: string;
    simulated_inflow: string;
    simulated_outflow: string;
  }>;
  saved: boolean;
  scenario_id?: string;
}

interface SavedScenarioItem {
  id: string;
  as_of_date: string;
  horizon_weeks: number;
  scenario_name?: string;
  opening_cash?: string;
  baseline_ending_balance?: string;
  simulated_ending_balance?: string;
  balance_difference?: string;
  minimum_projected_balance?: string;
  shortfall_count?: number;
  collection_capacity_pct?: number;
}

const obligationSchema = z.object({
  name: z.string().min(2, "Enter obligation name."),
  category: z.enum(["salaries", "supplier", "rent", "electricity", "loan_emi", "other"]),
  amount: z.string().min(1, "Enter amount."),
  due_date: z.string().min(10, "Select due date."),
  recurrence: z.enum(["one_time", "monthly", "quarterly"]),
});

type ObligationFormValues = z.infer<typeof obligationSchema>;

export function CashIQPage() {
  const { canWrite, organization } = useAuth();
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const initializedForOrg = useRef<string | null>(null);
  const [activeTab, setActiveTab] = useState<"forecast" | "planner" | "rescue" | "twin">(() => {
    const t = searchParams.get("tab");
    if (t === "planner" || t === "rescue" || t === "twin") return t;
    return "forecast";
  });

  useEffect(() => {
    const t = searchParams.get("tab");
    if (t === "planner" || t === "rescue" || t === "twin" || t === "forecast") {
      setActiveTab(t);
    }
  }, [searchParams]);
  const [scenario, setScenario] = useState<"conservative" | "expected" | "optimistic">("expected");
  const [horizonWeeks, setHorizonWeeks] = useState<4 | 8 | 12>(12);
  const [chartView, setChartView] = useState<"bars" | "cumulative">("bars");
  const [showCreate, setShowCreate] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ObligationItem | null>(null);
  const [formErr, setFormErr] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  // Cash Rescue Planner state (seeded honestly from org.available_cash when recorded)
  const [openingCash, setOpeningCash] = useState(() => organization?.available_cash ?? "");
  const [selectedKeys, setSelectedKeys] = useState<Record<string, boolean>>({});
  const [editedTargets, setEditedTargets] = useState<Record<string, string>>({});

  // What-If Digital Twin state
  const [twinName, setTwinName] = useState("Major Buyer Delay +21d");
  const [twinOpening, setTwinOpening] = useState(() => organization?.available_cash ?? "");

  useEffect(() => {
    setOpeningCash(organization?.available_cash ?? "");
    setTwinOpening(organization?.available_cash ?? "");
  }, [organization?.id, organization?.available_cash]);
  const [twinCapacity, setTwinCapacity] = useState(85);
  const [twinInvoiceId, setTwinInvoiceId] = useState("");
  const [twinDelayShift, setTwinDelayShift] = useState("21");
  const [twinOverrideAmt, setTwinOverrideAmt] = useState("");
  const [twinExtraName, setTwinExtraName] = useState("");
  const [twinExtraAmt, setTwinExtraAmt] = useState("");
  const [twinExtraDate, setTwinExtraDate] = useState(todayIsoDate());
  const [twinSave, setTwinSave] = useState(false);
  const [twinErr, setTwinErr] = useState<string | null>(null);

  const forecastQuery = useQuery({
    queryKey: ["cashiq-forecast", orgId, scenario, horizonWeeks],
    queryFn: () =>
      apiRequest<ForecastResponse>(
        `/api/v1/cashiq/forecast?horizon_weeks=${horizonWeeks}&scenario=${scenario}`,
      ),
  });

  const obligationsQuery = useQuery({
    queryKey: ["cashiq-obligations", orgId],
    queryFn: () => apiRequest<ObligationItem[]>("/api/v1/cashiq/obligations"),
  });

  const rescueQuery = useQuery({
    queryKey: ["cashiq-rescue", orgId, openingCash, horizonWeeks],
    queryFn: () => {
      const openingParam =
        openingCash.trim() !== "" ? `&opening_cash=${encodeURIComponent(openingCash)}` : "";
      return apiRequest<RescuePlanResponse>(
        `/api/v1/cashiq/rescue-plan?horizon_weeks=${horizonWeeks}${openingParam}`,
      );
    },
    enabled: activeTab === "rescue",
  });

  const openInvoicesQuery = useQuery({
    queryKey: ["twin-open-invoices"],
    queryFn: () => apiRequest<PaginatedResponse<InvoiceItem>>("/api/v1/invoices?limit=50"),
    enabled: activeTab === "twin",
  });

  const savedScenariosQuery = useQuery({
    queryKey: ["cashiq-scenarios"],
    queryFn: () => apiRequest<SavedScenarioItem[]>("/api/v1/cashiq/scenarios"),
    enabled: activeTab === "twin",
  });

  const form = useForm<ObligationFormValues>({
    resolver: zodResolver(obligationSchema),
    defaultValues: {
      name: "",
      category: "salaries",
      amount: "",
      due_date: todayIsoDate(),
      recurrence: "monthly",
    },
  });

  const createMutation = useMutation({
    mutationFn: (values: ObligationFormValues) =>
      apiRequest<ObligationItem>("/api/v1/cashiq/obligations", {
        method: "POST",
        body: JSON.stringify(values),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["cashiq-obligations"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-forecast"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-rescue"] });
      setShowCreate(false);
      setFormErr(null);
      form.reset();
    },
    onError: (err) => setFormErr(err instanceof Error ? err.message : "Failed to save obligation."),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) =>
      apiRequest<void>(`/api/v1/cashiq/obligations/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setDeleteTarget(null);
      queryClient.invalidateQueries({ queryKey: ["cashiq-obligations"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-forecast"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-rescue"] });
    },
  });

  const approveRescueMutation = useMutation({
    mutationFn: (actions: RescueAction[]) =>
      apiRequest<{ created_count: number; skipped_duplicates: number }>(
        "/api/v1/cashiq/rescue-plan/approve",
        {
          method: "POST",
          body: JSON.stringify({
            actions: actions.map((a) => ({
              customer_id: a.customer_id,
              invoice_id: a.invoice_id,
              action_type: a.action_type,
              title: `${a.action_type.replace(/_/g, " ")} — ${a.invoice_number}`,
              target_amount: editedTargets[a.action_key] ?? a.target_amount,
              rationale: a.rationale,
            })),
          }),
        },
      ),
    onSuccess: (res) => {
      setFeedback(
        `Created ${res.created_count} approved collection task(s) (${res.skipped_duplicates} duplicate(s) skipped).`,
      );
      setSelectedKeys({});
      queryClient.invalidateQueries({ queryKey: ["cashiq-rescue"] });
      queryClient.invalidateQueries({ queryKey: ["collections-tasks"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
      queryClient.invalidateQueries({ queryKey: ["action-centre"] });
    },
    onError: (err) =>
      setFeedback(err instanceof Error ? `Error: ${err.message}` : "Failed to approve actions."),
  });

  const simulateMutation = useMutation({
    mutationFn: () => {
      const overrides =
        twinInvoiceId && (twinDelayShift || twinOverrideAmt)
          ? [
              {
                invoice_id: twinInvoiceId,
                delay_shift_days: twinDelayShift ? Number(twinDelayShift) : undefined,
                override_amount: twinOverrideAmt || undefined,
              },
            ]
          : [];
      const extraObs =
        twinExtraName.trim() && Number(twinExtraAmt) > 0
          ? [{ name: twinExtraName.trim(), amount: twinExtraAmt, due_date: twinExtraDate }]
          : [];
      return apiRequest<TwinSimulateResponse>("/api/v1/cashiq/simulate", {
        method: "POST",
        body: JSON.stringify({
          scenario_name: twinName.trim() || "Custom Scenario",
          opening_cash: twinOpening.trim() !== "" ? twinOpening : null,
          horizon_weeks: horizonWeeks,
          collection_capacity_pct: twinCapacity,
          invoice_overrides: overrides,
          extra_obligations: extraObs,
          save_scenario: twinSave,
        }),
      });
    },
    onSuccess: (res) => {
      setTwinErr(null);
      if (res.saved) {
        setFeedback(`Saved hypothetical scenario "${res.scenario_name}" (ledger unchanged).`);
        queryClient.invalidateQueries({ queryKey: ["cashiq-scenarios"] });
      }
    },
    onError: (err) => setTwinErr(err instanceof Error ? err.message : "Simulation failed."),
  });

  const data = forecastQuery.data;

  // Automatically initialize payment estimates once per org without visiting Payment Risk
  useEffect(() => {
    if (!data?.prediction_init_needed || orgId === "none" || initializedForOrg.current === orgId) {
      return;
    }
    initializedForOrg.current = orgId;
    apiRequest<{ scored_count?: number }>("/api/v1/predictiq/initialize", { method: "POST" })
      .then((res) => {
        if ((res.scored_count ?? 0) > 0) {
          queryClient.invalidateQueries({ queryKey: ["cashiq-forecast", orgId] });
          queryClient.invalidateQueries({ queryKey: ["predictiq-risk"] });
        }
      })
      .catch(() => {
        // Honest fallback: historical averages remain displayed
      });
  }, [data?.prediction_init_needed, orgId, queryClient]);

  const formatAxisINR = (v: number): string => {
    const abs = Math.abs(v);
    const sign = v < 0 ? "-" : "";
    if (abs >= 100_000) {
      const lakhs = abs / 100_000;
      return `${sign}₹${lakhs % 1 === 0 ? lakhs.toFixed(0) : lakhs.toFixed(1)}L`;
    }
    if (abs >= 1_000) return `${sign}₹${Math.round(abs / 1_000)}k`;
    return `${sign}₹${Math.round(abs)}`;
  };
  const obligations = obligationsQuery.data ?? [];
  const rescue = rescueQuery.data;
  const simResult = simulateMutation.data;

  const chartData = (data?.weekly_forecast ?? []).map((w) => ({
    label: w.label,
    inflow: Number(w.expected_inflow),
    obligations: Number(w.obligations),
    cumulative: Number(w.cumulative_net_cash),
  }));

  const selectedActions = (rescue?.recommended_actions ?? []).filter(
    (a) => selectedKeys[a.action_key],
  );

  const openInvoices = (openInvoicesQuery.data?.items ?? []).filter(
    (inv) => Number(inv.outstanding_amount) > 0,
  );

  return (
    <WorkspaceLayout
      title="Cash Flow"
      subtitle="Expected collections, upcoming expenses, shortfall planning, and safe what-if analysis"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Cash Flow" }]}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {activeTab === "forecast" && (
            <div className="inline-flex rounded-md border border-[#E2E8F0] bg-white p-0.5 text-xs">
              {(["conservative", "expected", "optimistic"] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => setScenario(s)}
                  className={`rounded px-2.5 py-1 font-medium capitalize transition-colors ${
                    scenario === s
                      ? "bg-[#2563EB] text-white"
                      : "text-[#64748B] hover:text-[#0F172A]"
                  }`}
                >
                  {s === "expected" ? "Base" : s}
                </button>
              ))}
            </div>
          )}
          <div className="w-28 shrink-0">
            <Select
              aria-label="Forecast horizon"
              value={String(horizonWeeks)}
              onChange={(e) => setHorizonWeeks(Number(e.target.value) as 4 | 8 | 12)}
              className="py-1.5 text-xs"
            >
              <option value="4">4 weeks</option>
              <option value="8">8 weeks</option>
              <option value="12">12 weeks</option>
            </Select>
          </div>
          {canWrite && (
            <Button
              variant="primary"
              size="md"
              onClick={() => {
                setShowCreate(true);
                setFormErr(null);
              }}
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              Add expense
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}

        <Tabs
          ariaLabel="Cash flow tools"
          value={activeTab}
          onChange={setActiveTab}
          tabs={[
            { id: "forecast", label: "Forecast & expenses", count: obligations.length },
            { id: "planner", label: "Collection Planner" },
            {
              id: "rescue",
              label: "Manage cash shortfall",
              count: rescue?.shortfalls.length || undefined,
            },
            { id: "twin", label: "What-if analysis" },
          ]}
        />

        {activeTab === "planner" && <CollectionPlannerTab obligations={obligations} />}

        {/* ===== TAB 1: FORECAST ===== */}
        {activeTab === "forecast" && (
          <>
            {forecastQuery.isLoading && <SkeletonTable rows={5} cols={4} />}
            {forecastQuery.isError && (
              <ErrorBanner
                message="Could not load cash flow forecast."
                onRetry={() => forecastQuery.refetch()}
              />
            )}

            {data && (
              <>
                <details className="rounded-lg border border-[#BFDBFE] bg-[#EFF6FF] px-4 py-3 text-xs text-[#1E3A8A]">
                  <summary className="cursor-pointer font-semibold">
                    How this estimate works
                  </summary>
                  <p className="mt-2">
                    We estimate when customers may pay using payment history, open invoices and
                    confirmed payment promises. Actual payment dates may differ.
                  </p>
                  <p className="mt-1.5 text-[11px]">
                    Currently using {data.invoices_using_ml_model} payment-history estimate(s),{" "}
                    {data.invoices_using_historical_baseline} past-average fallback(s),{" "}
                    {data.invoices_promise_adjusted ?? 0} confirmed promise adjustment(s), and{" "}
                    {data.invoices_disputed_delayed ?? 0} delayed due to open payment issues.
                  </p>
                </details>

                <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <KpiCard
                    label="Available cash today"
                    value={
                      data.opening_cash_status === "provided" && data.opening_cash !== null
                        ? formatINR(data.opening_cash)
                        : "Not set"
                    }
                    meta={
                      data.opening_cash_status === "provided"
                        ? "Recorded balance for planning"
                        : "Enter opening cash in shortfall planner"
                    }
                  />
                  <KpiCard
                    label={`Expected collections (${horizonWeeks}w)`}
                    value={formatINR(data.total_expected_inflow)}
                    tone="primary"
                    meta={
                      data.dispute_impact && data.dispute_impact.affected_invoices_count > 0 ? (
                        <span>
                          Est. · includes {formatINR(data.dispute_impact.under_dispute_amount)}{" "}
                          under review
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1">
                          <CheckCircle2
                            className={`h-3.5 w-3.5 ${
                              data.no_double_counting_verified ? "text-[#047857]" : "text-[#B91C1C]"
                            }`}
                            aria-hidden="true"
                          />
                          {data.no_double_counting_verified
                            ? "Estimate · no double counting"
                            : "Check conservation"}
                        </span>
                      )
                    }
                  />
                  <KpiCard
                    label="Upcoming expenses"
                    value={formatINR(data.total_upcoming_obligations)}
                    meta={`${obligations.length} recorded items · Net movement ${formatINR(data.net_cash_movement ?? "0")}`}
                  />
                  <KpiCard
                    label="Expected closing balance"
                    value={
                      data.opening_cash_status === "provided" &&
                      data.projected_closing_balance !== null &&
                      data.projected_closing_balance !== undefined
                        ? formatINR(data.projected_closing_balance)
                        : "Not set"
                    }
                    tone={
                      data.projected_closing_balance !== null &&
                      data.projected_closing_balance !== undefined &&
                      Number(data.projected_closing_balance) < 0
                        ? "danger"
                        : "success"
                    }
                    meta={
                      data.peak_shortfall_amount && Number(data.peak_shortfall_amount) > 0
                        ? `Peak shortage: ${formatINR(data.peak_shortfall_amount)}${
                            data.peak_shortfall_date || data.minimum_balance_date
                              ? ` (${formatShortDate(data.peak_shortfall_date ?? data.minimum_balance_date)})`
                              : ""
                          }`
                        : `Beyond ${horizonWeeks}w: ${formatINR(data.beyond_horizon_inflow)}`
                    }
                  />
                </section>

                {data.liquidity_warnings.length > 0 && (
                  <InsightPanel tone="warning" title="You may run short of cash">
                    <ul className="list-disc space-y-0.5 pl-4">
                      {data.liquidity_warnings.slice(0, 4).map((w) => (
                        <li key={w.week}>{w.message}</li>
                      ))}
                    </ul>
                    <button
                      type="button"
                      onClick={() => setActiveTab("rescue")}
                      className="mt-2 inline-flex items-center gap-1 font-semibold underline"
                    >
                      Open Manage cash shortfall →
                    </button>
                  </InsightPanel>
                )}

                {data.liquidity_warnings.length === 0 &&
                  (data.movement_warnings ?? []).length > 0 && (
                    <InsightPanel
                      tone="info"
                      title="Weeks where expenses exceed collections (balance stays positive)"
                    >
                      <ul className="list-disc space-y-0.5 pl-4">
                        {(data.movement_warnings ?? []).slice(0, 3).map((w) => (
                          <li key={w.week}>{w.message}</li>
                        ))}
                      </ul>
                    </InsightPanel>
                  )}

                {data.dispute_impact && data.dispute_impact.affected_invoices_count > 0 && (
                  <InsightPanel
                    tone="warning"
                    title="Open payment issues affecting forecast timing"
                  >
                    {data.dispute_impact.affected_invoices_count} invoice(s) delayed conservatively:{" "}
                    <strong>{formatINR(data.dispute_impact.under_dispute_amount)}</strong> under
                    dispute,{" "}
                    <strong>{formatINR(data.dispute_impact.eligible_undisputed_amount)}</strong>{" "}
                    eligible undisputed
                    {Number(data.dispute_impact.pending_resolution_unknown_amount) > 0
                      ? `, ${formatINR(data.dispute_impact.pending_resolution_unknown_amount)} awaiting amount review`
                      : ""}
                    . {data.dispute_impact.note}
                  </InsightPanel>
                )}

                <Card>
                  <SectionHeader
                    title={`${horizonWeeks}-Week Cash-Flow Forecast (INR)`}
                    description="Weekly receipts, scheduled obligations, and cumulative net cash."
                    actions={
                      <div className="inline-flex rounded-md border border-[#E2E8F0] bg-white p-0.5 text-xs">
                        <button
                          type="button"
                          onClick={() => setChartView("bars")}
                          className={`rounded px-2.5 py-1 font-medium ${
                            chartView === "bars" ? "bg-[#EFF6FF] text-[#2563EB]" : "text-[#64748B]"
                          }`}
                        >
                          Inflows vs. Outflows
                        </button>
                        <button
                          type="button"
                          onClick={() => setChartView("cumulative")}
                          className={`rounded px-2.5 py-1 font-medium ${
                            chartView === "cumulative"
                              ? "bg-[#EFF6FF] text-[#2563EB]"
                              : "text-[#64748B]"
                          }`}
                        >
                          Cumulative Net
                        </button>
                      </div>
                    }
                  />
                  <div className="p-5">
                    <div className="h-72 w-full" aria-label="Cash flow forecast chart">
                      <ResponsiveContainer width="100%" height="100%">
                        {chartView === "bars" ? (
                          <BarChart data={chartData}>
                            <CartesianGrid
                              strokeDasharray="3 3"
                              stroke="#E2E8F0"
                              vertical={false}
                            />
                            <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                            <YAxis
                              tick={{ fontSize: 11, fill: "#64748B" }}
                              tickFormatter={formatAxisINR}
                            />
                            <Tooltip formatter={(val: number) => formatINR(val)} />
                            <Legend wrapperStyle={{ fontSize: 12 }} />
                            <Bar
                              dataKey="inflow"
                              name="Expected Inflows"
                              fill="#2563EB"
                              radius={[3, 3, 0, 0]}
                            />
                            <Bar
                              dataKey="obligations"
                              name="Obligations"
                              fill="#0F172A"
                              radius={[3, 3, 0, 0]}
                            />
                          </BarChart>
                        ) : (
                          <LineChart data={chartData}>
                            <CartesianGrid
                              strokeDasharray="3 3"
                              stroke="#E2E8F0"
                              vertical={false}
                            />
                            <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                            <YAxis
                              tick={{ fontSize: 11, fill: "#64748B" }}
                              tickFormatter={formatAxisINR}
                            />
                            <Tooltip formatter={(val: number) => formatINR(val)} />
                            <Line
                              type="monotone"
                              dataKey="cumulative"
                              name="Cumulative Net Cash"
                              stroke="#2563EB"
                              strokeWidth={2}
                              dot={{ r: 3 }}
                            />
                          </LineChart>
                        )}
                      </ResponsiveContainer>
                    </div>
                  </div>
                </Card>

                <TableShell>
                  <table className="w-full min-w-[680px] text-left text-xs">
                    <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                      <tr>
                        <th className="px-4 py-3">Week</th>
                        <th className="px-4 py-3 text-right">Expected Inflow</th>
                        <th className="px-4 py-3 text-right">Obligations</th>
                        <th className="px-4 py-3 text-right">Net Cash</th>
                        <th className="px-4 py-3 text-right">Cumulative Net</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {data.weekly_forecast.map((w) => (
                        <tr key={w.week} className="hover:bg-[#F8FAFC]">
                          <td className="px-4 py-2.5 font-medium text-[#0F172A]">{w.label}</td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#2563EB]">
                            {formatINR(w.expected_inflow)}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#475569]">
                            {formatINR(w.obligations)}
                          </td>
                          <td
                            className={`tabular-nums px-4 py-2.5 text-right font-semibold ${
                              Number(w.net_cash) < 0 ? "text-[#DC2626]" : "text-[#0F172A]"
                            }`}
                          >
                            {formatINR(w.net_cash)}
                          </td>
                          <td
                            className={`tabular-nums px-4 py-2.5 text-right font-semibold ${
                              Number(w.cumulative_net_cash) < 0
                                ? "text-[#DC2626]"
                                : "text-[#16A34A]"
                            }`}
                          >
                            {formatINR(w.cumulative_net_cash)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableShell>
              </>
            )}

            <section>
              <h2 className="mb-3 font-heading text-sm font-semibold text-[#0F172A]">
                Upcoming expenses
              </h2>
              {obligations.length === 0 ? (
                <EmptyState
                  icon={<Wallet className="h-5 w-5" aria-hidden="true" />}
                  title="No upcoming expenses added"
                  description="Add salaries, supplier payables, factory rent, electricity bills, or loan EMIs to reveal projected liquidity gaps."
                />
              ) : (
                <TableShell>
                  <table className="w-full min-w-[640px] text-left text-xs">
                    <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                      <tr>
                        <th className="px-4 py-3">Obligation</th>
                        <th className="px-4 py-3">Category</th>
                        <th className="px-4 py-3">Due Date</th>
                        <th className="px-4 py-3">Recurrence</th>
                        <th className="px-4 py-3 text-right">Amount</th>
                        <th className="px-4 py-3 text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {obligations.map((obl) => (
                        <tr key={obl.id} className="hover:bg-[#F8FAFC]">
                          <td className="px-4 py-3 font-medium text-[#0F172A]">{obl.name}</td>
                          <td className="px-4 py-3 text-[#64748B] capitalize">
                            {obl.category.replace(/_/g, " ")}
                          </td>
                          <td className="px-4 py-3 text-[#64748B]">
                            {formatShortDate(obl.due_date)}
                          </td>
                          <td className="px-4 py-3 text-[#64748B] capitalize">
                            {obl.recurrence.replace(/_/g, " ")}
                          </td>
                          <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                            {formatINR(obl.amount)}
                          </td>
                          <td className="px-4 py-3 text-right">
                            {canWrite && (
                              <button
                                type="button"
                                onClick={() => setDeleteTarget(obl)}
                                aria-label={`Delete ${obl.name}`}
                                className="rounded p-1 text-[#64748B] hover:bg-[#FEF2F2] hover:text-[#DC2626]"
                              >
                                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableShell>
              )}
            </section>
          </>
        )}

        {/* ===== TAB 2: CASH RESCUE PLANNER ===== */}
        {activeTab === "rescue" && (
          <div className="space-y-5">
            <Card>
              <SectionHeader
                title="Manage cash shortfall"
                description="Recommended collection order based on deadlines, balances, and payment history."
                actions={
                  <div className="flex flex-wrap items-center gap-2">
                    <label htmlFor="rescue-opening" className="text-xs font-medium text-[#475569]">
                      Available cash today (INR)
                    </label>
                    <Input
                      id="rescue-opening"
                      type="number"
                      step="1000"
                      value={openingCash}
                      onChange={(e) => setOpeningCash(e.target.value)}
                      className="w-36"
                    />
                  </div>
                }
              />
              {rescue && (
                <div className="border-t border-[#E2E8F0] bg-[#EFF6FF] px-5 py-3 text-xs text-[#1E3A8A]">
                  <p className="flex items-center gap-1.5 font-semibold">
                    <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
                    No Double-Counting Guarantee ({rescue.planner_version})
                  </p>
                  <p className="mt-0.5 text-[11px]">{rescue.double_counting_note}</p>
                </div>
              )}
            </Card>

            {rescueQuery.isLoading && <SkeletonTable rows={5} cols={6} />}
            {rescueQuery.isError && (
              <ErrorBanner
                message="Could not build shortfall plan."
                onRetry={() => rescueQuery.refetch()}
              />
            )}

            {rescue && (
              <>
                <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <KpiCard
                    label="Maximum cash shortage"
                    value={
                      rescue.opening_cash_status === "unknown" ||
                      rescue.peak_shortfall_amount === null
                        ? "Not set"
                        : formatINR(rescue.peak_shortfall_amount)
                    }
                    tone={
                      rescue.peak_shortfall_amount && Number(rescue.peak_shortfall_amount) > 0
                        ? "danger"
                        : rescue.opening_cash_status === "unknown"
                          ? "warning"
                          : "success"
                    }
                    meta={
                      rescue.opening_cash_status === "unknown"
                        ? "Enter available cash above"
                        : rescue.shortfalls.length > 0
                          ? `First shortage: ${formatShortDate(rescue.first_shortfall_date ?? rescue.shortfalls[0].deadline_date)}`
                          : "No shortage in window"
                    }
                  />
                  <KpiCard
                    label="Payments to follow up"
                    value={formatINR(rescue.targeted_action_exposure)}
                    tone="primary"
                    meta={`${rescue.recommended_actions.length} prioritized opportunities`}
                  />
                  <KpiCard
                    label="Expected closing balance"
                    value={
                      rescue.projected_closing_balance !== null &&
                      rescue.projected_closing_balance !== undefined
                        ? formatINR(rescue.projected_closing_balance)
                        : "Not set"
                    }
                    meta={`Inflows ${formatINR(rescue.base_expected_inflow)} − Expenses ${formatINR(rescue.total_upcoming_obligations)}`}
                  />
                  <KpiCard
                    label="Remaining shortage"
                    value={
                      rescue.remaining_projected_shortfall !== null
                        ? formatINR(rescue.remaining_projected_shortfall)
                        : "Not set"
                    }
                    tone={
                      rescue.remaining_projected_shortfall &&
                      Number(rescue.remaining_projected_shortfall) > 0
                        ? "warning"
                        : "success"
                    }
                    meta={`Min bal date: ${formatShortDate(rescue.minimum_balance_date)} · Assumed lift ${formatINR(rescue.assumed_incremental_receipts)}`}
                  />
                </section>

                <Card>
                  <SectionHeader
                    title="Recommended collection order"
                    description="Review rationales, adjust target amounts, and approve selected actions to create real follow-up tasks."
                    actions={
                      canWrite && (
                        <Button
                          variant="primary"
                          size="md"
                          disabled={selectedActions.length === 0 || approveRescueMutation.isPending}
                          onClick={() => approveRescueMutation.mutate(selectedActions)}
                        >
                          <LifeBuoy className="h-3.5 w-3.5" aria-hidden="true" />
                          {approveRescueMutation.isPending
                            ? "Approving…"
                            : `Approve Selected (${selectedActions.length})`}
                        </Button>
                      )
                    }
                  />
                  {rescue.recommended_actions.length === 0 ? (
                    <div className="p-6">
                      <EmptyState
                        title="No eligible rescue actions"
                        description="All open invoices either already have active tasks or are excluded by consent rules."
                      />
                    </div>
                  ) : (
                    <TableShell>
                      <table className="w-full min-w-[920px] text-left text-xs">
                        <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                          <tr>
                            <th className="w-10 px-4 py-3">Sel.</th>
                            <th className="px-4 py-3">Rank / Action</th>
                            <th className="px-4 py-3">Invoice / Buyer</th>
                            <th className="px-4 py-3 text-right">Outstanding</th>
                            <th className="px-4 py-3 text-right">Target (INR)</th>
                            <th className="px-4 py-3">Reliability</th>
                            <th className="px-4 py-3">Rationale &amp; Constraints</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[#E2E8F0]">
                          {rescue.recommended_actions.map((act) => (
                            <tr key={act.action_key} className="hover:bg-[#F8FAFC]">
                              <td className="px-4 py-3">
                                <input
                                  type="checkbox"
                                  aria-label={`Select ${act.invoice_number}`}
                                  checked={Boolean(selectedKeys[act.action_key])}
                                  onChange={(e) =>
                                    setSelectedKeys((prev) => ({
                                      ...prev,
                                      [act.action_key]: e.target.checked,
                                    }))
                                  }
                                  className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                                />
                              </td>
                              <td className="px-4 py-3">
                                <p className="font-semibold text-[#0F172A]">
                                  #{act.rank} · {act.action_type.replace(/_/g, " ")}
                                </p>
                                <p className="text-[10px] text-[#64748B]">
                                  Score {act.priority_score.toFixed(3)} · Effort {act.effort_level}
                                  /4
                                </p>
                              </td>
                              <td className="px-4 py-3">
                                <p className="font-semibold text-[#0F172A]">{act.invoice_number}</p>
                                <p className="text-[11px] text-[#64748B]">
                                  {act.customer_name}
                                  {act.days_past_due > 0 ? ` · ${act.days_past_due}d DPD` : ""}
                                </p>
                              </td>
                              <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                                {formatINR(act.outstanding_amount)}
                              </td>
                              <td className="px-4 py-3 text-right">
                                <Input
                                  aria-label={`Target amount for ${act.invoice_number}`}
                                  type="number"
                                  className="ml-auto w-28 text-right"
                                  value={editedTargets[act.action_key] ?? act.target_amount}
                                  onChange={(e) =>
                                    setEditedTargets((prev) => ({
                                      ...prev,
                                      [act.action_key]: e.target.value,
                                    }))
                                  }
                                />
                              </td>
                              <td className="px-4 py-3">
                                <p className="tabular-nums font-semibold text-[#0F172A]">
                                  {Math.round(act.customer_reliability * 100)}%
                                </p>
                                <p className="text-[10px] text-[#64748B] capitalize">
                                  {act.reliability_confidence} conf.
                                </p>
                              </td>
                              <td className="max-w-[280px] px-4 py-3 text-[11px] text-[#475569]">
                                {act.has_active_dispute && (
                                  <span className="mb-1 inline-block">
                                    <StatusBadge
                                      status="disputed"
                                      label="Dispute — No Auto Chasing"
                                    />
                                  </span>
                                )}
                                <p>{act.rationale}</p>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </TableShell>
                  )}
                </Card>

                {rescue.excluded_actions.length > 0 && (
                  <Card>
                    <SectionHeader
                      title="Excluded Actions (Safety & Duplicate Prevention)"
                      description="Invoices intentionally skipped to honour communication opt-outs or avoid duplicate tasks."
                    />
                    <div className="divide-y divide-[#E2E8F0] text-xs">
                      {rescue.excluded_actions.map((ex) => (
                        <div
                          key={`${ex.invoice_id}-${ex.reason}`}
                          className="flex flex-wrap items-center justify-between gap-2 px-5 py-2.5"
                        >
                          <span className="font-medium text-[#0F172A]">
                            {ex.invoice_number} ·{" "}
                            <span className="font-normal text-[#64748B]">{ex.customer_name}</span>
                          </span>
                          <span className="text-[11px] text-[#B45309]">{ex.reason}</span>
                        </div>
                      ))}
                    </div>
                  </Card>
                )}
              </>
            )}
          </div>
        )}

        {/* ===== TAB 3: WHAT-IF DIGITAL TWIN ===== */}
        {activeTab === "twin" && (
          <div className="space-y-5">
            <InsightPanel tone="info" title="Isolated Simulation Sandbox — Ledger Never Modified">
              Run hypothetical scenarios (major customer delay, partial payment, reduced collection
              capacity, or surprise expense). Results never alter invoices, payments, obligations,
              or real forecasts.
            </InsightPanel>

            <Card>
              <SectionHeader
                title="Configure What-If Scenario"
                description="Test liquidity resilience against downside or upside shocks."
              />
              <div className="space-y-4 p-5">
                {twinErr && <ErrorBanner message={twinErr} />}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <Field label="Scenario Name" htmlFor="twin-name">
                    <Input
                      id="twin-name"
                      value={twinName}
                      onChange={(e) => setTwinName(e.target.value)}
                    />
                  </Field>
                  <Field label="Opening Cash (INR)" htmlFor="twin-open">
                    <Input
                      id="twin-open"
                      type="number"
                      value={twinOpening}
                      onChange={(e) => setTwinOpening(e.target.value)}
                    />
                  </Field>
                  <Field
                    label={`Collection Capacity (${twinCapacity}%)`}
                    htmlFor="twin-cap"
                    hint="Lower capacity shifts arrival dates later"
                  >
                    <input
                      id="twin-cap"
                      type="range"
                      min={25}
                      max={100}
                      step={5}
                      value={twinCapacity}
                      onChange={(e) => setTwinCapacity(Number(e.target.value))}
                      className="mt-2 w-full accent-[#2563EB]"
                    />
                  </Field>
                  <div className="flex items-end pb-1">
                    <label className="inline-flex items-center gap-2 text-xs font-medium text-[#0F172A]">
                      <input
                        type="checkbox"
                        checked={twinSave}
                        onChange={(e) => setTwinSave(e.target.checked)}
                        className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                      />
                      Save scenario snapshot
                    </label>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 border-t border-[#E2E8F0] pt-4 sm:grid-cols-3">
                  <Field label="Invoice Override (Optional)" htmlFor="twin-inv">
                    <Select
                      id="twin-inv"
                      value={twinInvoiceId}
                      onChange={(e) => setTwinInvoiceId(e.target.value)}
                    >
                      <option value="">None (apply capacity only)</option>
                      {openInvoices.map((inv) => (
                        <option key={inv.id} value={inv.id}>
                          {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field label="Delay Shift (Days)" htmlFor="twin-shift">
                    <Input
                      id="twin-shift"
                      type="number"
                      min={-60}
                      max={180}
                      value={twinDelayShift}
                      onChange={(e) => setTwinDelayShift(e.target.value)}
                      disabled={!twinInvoiceId}
                    />
                  </Field>
                  <Field
                    label="Partial Receipt Amount (Optional)"
                    htmlFor="twin-amt"
                    hint="Remainder shifts +30d"
                  >
                    <Input
                      id="twin-amt"
                      type="number"
                      placeholder="Leave blank for full"
                      value={twinOverrideAmt}
                      onChange={(e) => setTwinOverrideAmt(e.target.value)}
                      disabled={!twinInvoiceId}
                    />
                  </Field>
                </div>

                <div className="grid grid-cols-1 gap-3 border-t border-[#E2E8F0] pt-4 sm:grid-cols-3">
                  <Field label="Unexpected Expense Name" htmlFor="twin-exp-name">
                    <Input
                      id="twin-exp-name"
                      placeholder="e.g. Emergency Machine Repair"
                      value={twinExtraName}
                      onChange={(e) => setTwinExtraName(e.target.value)}
                    />
                  </Field>
                  <Field label="Expense Amount (INR)" htmlFor="twin-exp-amt">
                    <Input
                      id="twin-exp-amt"
                      type="number"
                      placeholder="0.00"
                      value={twinExtraAmt}
                      onChange={(e) => setTwinExtraAmt(e.target.value)}
                    />
                  </Field>
                  <Field label="Expense Due Date" htmlFor="twin-exp-date">
                    <Input
                      id="twin-exp-date"
                      type="date"
                      value={twinExtraDate}
                      onChange={(e) => setTwinExtraDate(e.target.value)}
                    />
                  </Field>
                </div>

                <div className="flex justify-end pt-2">
                  <Button
                    variant="primary"
                    size="md"
                    disabled={simulateMutation.isPending}
                    onClick={() => simulateMutation.mutate()}
                  >
                    <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                    {simulateMutation.isPending ? "Running…" : "Run what-if analysis"}
                  </Button>
                </div>
              </div>
            </Card>

            {simResult && (
              <>
                <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <KpiCard
                    label="Baseline Ending Balance"
                    value={formatINR(simResult.baseline_ending_balance)}
                  />
                  <KpiCard
                    label="Simulated Ending Balance"
                    value={formatINR(simResult.simulated_ending_balance)}
                    tone={Number(simResult.simulated_ending_balance) < 0 ? "danger" : "primary"}
                  />
                  <KpiCard
                    label="Balance Difference"
                    value={formatINR(simResult.balance_difference)}
                    tone={Number(simResult.balance_difference) < 0 ? "danger" : "success"}
                    meta="Hypothetical delta only"
                  />
                  <KpiCard
                    label="Min Simulated Balance"
                    value={formatINR(simResult.minimum_projected_balance)}
                    tone={Number(simResult.minimum_projected_balance) < 0 ? "danger" : "default"}
                    meta={`${simResult.shortfall_dates.length} shortfall week(s)`}
                  />
                </section>

                <Card>
                  <SectionHeader
                    title={`Baseline vs. "${simResult.scenario_name}"`}
                    description={`Ledger modified: ${simResult.ledger_modified ? "Yes" : "No (Isolated)"} · Beyond horizon: ${formatINR(simResult.beyond_horizon_inflow)}`}
                  />
                  <div className="h-72 w-full p-5">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart
                        data={simResult.weekly_comparison.map((w) => ({
                          label: w.label,
                          baseline: Number(w.baseline_balance),
                          simulated: Number(w.simulated_balance),
                        }))}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                        <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                        <YAxis
                          tick={{ fontSize: 11, fill: "#64748B" }}
                          tickFormatter={(v) => `₹${Math.round(Number(v) / 1000)}k`}
                        />
                        <Tooltip formatter={(val: number) => formatINR(val)} />
                        <Legend wrapperStyle={{ fontSize: 12 }} />
                        <Line
                          type="monotone"
                          dataKey="baseline"
                          name="Baseline Balance"
                          stroke="#64748B"
                          strokeDasharray="4 4"
                          strokeWidth={2}
                          dot={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="simulated"
                          name="Simulated Balance"
                          stroke="#2563EB"
                          strokeWidth={2.5}
                          dot={{ r: 3 }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </Card>
              </>
            )}

            <Card>
              <SectionHeader
                title="Saved Hypothetical Scenarios"
                description="Saved what-if scenarios are kept separate from your real invoices and payments."
              />
              {(savedScenariosQuery.data ?? []).length === 0 ? (
                <div className="p-6 text-center text-xs text-[#64748B]">
                  No saved scenarios yet. Enable &ldquo;Save scenario snapshot&rdquo; and run a
                  simulation.
                </div>
              ) : (
                <TableShell>
                  <table className="w-full min-w-[680px] text-left text-xs">
                    <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                      <tr>
                        <th className="px-4 py-3">Scenario</th>
                        <th className="px-4 py-3">As Of</th>
                        <th className="px-4 py-3 text-right">Baseline End</th>
                        <th className="px-4 py-3 text-right">Simulated End</th>
                        <th className="px-4 py-3 text-right">Delta</th>
                        <th className="px-4 py-3 text-right">Shortfalls</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0]">
                      {(savedScenariosQuery.data ?? []).map((sc) => (
                        <tr key={sc.id} className="hover:bg-[#F8FAFC]">
                          <td className="px-4 py-2.5 font-medium text-[#0F172A]">
                            {sc.scenario_name ?? "Scenario"}
                          </td>
                          <td className="px-4 py-2.5 text-[#64748B]">
                            {formatShortDate(sc.as_of_date)} ({sc.horizon_weeks}w)
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#475569]">
                            {formatINR(sc.baseline_ending_balance ?? "0")}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right font-semibold text-[#2563EB]">
                            {formatINR(sc.simulated_ending_balance ?? "0")}
                          </td>
                          <td
                            className={`tabular-nums px-4 py-2.5 text-right font-semibold ${
                              Number(sc.balance_difference ?? 0) < 0
                                ? "text-[#DC2626]"
                                : "text-[#16A34A]"
                            }`}
                          >
                            {formatINR(sc.balance_difference ?? "0")}
                          </td>
                          <td className="tabular-nums px-4 py-2.5 text-right text-[#475569]">
                            {sc.shortfall_count ?? 0}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableShell>
              )}
            </Card>
          </div>
        )}
      </div>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Add Operating Obligation"
        maxWidth="max-w-md"
      >
        {formErr && (
          <div className="mb-3">
            <ErrorBanner message={formErr} />
          </div>
        )}
        <form
          onSubmit={form.handleSubmit((v) => createMutation.mutate(v))}
          className="space-y-3"
          noValidate
        >
          <Field
            label="Name"
            htmlFor="obl-name"
            required
            error={form.formState.errors.name?.message}
          >
            <Input id="obl-name" {...form.register("name")} placeholder="Monthly Payroll" />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Category" htmlFor="obl-cat">
              <Select id="obl-cat" {...form.register("category")}>
                <option value="salaries">Salaries &amp; Wages</option>
                <option value="supplier">Supplier Payable</option>
                <option value="rent">Factory Rent</option>
                <option value="electricity">Electricity Bill</option>
                <option value="loan_emi">Loan EMI</option>
                <option value="other">Other</option>
              </Select>
            </Field>
            <Field label="Recurrence" htmlFor="obl-rec">
              <Select id="obl-rec" {...form.register("recurrence")}>
                <option value="one_time">One-time</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
              </Select>
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field
              label="Amount (INR)"
              htmlFor="obl-amt"
              required
              error={form.formState.errors.amount?.message}
            >
              <Input id="obl-amt" {...form.register("amount")} placeholder="250000.00" />
            </Field>
            <Field label="Due Date" htmlFor="obl-due" required>
              <Input id="obl-due" type="date" {...form.register("due_date")} />
            </Field>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button variant="primary" size="md" type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Saving…" : "Save Obligation"}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && deleteMutation.mutate(deleteTarget.id)}
        title="Delete Obligation"
        description={
          deleteTarget
            ? `Remove "${deleteTarget.name}" (${formatINR(deleteTarget.amount)}) from your forecast obligations?`
            : ""
        }
        confirmLabel="Delete Obligation"
        isPending={deleteMutation.isPending}
      />
    </WorkspaceLayout>
  );
}
