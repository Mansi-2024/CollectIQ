import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  CheckCircle2,
  CreditCard,
  FileSpreadsheet,
  Link2,
  MessageSquare,
  Target,
} from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, InsightPanel, KpiCard, SectionHeader } from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { LoadDemoWorkspaceCard } from "@/features/demo/DemoWorkspaceControls";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { AuditLogItem, ReceivablesOverview } from "@/types/api";
import { formatINR, formatINRCompact, formatShortDate } from "@/utils/format";

interface ForecastSnapshot {
  opening_cash?: string | null;
  opening_cash_status?: "provided" | "unknown";
  total_expected_inflow?: string;
  total_upcoming_obligations?: string;
  net_cash_movement?: string;
  projected_closing_balance?: string | null;
  projected_net_position?: string;
  peak_shortfall_amount?: string | null;
  peak_shortfall_date?: string | null;
  first_shortfall_date?: string | null;
  recommended_collection_deadline?: string | null;
  prediction_init_needed?: boolean;
  liquidity_warnings?: Array<{ week: number; message: string }>;
  movement_warnings?: Array<{ week: number; message: string }>;
  weekly_forecast?: Array<{
    week: number;
    label: string;
    expected_inflow: string;
    obligations: string;
    net_cash: string;
    closing_balance?: string | null;
  }>;
}

interface UnifiedActionItem {
  id: string;
  action_type: string;
  priority: string;
  customer_name: string;
  invoice_number: string | null;
  amount: string;
  reason: string;
  recommended_next_step: string;
  due_date: string;
  target_route: string;
}

interface UnifiedActionsResp {
  total_actions?: number;
  items?: UnifiedActionItem[];
}

const ACTION_LABEL_MAP: Record<string, string> = {
  dispute_review: "Review issue",
  approval_review: "Approve or decline",
  broken_promise: "Follow up",
  open_task: "Open task",
  behaviour_drift: "Check customer",
  high_risk_invoice: "Review invoice",
  cash_shortage: "Plan cash",
};

const ACTIVITY_LABELS: Record<string, string> = {
  "organization.registered": "Workspace created",
  "organization.profile_updated": "Business profile updated",
  "organization.data_exported": "Business data exported",
  "customer.created": "New customer added",
  "customer.updated": "Customer updated",
  "invoice.created": "Invoice added",
  "invoice.cancelled": "Invoice cancelled",
  "payment.recorded": "Payment recorded",
  "payment.reversed": "Payment reversed",
  "bank_reconciliation.confirmed": "Bank payment matched",
  "dispute.created": "Payment issue logged",
  "dispute.updated": "Payment issue updated",
  "promise.created": "Payment promise recorded",
  "approval_request.created": "Action queued for approval",
  "approval_request.approved_and_executed": "Action approved",
  "approval_request.rejected": "Action declined",
  "cashflow_obligation.created": "Upcoming expense added",
  "cashflow_obligation.updated": "Upcoming expense updated",
  "cash_rescue.actions_approved": "Shortfall tasks added",
  "demo.workspace_seeded": "Sample workspace loaded",
};

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function getDaysOverdue(dueIso: string, asOfIso: string): number {
  const due = new Date(`${dueIso}T00:00:00`).getTime();
  const ref = new Date(`${asOfIso}T00:00:00`).getTime();
  if (Number.isNaN(due) || Number.isNaN(ref)) return 0;
  return Math.max(0, Math.round((ref - due) / 86_400_000));
}

