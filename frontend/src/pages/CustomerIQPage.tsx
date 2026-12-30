import { useQuery } from "@tanstack/react-query";
import { Activity, AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, InsightPanel, SectionHeader, Select } from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { CUSTOMERS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, PaginatedResponse } from "@/types/api";
import { formatINR } from "@/utils/format";

interface DriftAlert {
  customer_id: string;
  customer_name: string;
  outstanding_balance: string;
  baseline_avg_delay_days: number;
  recent_avg_delay_days: number;
  observed_change_days: number;
  supporting_settled_invoices: number;
  explanation: string;
  recommended_action: string;
}

interface PromiseReliability {
  total_commitments: number;
  resolved_commitments: number;
  fulfilled_on_time: number;
  fulfilled_late: number;
  partially_fulfilled: number;
  broken_commitments: number;
  pending_commitments: number;
  raw_fulfilment_rate: number | null;
  reliability_score: number;
  sample_size: number;
  confidence: string;
}

interface CustomerProfile {
  customer_id: string;
  customer_name: string;
  credit_terms_days: number;
  outstanding_balance: string;
  exposure_share_pct?: number;
  dispute_count?: number;
  active_dispute_count?: number;
  promise_reliability?: PromiseReliability;
  data_sufficiency?: string;
  suggested_reviews?: string[];
  total_invoices: number;
  settled_invoices: number;
  avg_days_to_pay: number | null;
  median_days_to_pay: number | null;
  avg_delay_days: number | null;
  on_time_rate: number | null;
  partial_payment_rate: number | null;
  trend_status: string;
  drift_explanation: string | null;
  settled_history: Array<{
    invoice_number: string;
    delay_days: number;
    days_to_pay: number;
    settlement_date: string;
  }>;
}

