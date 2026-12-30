import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookmarkCheck, Copy, MessageSquare, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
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
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { CUSTOMERS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { ErrorBanner, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface AssessmentScenario {
  label: string;
  advance_pct: string;
  advance_amount: string;
  unpaid_order_value: string;
  combined_exposure: string;
  exposure_reduction: string;
  payment_terms_days: number;
  limit_utilization_pct: string | null;
  within_limit: boolean | null;
}

interface OrderAssessmentResult {
  advisory_only: boolean;
  customer_id: string | null;
  customer_name: string;
  proposed_order_amount: string;
  advance_amount: string;
  advance_pct: string;
  unpaid_order_value: string;
  proposed_payment_terms_days: number;
  estimated_payment_date: string;
  current_outstanding: string;
  current_overdue: string;
  combined_exposure: string;
  increase_in_exposure: string;
  exposure_limit_amount: string | null;
  limit_utilization_pct: string | null;
  required_advance: {
    minimum_required_advance: string;
    minimum_required_advance_pct: string;
    existing_exceeds_limit: boolean;
    message: string;
  } | null;
  assessment_category: string;
  assessment_label: string;
  reasons: string[];
  scenarios: AssessmentScenario[];
  evidence: {
    is_new_customer: boolean;
    settled_invoices: number;
    total_invoices: number;
    avg_delay_days: number | null;
    broken_commitments: number;
    open_disputes_count: number;
    trend_status: string;
    insufficient_history: boolean;
    supporting_message: string | null;
  };
}

interface OrderSimResult {
  expected_receipt_date: string;
  beyond_horizon_order_receipt: string;
  baseline_min_balance: string | null;
  simulated_min_balance: string | null;
  weekly_comparison: Array<{
    label: string;
    baseline_balance: string;
    simulated_balance: string;
  }>;
}

interface SavedAssessmentItem {
  id: string;
  customer_name: string;
  proposed_order_amount: string;
  advance_pct: string;
  combined_exposure: string;
  assessment_label: string;
  created_at: string;
}

function defaultDeliveryIso(): string {
  const d = new Date();
  d.setDate(d.getDate() + 7);
  return d.toISOString().slice(0, 10);
}

export function CheckBeforeSellingPage() {
  const { canWrite, organization } = useAuth();
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();

  const [customerId, setCustomerId] = useState(() => searchParams.get("customer") ?? "");
  const [isNewCustomer, setIsNewCustomer] = useState(false);
  const [orderAmount, setOrderAmount] = useState("500000");
  const [advancePct, setAdvancePct] = useState("0");
  const [termsDays, setTermsDays] = useState("45");
  const [deliveryDate, setDeliveryDate] = useState(defaultDeliveryIso());
  const [exposureLimit, setExposureLimit] = useState("");
  const [fulfilmentCost, setFulfilmentCost] = useState("");
  const [delayDays, setDelayDays] = useState("0");
  const [notes, setNotes] = useState("");

  const [result, setResult] = useState<OrderAssessmentResult | null>(null);
  const [simResult, setSimResult] = useState<OrderSimResult | null>(null);
  const [draftLang, setDraftLang] = useState("english");
  const [draftText, setDraftText] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  useEffect(() => {
    const cid = searchParams.get("customer");
    if (cid) {
      setCustomerId(cid);
      setIsNewCustomer(false);
    }
  }, [searchParams]);

  const customersQuery = useQuery({
    queryKey: ["customers-cbs", orgId],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
  });

  const historyQuery = useQuery({
    queryKey: ["order-assessments", orgId],
    queryFn: () => apiRequest<SavedAssessmentItem[]>("/api/v1/order-assessments?limit=10"),
  });

  const buildPayload = () => ({
    customer_id: isNewCustomer || !customerId ? undefined : customerId,
    proposed_order_amount: orderAmount.trim() || "0",
    advance_pct: advancePct.trim() || "0",
    proposed_payment_terms_days: Number(termsDays) || 30,
    expected_delivery_date: deliveryDate,
    exposure_limit_amount: exposureLimit.trim() || undefined,
    estimated_fulfilment_cost: fulfilmentCost.trim() || undefined,
    notes: notes.trim() || undefined,
  });

  const previewMutation = useMutation({
    mutationFn: () =>
      apiRequest<OrderAssessmentResult>("/api/v1/order-assessments/preview", {
        method: "POST",
        body: JSON.stringify(buildPayload()),
      }),
    onSuccess: (res) => {
      setResult(res);
      setErrMsg(null);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Check failed."),
  });

  const simMutation = useMutation({
    mutationFn: () =>
      apiRequest<OrderSimResult>("/api/v1/order-assessments/simulate-cashflow", {
        method: "POST",
        body: JSON.stringify({
          ...buildPayload(),
          payment_delay_days: Number(delayDays) || 0,
          horizon_weeks: 12,
        }),
      }),
    onSuccess: (res) => {
      setSimResult(res);
      setErrMsg(null);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Simulation failed."),
  });

  const saveMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/order-assessments", {
        method: "POST",
        body: JSON.stringify(buildPayload()),
      }),
    onSuccess: () => {
      setFeedback("Order assessment saved. No invoice or payment was created.");
      setErrMsg(null);
      queryClient.invalidateQueries({ queryKey: ["order-assessments", orgId] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not save."),
  });

  const draftMutation = useMutation({
    mutationFn: () =>
      apiRequest<{ ai_status: string; draft: string | null; message?: string }>(
        "/api/v1/order-assessments/draft-message",
        {
          method: "POST",
          body: JSON.stringify({
            customer_name: result?.customer_name ?? "Customer",
            order_amount: orderAmount.trim() || "0",
            advance_pct: advancePct.trim() || "0",
            payment_terms_days: Number(termsDays) || 30,
            language: draftLang,
          }),
        },
      ),
    onSuccess: (res) => {
      if (res.draft) {
        setDraftText(res.draft);
        setErrMsg(null);
      } else {
        setErrMsg(res.message ?? "AI provider unavailable. Write a message manually below.");
      }
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Draft failed."),
  });

  const numericOrder = Number(orderAmount) || 0;
  const numericPct = Math.min(100, Math.max(0, Number(advancePct) || 0));
  const syncedAdvAmt = Math.round((numericOrder * numericPct) / 100);

  return (
    <WorkspaceLayout
      title="Check Before Selling"
      subtitle="Understand how a new order could affect your outstanding payments and cash flow."
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Customers", to: "/customers" },
        { label: "Check before selling" },
      ]}
    >
      <SectionSubNav ariaLabel="Customers sections" items={CUSTOMERS_SUBNAV} />

      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && <ErrorBanner message={errMsg} />}

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left: Order Input Form */}
          <Card className="lg:col-span-5">
            <SectionHeader
              title="1. Enter order details"
              description="Advisory only — never creates an invoice or modifies balances."
            />
            <div className="space-y-3.5 p-5 text-xs">
              <label className="inline-flex cursor-pointer items-center gap-2 text-[#0F172A]">
                <input
                  type="checkbox"
                  checked={isNewCustomer}
                  onChange={(e) => {
                    setIsNewCustomer(e.target.checked);
                    if (e.target.checked) setCustomerId("");
                  }}
                />
                Assess a new prospective customer
              </label>

              {!isNewCustomer && (
                <Field label="Customer" htmlFor="cbs-cust">
                  <Select
                    id="cbs-cust"
                    value={customerId}
                    onChange={(e) => setCustomerId(e.target.value)}
                  >
                    <option value="">Select customer…</option>
                    {(customersQuery.data?.items ?? []).map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.display_name} ({formatINR(c.outstanding_balance)} due)
                      </option>
                    ))}
                  </Select>
                </Field>
              )}

              <div className="grid grid-cols-2 gap-3">
                <Field label="Proposed order (INR)" htmlFor="cbs-amt" required>
                  <Input
                    id="cbs-amt"
                    value={orderAmount}
                    onChange={(e) => setOrderAmount(e.target.value)}
                    placeholder="500000"
                  />
                </Field>
                <Field label="Payment terms (days)" htmlFor="cbs-terms" required>
                  <Input
                    id="cbs-terms"
                    type="number"
                    min={0}
                    max={365}
                    value={termsDays}
                    onChange={(e) => setTermsDays(e.target.value)}
                  />
                </Field>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label htmlFor="cbs-adv-range" className="font-medium text-[#0F172A]">
                    Advance percentage ({numericPct}% · {formatINR(syncedAdvAmt)})
                  </label>
                </div>
                <input
                  id="cbs-adv-range"
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={numericPct}
                  onChange={(e) => setAdvancePct(e.target.value)}
                  className="w-full accent-[#2563EB]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <Field label="Expected delivery date" htmlFor="cbs-deliv" required>
                  <Input
                    id="cbs-deliv"
                    type="date"
                    value={deliveryDate}
                    onChange={(e) => setDeliveryDate(e.target.value)}
                  />
                </Field>
                <Field label="Exposure limit (optional)" htmlFor="cbs-lim">
                  <Input
                    id="cbs-lim"
                    value={exposureLimit}
                    onChange={(e) => setExposureLimit(e.target.value)}
                    placeholder="e.g. 500000"
                  />
                </Field>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <Field label="Fulfilment cost (optional)" htmlFor="cbs-cost">
                  <Input
                    id="cbs-cost"
                    value={fulfilmentCost}
                    onChange={(e) => setFulfilmentCost(e.target.value)}
                    placeholder="e.g. 300000"
                  />
                </Field>
                <Field label="Simulate delay (days)" htmlFor="cbs-delay">
                  <Select
                    id="cbs-delay"
                    value={delayDays}
                    onChange={(e) => setDelayDays(e.target.value)}
                  >
                    <option value="0">On time (0d)</option>
                    <option value="7">7 days late</option>
                    <option value="15">15 days late</option>
                    <option value="30">30 days late</option>
                  </Select>
                </Field>
              </div>

              <Field label="Notes (optional)" htmlFor="cbs-notes">
                <Textarea
                  id="cbs-notes"
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional commercial context"
                />
              </Field>

              <div className="flex flex-wrap gap-2 pt-1">
                <Button
                  variant="primary"
                  size="md"
                  disabled={numericOrder <= 0 || previewMutation.isPending}
                  onClick={() => {
                    previewMutation.mutate();
                    simMutation.mutate();
                  }}
                >
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  {previewMutation.isPending ? "Checking…" : "Check order impact"}
                </Button>
                {canWrite && result && (
                  <Button
                    variant="secondary"
                    size="md"
                    disabled={saveMutation.isPending}
                    onClick={() => saveMutation.mutate()}
                  >
                    <BookmarkCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    Save assessment
                  </Button>
                )}
              </div>
            </div>
          </Card>

          {/* Right: Financial Impact & Reasons */}
          <div className="space-y-4 lg:col-span-7">
            {!result ? (
              <Card className="p-8 text-center text-xs text-[#64748B]">
                Select a customer, enter the proposed order value, and click{" "}
                <strong className="text-[#0F172A]">Check order impact</strong> to review exposure,
                minimum advance recommendations, and cash-flow scenarios.
              </Card>
            ) : (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <KpiCard
                    label="Existing outstanding"
                    value={formatINR(result.current_outstanding)}
                    meta={`Overdue: ${formatINR(result.current_overdue)}`}
                  />
                  <KpiCard
                    label="Combined exposure"
                    value={formatINR(result.combined_exposure)}
                    tone={
                      result.assessment_category === "exceeds_exposure_limit"
                        ? "danger"
                        : result.assessment_category === "review_payment_terms"
                          ? "warning"
                          : "primary"
                    }
                    meta={`+${formatINR(result.increase_in_exposure)} from this order`}
                  />
                  <KpiCard
                    label="Advance amount"
                    value={formatINR(result.advance_amount)}
                    meta={`${result.advance_pct}% upfront`}
                  />
                </div>

                <InsightPanel
                  tone={
                    result.assessment_category === "exceeds_exposure_limit"
                      ? "danger"
                      : result.assessment_category === "review_payment_terms" ||
                          result.assessment_category === "insufficient_history"
                        ? "warning"
                        : "info"
                  }
                  title={result.assessment_label}
                >
                  <ul className="mt-1 space-y-1 text-xs">
                    {result.reasons.map((r, i) => (
                      <li key={i}>• {r}</li>
                    ))}
                  </ul>
                  {result.required_advance && (
                    <p className="mt-2 font-semibold">{result.required_advance.message}</p>
                  )}
                </InsightPanel>

                {/* Scenario Comparison Table */}
                <Card>
                  <SectionHeader
                    title="2. Compare payment terms"
                    description="See how requesting an advance reduces combined exposure."
                  />
                  <TableShell>
                    <table className="w-full min-w-[540px] text-left text-xs">
                      <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                        <tr>
                          <th className="px-4 py-2.5">Scenario</th>
                          <th className="px-3 py-2.5 text-right">Advance</th>
                          <th className="px-3 py-2.5 text-right">Combined exposure</th>
                          <th className="px-4 py-2.5 text-right">Limit check</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E2E8F0]">
                        {result.scenarios.map((s) => (
                          <tr key={s.label}>
                            <td className="px-4 py-2.5 font-medium text-[#0F172A]">{s.label}</td>
                            <td className="tabular-nums px-3 py-2.5 text-right text-[#334155]">
                              {formatINR(s.advance_amount)}
                            </td>
                            <td className="tabular-nums px-3 py-2.5 text-right font-semibold text-[#0F172A]">
                              {formatINR(s.combined_exposure)}
                            </td>
                            <td className="px-4 py-2.5 text-right">
                              {s.within_limit === null ? (
                                <span className="text-[#94A3B8]">—</span>
                              ) : (
                                <StatusBadge
                                  status={s.within_limit ? "paid" : "overdue"}
                                  label={s.within_limit ? "Within limit" : "Over limit"}
                                />
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </TableShell>
                </Card>

                {/* Cash-Flow Impact Chart */}
                {simResult && simResult.weekly_comparison.length > 0 && (
                  <Card>
                    <SectionHeader
                      title="3. Cash-flow impact preview"
                      description={`Expected order receipt: ${formatShortDate(simResult.expected_receipt_date)}${
                        Number(simResult.beyond_horizon_order_receipt) > 0
                          ? ` (${formatINR(simResult.beyond_horizon_order_receipt)} arrives beyond 12-week window)`
                          : ""
                      }`}
                    />
                    <div className="h-56 w-full p-4">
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
                            tick={{ fontSize: 10, fill: "#64748B" }}
                            tickFormatter={(v) => `₹${Math.round(Number(v) / 1000)}k`}
                          />
                          <Tooltip formatter={(val: number) => formatINR(val)} />
                          <Legend />
                          <Line
                            type="monotone"
                            dataKey="baseline"
                            name="Current forecast"
                            stroke="#64748B"
                            strokeWidth={2}
                            dot={false}
                          />
                          <Line
                            type="monotone"
                            dataKey="simulated"
                            name="With proposed order"
                            stroke="#2563EB"
                            strokeWidth={2}
                            dot={false}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </Card>
                )}

                {/* Negotiation Draft */}
                <Card className="space-y-3 p-5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="flex items-center gap-1.5 font-heading text-sm font-bold text-[#0F172A]">
                      <MessageSquare className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                      Negotiation message draft
                    </h3>
                    <div className="flex items-center gap-2">
                      <div className="w-32">
                        <Select
                          aria-label="Draft language"
                          value={draftLang}
                          onChange={(e) => setDraftLang(e.target.value)}
                        >
                          <option value="english">English</option>
                          <option value="hinglish">Hinglish</option>
                          <option value="hindi">Hindi</option>
                          <option value="marathi">Marathi</option>
                        </Select>
                      </div>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={draftMutation.isPending}
                        onClick={() => draftMutation.mutate()}
                      >
                        Draft message
                      </Button>
                    </div>
                  </div>
                  <Textarea
                    rows={3}
                    value={draftText}
                    onChange={(e) => setDraftText(e.target.value)}
                    placeholder="Never reveals internal risk labels or cash forecasts. Edit freely and copy."
                  />
                  {draftText.trim() && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        navigator.clipboard?.writeText(draftText);
                        setFeedback("Draft copied to clipboard (not sent).");
                      }}
                    >
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      Copy message
                    </Button>
                  )}
                </Card>
              </>
            )}
          </div>
        </div>

        {(historyQuery.data ?? []).length > 0 && (
          <Card>
            <SectionHeader
              title="Saved assessments"
              description="Recent pre-invoice checks stored for reference (no invoices created)."
            />
            <TableShell>
              <table className="w-full min-w-[600px] text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-4 py-2.5">Customer</th>
                    <th className="px-3 py-2.5 text-right">Order value</th>
                    <th className="px-3 py-2.5 text-right">Advance</th>
                    <th className="px-3 py-2.5 text-right">Combined exposure</th>
                    <th className="px-4 py-2.5">Result</th>
                    <th className="px-4 py-2.5 text-right">Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {(historyQuery.data ?? []).map((h) => (
                    <tr key={h.id}>
                      <td className="px-4 py-2.5 font-medium text-[#0F172A]">{h.customer_name}</td>
                      <td className="tabular-nums px-3 py-2.5 text-right text-[#334155]">
                        {formatINR(h.proposed_order_amount)}
                      </td>
                      <td className="tabular-nums px-3 py-2.5 text-right text-[#64748B]">
                        {h.advance_pct}%
                      </td>
                      <td className="tabular-nums px-3 py-2.5 text-right font-semibold text-[#0F172A]">
                        {formatINR(h.combined_exposure)}
                      </td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status="pending" label={h.assessment_label} />
                      </td>
                      <td className="px-4 py-2.5 text-right text-[#64748B]">
                        {formatShortDate(h.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableShell>
          </Card>
        )}
      </div>
    </WorkspaceLayout>
  );
}