export function OverviewPage() {
  const { user, organization, canWrite } = useAuth();
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();
  const initializedForOrg = useRef<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["overview", orgId],
    queryFn: () => apiRequest<ReceivablesOverview>("/api/v1/overview"),
  });

  const forecastQuery = useQuery({
    queryKey: ["cashiq-forecast", orgId, "expected"],
    queryFn: () =>
      apiRequest<ForecastSnapshot>("/api/v1/cashiq/forecast?horizon_weeks=12&scenario=expected"),
  });

  const actionsQuery = useQuery({
    queryKey: ["home-priorities", orgId],
    queryFn: () => apiRequest<UnifiedActionsResp>("/api/v1/action-centre"),
  });

  const activityQuery = useQuery({
    queryKey: ["recent-activity", orgId],
    queryFn: () => apiRequest<AuditLogItem[]>("/api/v1/audit-logs?limit=6"),
  });

  const data = overviewQuery.data;
  const forecast = forecastQuery.data;

  // Idempotent background prediction initialization (never mutates ledger; runs once per org)
  useEffect(() => {
    if (
      !forecast?.prediction_init_needed ||
      orgId === "none" ||
      initializedForOrg.current === orgId
    ) {
      return;
    }
    initializedForOrg.current = orgId;
    apiRequest<{ scored_count?: number }>("/api/v1/predictiq/initialize", { method: "POST" })
      .then((res) => {
        if ((res.scored_count ?? 0) > 0) {
          queryClient.invalidateQueries({ queryKey: ["cashiq-forecast", orgId] });
          queryClient.invalidateQueries({ queryKey: ["home-priorities", orgId] });
          queryClient.invalidateQueries({ queryKey: ["predictiq-risk"] });
        }
      })
      .catch(() => {
        // Honest fallback: historical averages remain displayed
      });
  }, [forecast?.prediction_init_needed, orgId, queryClient]);
  const weekly = Array.isArray(forecast?.weekly_forecast) ? forecast.weekly_forecast : [];
  const expectedThisWeek = weekly[0]?.expected_inflow ?? null;
  const shortfallWarnings = Array.isArray(forecast?.liquidity_warnings)
    ? forecast.liquidity_warnings
    : [];
  const primaryShortfall = shortfallWarnings[0] as
    | {
        week: number;
        message: string;
        first_shortfall_amount?: string;
        first_shortfall_date?: string;
        date?: string;
        shortfall_amount?: string;
      }
    | undefined;
  const plannerShortfallUrl = primaryShortfall
    ? `/cashiq?tab=planner&target_amount=${encodeURIComponent(
        primaryShortfall.first_shortfall_amount ?? primaryShortfall.shortfall_amount ?? "",
      )}&deadline=${encodeURIComponent(
        primaryShortfall.first_shortfall_date ?? primaryShortfall.date ?? "",
      )}&purpose=cash_shortfall&is_net_gap=true`
    : "/cashiq?tab=planner";
  const movementWarnings = Array.isArray(forecast?.movement_warnings)
    ? forecast.movement_warnings
    : [];
  const priorities = Array.isArray(actionsQuery.data?.items)
    ? actionsQuery.data.items.slice(0, 5)
    : [];
  const totalPriorities = actionsQuery.data?.total_actions ?? priorities.length;
  const recentLogs = Array.isArray(activityQuery.data) ? activityQuery.data.slice(0, 6) : [];
  const firstName = (user?.full_name ?? "there").split(" ")[0];
  const hasAvailableCash =
    organization?.available_cash !== null &&
    organization?.available_cash !== undefined &&
    organization?.available_cash !== "";

  return (
    <WorkspaceLayout
      title={`${getGreeting()}, ${firstName}`}
      subtitle={
        data
          ? `${organization?.name ?? "Your business"} · Updated ${formatShortDate(data.as_of_date)}`
          : (organization?.name ?? "Your daily receivables and cash overview")
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/cashiq?tab=planner"
            className="inline-flex items-center gap-1.5 rounded-md border border-[#BFDBFE] bg-[#EFF6FF] px-3 py-2 text-xs font-semibold text-[#1D4ED8] transition-colors hover:bg-[#DBEAFE]"
          >
            <Target className="h-3.5 w-3.5" aria-hidden="true" />
            Plan a collection goal
          </Link>
          {canWrite && (
            <Link
              to="/imports"
              className="inline-flex items-center gap-1.5 rounded-md bg-[#2563EB] px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#1E40AF] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" aria-hidden="true" />
              Import invoices
            </Link>
          )}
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
          <SkeletonTable rows={5} cols={4} />
        </div>
      )}

      {overviewQuery.isError && (
        <ErrorBanner
          message="We could not load your business overview. Please check your connection and retry."
          onRetry={() => overviewQuery.refetch()}
        />
      )}

      {data && (
        <div className="space-y-5">
          {/* 4 Primary Financial Summary Metrics (2-col compact on mobile, exact full on sm+) */}
          <section
            aria-label="Financial summary"
            className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4"
          >
            <KpiCard
              label="Total outstanding"
              value={
                <span title={formatINR(data.total_outstanding)}>
                  <span className="sm:hidden">{formatINRCompact(data.total_outstanding)}</span>
                  <span className="hidden sm:inline">{formatINR(data.total_outstanding)}</span>
                </span>
              }
              meta={`Actual · ${data.open_invoices_count} open invoices`}
            />
            <KpiCard
              label="Overdue payments"
              value={
                <span title={formatINR(data.total_overdue)}>
                  <span className="sm:hidden">{formatINRCompact(data.total_overdue)}</span>
                  <span className="hidden sm:inline">{formatINR(data.total_overdue)}</span>
                </span>
              }
              tone={Number(data.total_overdue) > 0 ? "danger" : "default"}
              meta={`Actual · ${data.overdue_invoices_count} overdue bills`}
            />
            <KpiCard
              label="Expected this week"
              value={
                forecastQuery.isLoading ? (
                  "Loading…"
                ) : forecastQuery.isError ? (
                  "Unavailable"
                ) : expectedThisWeek !== null ? (
                  <span title={formatINR(expectedThisWeek)}>
                    <span className="sm:hidden">{formatINRCompact(expectedThisWeek)}</span>
                    <span className="hidden sm:inline">{formatINR(expectedThisWeek)}</span>
                  </span>
                ) : (
                  "—"
                )
              }
              tone="primary"
              meta={
                forecastQuery.isLoading
                  ? "Calculating timing estimate"
                  : forecastQuery.isError
                    ? "Could not load estimate"
                    : expectedThisWeek !== null
                      ? "Estimate · payment timing"
                      : "Add invoices for estimate"
              }
            />
            <KpiCard
              label="Available cash"
              value={
                hasAvailableCash ? (
                  <span title={formatINR(organization?.available_cash)}>
                    <span className="sm:hidden">
                      {formatINRCompact(organization?.available_cash)}
                    </span>
                    <span className="hidden sm:inline">
                      {formatINR(organization?.available_cash)}
                    </span>
                  </span>
                ) : (
                  "Not set"
                )
              }
              tone={hasAvailableCash ? "default" : "warning"}
              meta={
                hasAvailableCash ? (
                  "Recorded balance"
                ) : (
                  <Link to="/cashiq" className="font-medium text-[#2563EB] hover:underline">
                    Enter balance in Cash Flow
                  </Link>
                )
              }
            />
          </section>

          {/* Contextual Cash Shortfall Alert — restrained amber treatment */}
          {shortfallWarnings.length > 0 ? (
            <InsightPanel
              tone="warning"
              title="You may run short of cash"
              action={
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to={plannerShortfallUrl}
                    className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-[#FCD34D] bg-white px-3 py-1.5 text-xs font-medium text-[#92400E] hover:bg-[#FFFBEB]"
                  >
                    Plan collection
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                  <Link
                    to="/cashiq"
                    className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-medium text-[#475569] hover:text-[#0F172A]"
                  >
                    View cash flow
                  </Link>
                </div>
              }
            >
              {shortfallWarnings[0]?.message} Review overdue invoices and upcoming expenses to plan
              ahead.
            </InsightPanel>
          ) : (
            movementWarnings.length > 0 && (
              <InsightPanel
                tone="info"
                title="Upcoming expenses exceed collections this week"
                action={
                  <Link
                    to="/cashiq"
                    className="inline-flex items-center gap-1 rounded-md border border-[#BFDBFE] bg-white px-3 py-1.5 text-xs font-medium text-[#1E40AF] hover:bg-[#EFF6FF]"
                  >
                    View cash flow
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </Link>
                }
              >
                {movementWarnings[0]?.message}
              </InsightPanel>
            )
          )}

          {data.open_invoices_count > 0 && !organization?.is_demo && (
            <LoadDemoWorkspaceCard compact />
          )}

          {data.open_invoices_count === 0 ? (
            <div className="space-y-4">
              <EmptyState
                title="No open invoices yet"
                description="Import a TallyPrime, Zoho Books, Excel, or CSV file—or add your first customer and invoice to track overdue payments and cash flow."
                action={
                  <Link
                    to="/imports"
                    className="inline-flex items-center rounded-md bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1E40AF]"
                  >
                    Import invoices
                  </Link>
                }
              />
              <LoadDemoWorkspaceCard />
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
              {/* Today's Priorities */}
              <Card className="lg:col-span-2">
                <SectionHeader
                  title="Today's priorities"
                  description="Most important customers and bills to review next."
                  actions={
                    <Link
                      to="/collections"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-[#2563EB] hover:text-[#1E40AF]"
                    >
                      {actionsQuery.isLoading ? "Loading…" : `View all (${totalPriorities})`}
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  }
                />
                {actionsQuery.isLoading ? (
                  <div className="p-5">
                    <SkeletonTable rows={4} cols={4} />
                  </div>
                ) : actionsQuery.isError ? (
                  <div className="p-5">
                    <ErrorBanner
                      message="Could not load today's priorities."
                      onRetry={() => actionsQuery.refetch()}
                    />
                  </div>
                ) : priorities.length === 0 ? (
                  <div className="px-5 py-8 text-center text-xs text-[#64748B]">
                    You are all caught up. No urgent follow-ups right now.
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[600px] text-left text-xs">
                      <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                        <tr>
                          <th className="px-5 py-2.5">Customer &amp; reason</th>
                          <th className="px-3 py-2.5 text-right">Amount</th>
                          <th className="px-3 py-2.5 text-right">Overdue</th>
                          <th className="px-5 py-2.5 text-right">Next step</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E2E8F0]">
                        {priorities.map((item) => {
                          const dpd = getDaysOverdue(item.due_date, data.as_of_date);
                          return (
                            <tr key={item.id} className="hover:bg-[#F8FAFC]">
                              <td className="px-5 py-3">
                                <p className="font-semibold text-[#0F172A]">
                                  {item.customer_name}
                                  {item.invoice_number && (
                                    <span className="ml-2 font-mono text-[11px] font-normal text-[#64748B]">
                                      {item.invoice_number}
                                    </span>
                                  )}
                                </p>
                                <p className="mt-0.5 line-clamp-1 text-[11px] text-[#64748B]">
                                  {item.reason}
                                </p>
                              </td>
                              <td className="tabular-nums px-3 py-3 text-right font-semibold text-[#0F172A]">
                                {Number(item.amount) > 0 ? formatINR(item.amount) : "—"}
                              </td>
                              <td className="tabular-nums px-3 py-3 text-right">
                                {dpd > 0 ? (
                                  <StatusBadge status="overdue" label={`${dpd}d overdue`} />
                                ) : (
                                  <span className="text-[#94A3B8]">—</span>
                                )}
                              </td>
                              <td className="px-5 py-3 text-right">
                                <Link
                                  to={item.target_route}
                                  className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1 text-[11px] font-medium text-[#2563EB] hover:border-[#2563EB] hover:bg-[#EFF6FF]"
                                >
                                  {ACTION_LABEL_MAP[item.action_type] === "Approve or decline"
                                    ? "Review"
                                    : (ACTION_LABEL_MAP[item.action_type] ?? "Review")}
                                </Link>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>

              {/* Quick Actions */}
              <Card>
                <SectionHeader
                  title="Quick actions"
                  description="Jump straight into everyday tasks."
                />
                <div className="divide-y divide-[#E2E8F0] px-5 py-1 text-xs">
                  {canWrite && (
                    <Link
                      to="/imports"
                      className="flex items-center justify-between gap-3 py-3 hover:text-[#2563EB]"
                    >
                      <span className="flex items-center gap-2.5 font-medium text-[#0F172A]">
                        <FileSpreadsheet className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                        Import invoices
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-[#94A3B8]" aria-hidden="true" />
                    </Link>
                  )}
                  <Link
                    to="/check-before-selling"
                    className="flex items-center justify-between gap-3 py-3 hover:text-[#2563EB]"
                  >
                    <span className="flex items-center gap-2.5 font-medium text-[#0F172A]">
                      <Target className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                      Check a new order
                    </span>
                    <ArrowRight className="h-3.5 w-3.5 text-[#94A3B8]" aria-hidden="true" />
                  </Link>
                  {canWrite && (
                    <Link
                      to="/payments"
                      className="flex items-center justify-between gap-3 py-3 hover:text-[#2563EB]"
                    >
                      <span className="flex items-center gap-2.5 font-medium text-[#0F172A]">
                        <CreditCard className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                        Record payment
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-[#94A3B8]" aria-hidden="true" />
                    </Link>
                  )}
                  <Link
                    to="/agentiq"
                    className="flex items-center justify-between gap-3 py-3 hover:text-[#2563EB]"
                  >
                    <span className="flex items-center gap-2.5 font-medium text-[#0F172A]">
                      <MessageSquare className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                      Analyse customer message
                    </span>
                    <ArrowRight className="h-3.5 w-3.5 text-[#94A3B8]" aria-hidden="true" />
                  </Link>
                  {canWrite && (
                    <Link
                      to="/recoveriq"
                      className="flex items-center justify-between gap-3 py-3 hover:text-[#2563EB]"
                    >
                      <span className="flex items-center gap-2.5 font-medium text-[#0F172A]">
                        <Link2 className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
                        Create payment link
                      </span>
                      <ArrowRight className="h-3.5 w-3.5 text-[#94A3B8]" aria-hidden="true" />
                    </Link>
                  )}
                </div>
                <div className="border-t border-[#E2E8F0] px-5 py-3 text-[11px] text-[#64748B]">
                  <span className="inline-flex items-center gap-1.5">
                    <CheckCircle2
                      className={`h-3.5 w-3.5 ${
                        data.aging_reconciled ? "text-[#16A34A]" : "text-[#B45309]"
                      }`}
                      aria-hidden="true"
                    />
                    {data.aging_reconciled
                      ? "All invoice balances match recorded payments."
                      : "Please review balance matching in Reports."}
                  </span>
                </div>
              </Card>
            </div>
          )}

          {/* Cash Flow Outlook + Recent Activity */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            {weekly.length > 0 && (
              <Card className="lg:col-span-2">
                <SectionHeader
                  title="Cash flow outlook"
                  description="Expected collections (estimate) vs. upcoming expenses."
                  actions={
                    <Link
                      to="/cashiq"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-[#2563EB] hover:text-[#1E40AF]"
                    >
                      Open cash flow
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  }
                />
                <div className="p-5">
                  <div className="h-56 w-full" aria-label="Cash flow outlook chart">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={weekly.map((w) => ({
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
                          name="Expected collections"
                          fill="#2563EB"
                          radius={[3, 3, 0, 0]}
                        />
                        <Bar
                          dataKey="obligations"
                          name="Upcoming expenses"
                          fill="#0F172A"
                          radius={[3, 3, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </Card>
            )}

            <Card className={weekly.length > 0 ? "" : "lg:col-span-3"}>
              <SectionHeader
                title="Recent activity"
                description="Latest recorded updates in your workspace."
                actions={
                  <Link
                    to="/audit-logs"
                    className="text-xs font-medium text-[#2563EB] hover:text-[#1E40AF]"
                  >
                    View all
                  </Link>
                }
              />
              {activityQuery.isLoading ? (
                <div className="space-y-2.5 p-5" aria-busy="true">
                  {[1, 2, 3, 4].map((i) => (
                    <div key={i} className="h-4 animate-pulse rounded bg-[#F1F5F9]" />
                  ))}
                </div>
              ) : activityQuery.isError ? (
                <div className="p-5">
                  <ErrorBanner
                    message="Could not load recent activity."
                    onRetry={() => activityQuery.refetch()}
                  />
                </div>
              ) : recentLogs.length === 0 ? (
                <p className="px-5 py-6 text-xs text-[#64748B]">No activity recorded yet.</p>
              ) : (
                <ul className="divide-y divide-[#E2E8F0] px-5 py-1 text-xs">
                  {recentLogs.map((entry) => (
                    <li key={entry.id} className="flex items-center justify-between gap-2 py-2.5">
                      <span className="truncate font-medium text-[#0F172A]">
                        {ACTIVITY_LABELS[entry.action] ?? "Workspace updated"}
                      </span>
                      <span className="shrink-0 text-[11px] text-[#64748B]">
                        {formatShortDate(entry.created_at)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </div>
      )}
    </WorkspaceLayout>
  );
}
