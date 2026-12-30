import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, FileText, History, Scale } from "lucide-react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, KpiCard, SectionHeader } from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { REPORTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { ErrorBanner, SkeletonTable } from "@/components/ui/States";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { ReceivablesOverview } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface SummaryResp {
  overdue_invoices_count?: number;
  open_promises_count?: number;
  broken_promises_count?: number;
  open_disputes_count?: number;
  pending_approvals_count?: number;
  open_tasks_count?: number;
}

export function ReportsPage() {
  const overviewQuery = useQuery({
    queryKey: ["overview"],
    queryFn: () => apiRequest<ReceivablesOverview>("/api/v1/overview"),
  });

  const summaryQuery = useQuery({
    queryKey: ["collections-summary"],
    queryFn: () => apiRequest<SummaryResp>("/api/v1/collections/summary"),
  });

  const data = overviewQuery.data;
  const summary = summaryQuery.data;
  const buckets = Array.isArray(data?.aging_buckets) ? data.aging_buckets : [];

  return (
    <WorkspaceLayout
      title="Reports"
      subtitle="Ageing breakdowns, collection summary, payment rights, and workspace activity"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Reports" }]}
    >
      <SectionSubNav ariaLabel="Reports sections" items={REPORTS_SUBNAV} />

      {overviewQuery.isLoading && <SkeletonTable rows={5} cols={3} />}
      {overviewQuery.isError && (
        <ErrorBanner
          message="Could not load report data. Please try again."
          onRetry={() => overviewQuery.refetch()}
        />
      )}

      {data && (
        <div className="space-y-5">
          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label="Total outstanding"
              value={formatINR(data.total_outstanding)}
              meta={`${data.open_invoices_count} open invoices`}
            />
            <KpiCard
              label="Overdue payments"
              value={formatINR(data.total_overdue)}
              tone={Number(data.total_overdue) > 0 ? "danger" : "default"}
              meta={`${data.overdue_invoices_count} overdue bills`}
            />
            <KpiCard
              label="Collected this month"
              value={formatINR(data.total_collected_mtd)}
              tone="success"
              meta={
                <span className="inline-flex items-center gap-1">
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#16A34A]" aria-hidden="true" />
                  {data.aging_reconciled ? "Balances match ledger" : "Needs review"}
                </span>
              }
            />
            <KpiCard
              label="Follow-up status"
              value={`${summary?.open_tasks_count ?? 0} open`}
              meta={`${summary?.open_disputes_count ?? 0} issues · ${summary?.broken_promises_count ?? 0} missed promises`}
            />
          </section>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <SectionHeader
                title="Overdue ageing breakdown"
                description={`Open balances grouped by days past due as of ${formatShortDate(data.as_of_date)}.`}
              />
              <div className="p-5">
                {buckets.length === 0 ? (
                  <p className="py-10 text-center text-xs text-[#64748B]">
                    No open invoices yet. Import invoices to see your ageing report.
                  </p>
                ) : (
                  <div className="h-64 w-full">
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
                          formatter={(value: number) => [formatINR(value), "Balance"]}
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
                )}
              </div>
            </Card>

            <Card className="lg:col-span-2">
              <SectionHeader
                title="Ageing summary table"
                description="Exact balances from recorded invoices and payments"
              />
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-5 py-2.5">Period</th>
                    <th className="px-3 py-2.5 text-right">Bills</th>
                    <th className="px-5 py-2.5 text-right">Balance</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {buckets.map((b) => (
                    <tr key={b.bucket} className="hover:bg-[#F8FAFC]">
                      <td className="px-5 py-3 font-medium text-[#0F172A]">{b.label}</td>
                      <td className="tabular-nums px-3 py-3 text-right text-[#64748B]">
                        {b.invoice_count}
                      </td>
                      <td className="tabular-nums px-5 py-3 text-right font-semibold text-[#0F172A]">
                        {formatINR(b.amount)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>

          <section className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Link
              to="/invoices"
              className="group rounded-lg border border-[#E2E8F0] bg-white p-4 transition-colors hover:border-[#2563EB]"
            >
              <FileText className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
              <h3 className="mt-2 font-heading text-sm font-semibold text-[#0F172A]">
                Invoice ledger
              </h3>
              <p className="mt-1 text-xs text-[#64748B]">
                Review overdue bills, credit notes, and payment risk for each invoice.
              </p>
              <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-[#2563EB]">
                Open invoices <ArrowRight className="h-3 w-3" aria-hidden="true" />
              </span>
            </Link>
            <Link
              to="/msme-protection"
              className="group rounded-lg border border-[#E2E8F0] bg-white p-4 transition-colors hover:border-[#2563EB]"
            >
              <Scale className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
              <h3 className="mt-2 font-heading text-sm font-semibold text-[#0F172A]">
                Payment rights
              </h3>
              <p className="mt-1 text-xs text-[#64748B]">
                Check statutory 45-day payment deadlines and indicative delayed-payment interest.
              </p>
              <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-[#2563EB]">
                Check rights <ArrowRight className="h-3 w-3" aria-hidden="true" />
              </span>
            </Link>
            <Link
              to="/audit-logs"
              className="group rounded-lg border border-[#E2E8F0] bg-white p-4 transition-colors hover:border-[#2563EB]"
            >
              <History className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
              <h3 className="mt-2 font-heading text-sm font-semibold text-[#0F172A]">
                Activity log
              </h3>
              <p className="mt-1 text-xs text-[#64748B]">
                See every invoice, payment, approval, and workspace action in chronological order.
              </p>
              <span className="mt-3 inline-flex items-center gap-1 text-xs font-medium text-[#2563EB]">
                View activity <ArrowRight className="h-3 w-3" aria-hidden="true" />
              </span>
            </Link>
          </section>
        </div>
      )}
    </WorkspaceLayout>
  );
}