export function CustomerIQPage() {
  const [selectedCustomerId, setSelectedCustomerId] = useState<string>("");

  const alertsQuery = useQuery({
    queryKey: ["customeriq-alerts"],
    queryFn: () =>
      apiRequest<{ alert_count: number; alerts: DriftAlert[] }>("/api/v1/customeriq/drift-alerts"),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
  });

  const profileQuery = useQuery({
    queryKey: ["customer-profile", selectedCustomerId],
    queryFn: () => apiRequest<CustomerProfile>(`/api/v1/customers/${selectedCustomerId}/profile`),
    enabled: Boolean(selectedCustomerId),
  });

  const alerts = alertsQuery.data?.alerts ?? [];
  const customers = customersQuery.data?.items ?? [];
  const profile = profileQuery.data;

  return (
    <WorkspaceLayout
      title="Payment behaviour"
      subtitle="See how reliably each customer pays and spot customers who are taking longer"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Customers", to: "/customers" },
        { label: "Payment behaviour" },
      ]}
    >
      <SectionSubNav ariaLabel="Customers sections" items={CUSTOMERS_SUBNAV} />
      <div className="space-y-5">
        <section>
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-heading text-sm font-semibold text-[#0F172A]">
              Changes in payment behaviour ({alerts.length})
            </h2>
            <span className="text-[11px] text-[#64748B]">
              Checks customers with 6 or more paid invoices
            </span>
          </div>
          {alertsQuery.isLoading && <SkeletonTable rows={3} cols={4} />}
          {alertsQuery.isError && (
            <ErrorBanner
              message={
                alertsQuery.error instanceof Error
                  ? alertsQuery.error.message
                  : "Could not load payment behaviour updates."
              }
              onRetry={() => alertsQuery.refetch()}
            />
          )}
          {!alertsQuery.isLoading && !alertsQuery.isError && alerts.length === 0 && (
            <EmptyState
              icon={<Activity className="h-5 w-5" aria-hidden="true" />}
              title="No slow-down alerts right now"
              description="Alerts appear when a customer with at least 6 paid invoices starts paying significantly slower on their most recent 3 bills."
            />
          )}
          {alerts.length > 0 && (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {alerts.map((alert) => (
                <div
                  key={alert.customer_id}
                  className="rounded-lg border border-[#FDE68A] bg-[#FFFBEB] p-4 shadow-subtle"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-2">
                      <AlertTriangle
                        className="mt-0.5 h-4 w-4 shrink-0 text-[#D97706]"
                        aria-hidden="true"
                      />
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-[#0F172A]">
                          {alert.customer_name}
                        </p>
                        <p className="tabular-nums mt-0.5 text-[11px] font-medium text-[#B45309]">
                          Baseline {alert.baseline_avg_delay_days.toFixed(1)}d → Recent{" "}
                          {alert.recent_avg_delay_days.toFixed(1)}d (+
                          {alert.observed_change_days.toFixed(1)}d slower)
                        </p>
                      </div>
                    </div>
                    <p className="tabular-nums text-sm font-bold text-[#0F172A]">
                      {formatINR(alert.outstanding_balance)}
                    </p>
                  </div>
                  <p className="mt-2 text-xs text-[#78350F]">{alert.explanation}</p>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#FDE68A] pt-2.5 text-[11px]">
                    <span className="text-[#92400E]">{alert.recommended_action}</span>
                    <button
                      type="button"
                      onClick={() => setSelectedCustomerId(alert.customer_id)}
                      className="font-semibold text-[#2563EB] hover:underline"
                    >
                      Inspect profile →
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <Card>
          <SectionHeader
            title="Customer Payment Profile Drill-Down"
            description="Inspect settled invoice timing, consistency, and trend status for any buyer."
            actions={
              <Select
                aria-label="Select customer for behaviour profile"
                value={selectedCustomerId}
                onChange={(e) => setSelectedCustomerId(e.target.value)}
                className="w-60 py-1.5 text-xs"
              >
                <option value="">Choose a customer…</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name}
                  </option>
                ))}
              </Select>
            }
          />
          <div className="p-5">
            {!selectedCustomerId && (
              <p className="py-8 text-center text-xs text-[#64748B]">
                Select a customer above or click &ldquo;Inspect profile&rdquo; on any payment
                update.
              </p>
            )}
            {profileQuery.isLoading && (
              <div className="h-44 animate-pulse rounded-md bg-[#F8FAFC]" />
            )}
            {profileQuery.isError && (
              <ErrorBanner message="Failed to load customer payment profile." />
            )}

            {profile && (
              <div className="space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-heading text-sm font-bold text-[#0F172A]">
                      {profile.customer_name}
                    </h3>
                    <p className="text-xs text-[#64748B]">
                      Net {profile.credit_terms_days} days · Exposure{" "}
                      <span className="tabular-nums font-semibold text-[#0F172A]">
                        {formatINR(profile.outstanding_balance)}
                      </span>
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={profile.trend_status} />
                    <Link
                      to={`/customers?customer=${profile.customer_id}`}
                      className="text-xs font-medium text-[#2563EB] hover:underline"
                    >
                      Open 360° view
                    </Link>
                  </div>
                </div>

                {profile.settled_invoices < 3 && (
                  <InsightPanel tone="warning" title="Insufficient Payment History">
                    This customer has only {profile.settled_invoices} settled invoice(s). CollectIQ
                    requires at least 3 settled bills before computing reliable behaviour baselines.
                  </InsightPanel>
                )}

                <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <dt className="text-[#64748B]">Settled / Total</dt>
                    <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                      {profile.settled_invoices} / {profile.total_invoices}
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <dt className="text-[#64748B]">Avg Days to Pay</dt>
                    <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                      {profile.avg_days_to_pay !== null ? `${profile.avg_days_to_pay}d` : "—"}
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <dt className="text-[#64748B]">Median Days</dt>
                    <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                      {profile.median_days_to_pay !== null ? `${profile.median_days_to_pay}d` : "—"}
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <dt className="text-[#64748B]">On-Time Rate</dt>
                    <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                      {profile.on_time_rate !== null
                        ? `${Math.round(profile.on_time_rate * 100)}%`
                        : "—"}
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                    <dt className="text-[#64748B]">Partial-Pay Rate</dt>
                    <dd className="tabular-nums mt-1 text-sm font-semibold text-[#0F172A]">
                      {profile.partial_payment_rate !== null
                        ? `${Math.round(profile.partial_payment_rate * 100)}%`
                        : "—"}
                    </dd>
                  </div>
                </dl>

                {profile.drift_explanation && (
                  <p className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5 text-xs text-[#475569]">
                    {profile.drift_explanation}
                  </p>
                )}

                <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                  <div className="rounded-md border border-[#E2E8F0] bg-white p-3">
                    <dt className="text-[#64748B]">Promise Reliability (Beta-smoothed)</dt>
                    <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                      {profile.promise_reliability
                        ? `${Math.round(profile.promise_reliability.reliability_score * 100)}%`
                        : "—"}
                      {profile.promise_reliability && (
                        <span className="ml-2 text-[11px] font-normal text-[#64748B]">
                          (n={profile.promise_reliability.sample_size} ·{" "}
                          {profile.promise_reliability.confidence} conf. ·{" "}
                          {profile.promise_reliability.broken_commitments} broken)
                        </span>
                      )}
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-white p-3">
                    <dt className="text-[#64748B]">Dispute Frequency</dt>
                    <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                      {profile.dispute_count ?? 0} total ·{" "}
                      <span
                        className={
                          (profile.active_dispute_count ?? 0) > 0
                            ? "text-[#DC2626]"
                            : "text-[#64748B]"
                        }
                      >
                        {profile.active_dispute_count ?? 0} active
                      </span>
                    </dd>
                  </div>
                  <div className="rounded-md border border-[#E2E8F0] bg-white p-3">
                    <dt className="text-[#64748B]">Concentration Risk (AR Share)</dt>
                    <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                      {profile.exposure_share_pct !== undefined
                        ? `${profile.exposure_share_pct.toFixed(1)}%`
                        : "—"}
                      {profile.data_sufficiency && (
                        <span className="ml-2 text-[11px] font-normal text-[#64748B] capitalize">
                          · {profile.data_sufficiency} data
                        </span>
                      )}
                    </dd>
                  </div>
                </dl>

                {Array.isArray(profile.suggested_reviews) &&
                  profile.suggested_reviews.length > 0 && (
                    <div className="rounded-md border border-[#BFDBFE] bg-[#EFF6FF] px-3.5 py-2.5 text-xs text-[#1E3A8A]">
                      <p className="font-semibold">Evidence-Backed Review Suggestions</p>
                      <ul className="mt-1 list-disc space-y-0.5 pl-4">
                        {profile.suggested_reviews.map((s, i) => (
                          <li key={i}>{s}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                {profile.settled_history.length > 0 && (
                  <div className="h-60 w-full" aria-label="Customer payment delay history chart">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={profile.settled_history}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                        <XAxis dataKey="invoice_number" tick={{ fontSize: 10, fill: "#64748B" }} />
                        <YAxis tick={{ fontSize: 11, fill: "#64748B" }} />
                        <Tooltip
                          contentStyle={{
                            borderRadius: 6,
                            border: "1px solid #E2E8F0",
                            fontSize: 12,
                          }}
                        />
                        <Bar
                          dataKey="delay_days"
                          name="Delay vs Due (days)"
                          fill="#2563EB"
                          radius={[3, 3, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            )}
          </div>
        </Card>
      </div>
    </WorkspaceLayout>
  );
}
