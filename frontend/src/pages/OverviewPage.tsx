import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  CheckSquare,
  FileSpreadsheet,
  Handshake,
  ListChecks,
  PlugZap,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, InsightPanel, KpiCard, SectionHeader } from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { ReceivablesOverview } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface ForecastSnapshot {
  total_expected_inflow?: string;
  total_upcoming_obligations?: string;
  projected_net_position?: string;
  liquidity_warnings?: Array<{ week: number; message: string }>;
  weekly_forecast?: Array<{
    week: number;
    label: string;
    expected_inflow: string;
    obligations: string;
  }>;
}

interface SummaryCounts {
  overdue_invoices_count?: number;
  open_promises_count?: number;
  broken_promises_count?: number;
  open_disputes_count?: number;
  pending_approvals_count?: number;
  open_tasks_count?: number;
}

interface DriftSnapshot {
  alert_count?: number;
}

interface RazorpayStatus {
  status?: string;
  status_label?: string;
  mode?: string;
}

interface AIStatus {
  configured?: boolean;
  provider?: string;
}

export function OverviewPage() {
  const overviewQuery = useQuery({
    queryKey: ["overview"],
    queryFn: () => apiRequest<ReceivablesOverview>("/api/v1/overview"),
  });

  const forecastQuery = useQuery({
    queryKey: ["cashiq-forecast", "expected"],
    queryFn: () =>
      apiRequest<ForecastSnapshot>("/api/v1/cashiq/forecast?horizon_weeks=12&scenario=expected"),
  });

  const summaryQuery = useQuery({
    queryKey: ["collections-summary"],
    queryFn: () => apiRequest<SummaryCounts>("/api/v1/collections/summary"),
  });

  const driftQuery = useQuery({
    queryKey: ["customeriq-alerts"],
    queryFn: () => apiRequest<DriftSnapshot>("/api/v1/customeriq/drift-alerts"),
  });

  const rzpQuery = useQuery({
    queryKey: ["recoveriq-config"],
    queryFn: () => apiRequest<RazorpayStatus>("/api/v1/recoveriq/config"),
  });

  const aiQuery = useQuery({
    queryKey: ["agentiq-status"],
    queryFn: () => apiRequest<AIStatus>("/api/v1/agentiq/status"),
  });

  const data = overviewQuery.data;
  const forecast = forecastQuery.data;
  const summary = summaryQuery.data;
  const driftCount =
    typeof driftQuery.data?.alert_count === "number" ? driftQuery.data.alert_count : 0;
  const hasForecast =
    Array.isArray(forecast?.weekly_forecast) && forecast.weekly_forecast.length > 0;
  const warnings = Array.isArray(forecast?.liquidity_warnings) ? forecast.liquidity_warnings : [];

  const buckets = Array.isArray(data?.aging_buckets) ? data.aging_buckets : [];

  const actionItems = [
    {
      label: "Pending Approvals",
      count:
        typeof summary?.pending_approvals_count === "number" ? summary.pending_approvals_count : 0,
      to: "/approvals",
      icon: CheckSquare,
      tone: "text-[#2563EB]",
    },
    {
      label: "Open Disputes",
      count: typeof summary?.open_disputes_count === "number" ? summary.open_disputes_count : 0,
      to: "/disputes",
      icon: AlertOctagon,
      tone: "text-[#DC2626]",
    },
    {
      label: "Active / Broken Promises",
      count:
        (typeof summary?.open_promises_count === "number" ? summary.open_promises_count : 0) +
        (typeof summary?.broken_promises_count === "number" ? summary.broken_promises_count : 0),
      to: "/promises",
      icon: Handshake,
      tone: "text-[#D97706]",
    },
    {
      label: "Behaviour Drift Alerts",
      count: driftCount,
      to: "/customeriq",
      icon: Activity,
      tone: "text-[#D97706]",
    },
    {
      label: "Open Tasks",
      count: typeof summary?.open_tasks_count === "number" ? summary.open_tasks_count : 0,
      to: "/collections",
      icon: ListChecks,
      tone: "text-[#0F172A]",
    },
  ];

  return (
    <WorkspaceLayout
      title="Receivables Overview"
      subtitle={
        data
          ? `Financial command centre · As of ${formatShortDate(data.as_of_date)} (${data.timezone})`
          : "Live aging, cash-flow outlook, and priority collections"
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/collections"
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
          >
            <ListChecks className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
            Action Centre
          </Link>
          <Link
            to="/imports"
            className="inline-flex items-center gap-1.5 rounded-md bg-[#2563EB] px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#1D4ED8] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
            Import Invoices
          </Link>
        </div>
      }
    >
      {overviewQuery.isLoading && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[1, 2, 3, 4].map((i) => (
              <div
                key={i}
                className="h-28 animate-pulse rounded-lg border border-[#E2E8F0] bg-white"
              />
            ))}
          </div>
          <SkeletonTable rows={5} cols={3} />
        </div>
      )}

      {overviewQuery.isError && (
        <ErrorBanner
          message={
            overviewQuery.error instanceof Error
              ? overviewQuery.error.message
              : "Failed to load receivables overview."
          }
          onRetry={() => overviewQuery.refetch()}
        />
      )}

      {data && (
        <div className="space-y-5">
          {/* Primary Financial KPIs */}
          <section
            aria-label="Key receivables metrics"
            className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
          >
            <KpiCard
              label="Total Outstanding"
              value={formatINR(data.total_outstanding)}
              meta={`${data.open_invoices_count} open invoices · ${data.total_customers} customers`}
            />
            <KpiCard
              label="Overdue Receivables"
              value={formatINR(data.total_overdue)}
              tone={Number(data.total_overdue) > 0 ? "danger" : "default"}
              meta={`${data.overdue_invoices_count} overdue bills requiring review`}
            />
            <KpiCard
              label="Collected (MTD)"
              value={formatINR(data.total_collected_mtd)}
              tone="success"
              meta={
                <span className="inline-flex items-center gap-1">
                  <CheckCircle2
                    className={`h-3.5 w-3.5 ${
                      data.aging_reconciled ? "text-[#16A34A]" : "text-[#DC2626]"
                    }`}
                    aria-hidden="true"
                  />
                  {data.aging_reconciled ? "Aging reconciled" : "Check reconciliation"}
                </span>
              }
            />
            <KpiCard
              label="Expected Receipts (12w)"
              value={
                forecast?.total_expected_inflow
                  ? formatINR(forecast.total_expected_inflow)
                  : formatINR(data.total_unallocated_payments)
              }
              tone="primary"
              meta={
                forecast?.total_expected_inflow
                  ? `Unallocated advances: ${formatINR(data.total_unallocated_payments)}`
                  : "Unallocated advances awaiting allocation"
              }
            />
          </section>

          {/* Liquidity Shortage Alert (when backed by real CashIQ forecast) */}
          {warnings.length > 0 && (
            <InsightPanel
              tone="danger"
              title={`Projected cash shortfall detected (${warnings.length} week${warnings.length > 1 ? "s" : ""})`}
              action={
                <Link
                  to="/cashiq"
                  className="inline-flex items-center gap-1 rounded-md border border-[#FECACA] bg-white px-3 py-1.5 text-xs font-medium text-[#991B1B] hover:bg-[#FEF2F2]"
                >
                  Open CashIQ
                  <ArrowRight className="h-3 w-3" aria-hidden="true" />
                </Link>
              }
            >
              {warnings[0]?.message}
            </InsightPanel>
          )}

          {/* Actionable Queue Strip */}
          <section
            aria-label="Actionable queues"
            className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5"
          >
            {actionItems.map(({ label, count, to, icon: Icon, tone }) => (
              <Link
                key={label}
                to={to}
                className="group flex items-center justify-between gap-2 rounded-lg border border-[#E2E8F0] bg-white px-3.5 py-3 shadow-subtle transition-colors hover:border-[#2563EB]"
              >
                <div className="min-w-0">
                  <p className="truncate text-[11px] font-medium text-[#64748B]">{label}</p>
                  <p
                    className={`tabular-nums mt-0.5 font-heading text-lg font-bold ${count > 0 ? tone : "text-[#94A3B8]"}`}
                  >
                    {count}
                  </p>
                </div>
                <Icon
                  className="h-4 w-4 shrink-0 text-[#94A3B8] transition-colors group-hover:text-[#2563EB]"
                  aria-hidden="true"
                />
              </Link>
            ))}
          </section>

          {data.open_invoices_count === 0 ? (
            <EmptyState
              title="No open invoices yet"
              description="Import a Tally, Zoho Books, or generic CSV/XLSX export—or create your first customer and invoice to see live aging buckets."
              action={
                <Link
                  to="/imports"
                  className="inline-flex items-center rounded-md bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                >
                  Import accounting export
                </Link>
              }
            />
          ) : (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
              {/* Aging Distribution Chart */}
              <Card className="lg:col-span-3">
                <SectionHeader
                  title="Receivables Aging Distribution (INR)"
                  description={`Evaluated in ${data.timezone} against open invoice balances.`}
                  actions={
                    <Link
                      to="/invoices"
                      className="text-xs font-medium text-[#2563EB] hover:text-[#1D4ED8]"
                    >
                      View invoices
                    </Link>
                  }
                />
                <div className="p-5">
                  <div className="h-64 w-full" aria-label="Aging distribution bar chart">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={buckets.map((b) => ({
                          label: b.label,
                          amount: Number(b.amount),
                        }))}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                        <XAxis dataKey="label" tick={{ fontSize: 11, fill: "#64748B" }} />
                        <YAxis
                          tick={{ fontSize: 11, fill: "#64748B" }}
                          tickFormatter={(v) => `₹${Math.round(Number(v) / 1000)}k`}
                        />
                        <Tooltip
                          formatter={(value: number) => [formatINR(value), "Outstanding"]}
                          contentStyle={{
                            borderRadius: 6,
                            border: "1px solid #E2E8F0",
                            fontSize: 12,
                          }}
                        />
                        <Bar dataKey="amount" fill="#2563EB" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </Card>

              {/* Aging Summary Table */}
              <Card className="lg:col-span-2">
                <SectionHeader
                  title="Aging Summary"
                  description="Exact ledger reconciliation by bucket"
                />
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-5 py-2.5">Bucket</th>
                      <th className="px-3 py-2.5 text-right">Bills</th>
                      <th className="px-5 py-2.5 text-right">Balance</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {buckets.map((bucket) => (
                      <tr key={bucket.bucket} className="hover:bg-[#F8FAFC]">
                        <td className="px-5 py-3 font-medium text-[#0F172A]">{bucket.label}</td>
                        <td className="tabular-nums px-3 py-3 text-right text-[#64748B]">
                          {bucket.invoice_count}
                        </td>
                        <td className="tabular-nums px-5 py-3 text-right font-semibold text-[#0F172A]">
                          {formatINR(bucket.amount)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </div>
          )}

          {/* Cash-Flow Snapshot + Integration Health */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            {hasForecast && (
              <Card className="lg:col-span-2">
                <SectionHeader
                  title="12-Week Cash-Flow Outlook (Expected)"
                  description="Probability-weighted receipts vs. recorded business obligations"
                  actions={
                    <Link
                      to="/cashiq"
                      className="inline-flex items-center gap-1 text-xs font-medium text-[#2563EB] hover:text-[#1D4ED8]"
                    >
                      Explore scenarios
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  }
                />
                <div className="p-5">
                  <div className="h-52 w-full" aria-label="12-week cash-flow outlook chart">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={(forecast?.weekly_forecast ?? []).map((w) => ({
                          label: w.label,
                          inflow: Number(w.expected_inflow),
                          obligations: Number(w.obligations),
                        }))}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                        <XAxis dataKey="label" tick={{ fontSize: 10, fill: "#64748B" }} />
                        <YAxis
                          tick={{ fontSize: 10, fill: "#64748B" }}
                          tickFormatter={(v) => `₹${Math.round(Number(v) / 1000)}k`}
                        />
                        <Tooltip
                          formatter={(val: number) => formatINR(val)}
                          contentStyle={{
                            borderRadius: 6,
                            border: "1px solid #E2E8F0",
                            fontSize: 12,
                          }}
                        />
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
                    </ResponsiveContainer>
                  </div>
                </div>
              </Card>
            )}

            <Card className={hasForecast ? "" : "lg:col-span-3"}>
              <SectionHeader
                title="Integration Health"
                description="Honest live backend connector status"
                actions={
                  <Link
                    to="/settings"
                    className="text-xs font-medium text-[#2563EB] hover:text-[#1D4ED8]"
                  >
                    Manage
                  </Link>
                }
              />
              <div className="divide-y divide-[#E2E8F0] px-5 py-1 text-xs">
                <div className="flex items-center justify-between gap-2 py-3">
                  <div className="flex items-center gap-2">
                    <PlugZap className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                    <span className="font-medium text-[#0F172A]">
                      Razorpay ({rzpQuery.data?.mode ?? "test"})
                    </span>
                  </div>
                  <StatusBadge status={rzpQuery.data?.status ?? "not_configured"} />
                </div>
                <div className="flex items-center justify-between gap-2 py-3">
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                    <span className="font-medium text-[#0F172A]">
                      AgentIQ LLM {aiQuery.data?.provider ? `(${aiQuery.data.provider})` : ""}
                    </span>
                  </div>
                  <StatusBadge
                    status={aiQuery.data?.configured ? "configured" : "not_configured"}
                  />
                </div>
                <div className="flex items-center justify-between gap-2 py-3">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                    <span className="font-medium text-[#0F172A]">Ledger Currency</span>
                  </div>
                  <span className="font-mono text-[11px] text-[#475569]">
                    {data.currency} · IST
                  </span>
                </div>
              </div>
            </Card>
          </div>
        </div>
      )}
    </WorkspaceLayout>
  );
}
