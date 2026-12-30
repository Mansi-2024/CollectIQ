import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Download, FileText, History, Scale, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  Button,
  Card,
  Input,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  Tabs,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { REPORTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest, getStoredToken } from "@/services/api";
import type { CustomerItem, PaginatedResponse } from "@/types/api";
import { appEnv } from "@/utils/env";
import { formatINR, formatShortDate } from "@/utils/format";

type ReportType = "receivables" | "aging" | "customers" | "collections";

interface ReportResponse {
  report_type: ReportType;
  as_of_date: string;
  date_filter_basis: "invoice_date" | "payment_date";
  summary: Record<string, string | number>;
  columns: Array<{ key: string; label: string }>;
  rows: Array<Record<string, string | number>>;
  buckets: Array<{ bucket: string; label: string; invoice_count: number; amount: string }>;
}

const MONEY_COLS = new Set([
  "total_amount",
  "paid_amount",
  "outstanding_amount",
  "overdue_amount",
  "amount",
  "unallocated_amount",
]);

const RIGHT_COLS = new Set([
  ...MONEY_COLS,
  "days_overdue",
  "invoice_count",
  "open_invoices",
  "overdue_invoices",
]);

export function ReportsPage() {
  const { organization } = useAuth();
  const orgId = organization?.id ?? "none";

  const [reportType, setReportType] = useState<ReportType>("receivables");
  const [customerId, setCustomerId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [statusFilter, setStatusFilter] = useState("open");
  const [exportErr, setExportErr] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const queryParams = new URLSearchParams({ report_type: reportType });
  if (customerId) queryParams.set("customer_id", customerId);
  if (dateFrom) queryParams.set("date_from", dateFrom);
  if (dateTo) queryParams.set("date_to", dateTo);
  if (reportType === "receivables") queryParams.set("status", statusFilter);

  const customersQuery = useQuery({
    queryKey: ["reports-customers", orgId],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
  });

  const reportQuery = useQuery({
    queryKey: ["reports-data", orgId, reportType, customerId, dateFrom, dateTo, statusFilter],
    queryFn: () => apiRequest<ReportResponse>(`/api/v1/reports?${queryParams.toString()}`),
  });

  const hasFilters = Boolean(
    customerId || dateFrom || dateTo || (reportType === "receivables" && statusFilter !== "open"),
  );

  function clearFilters() {
    setCustomerId("");
    setDateFrom("");
    setDateTo("");
    setStatusFilter("open");
    setExportErr(null);
  }

  async function handleExportCsv() {
    setExporting(true);
    setExportErr(null);
    try {
      const token = getStoredToken();
      const base = appEnv.VITE_API_BASE_URL.replace(/\/$/, "");
      const res = await fetch(`${base}/api/v1/reports/export.csv?${queryParams.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        throw new Error("Could not export report CSV. Please try again.");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const dateStr = reportQuery.data?.as_of_date ?? new Date().toISOString().slice(0, 10);
      a.download = `collectiq_${reportType}_${dateStr}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportErr(err instanceof Error ? err.message : "Could not export report CSV.");
    } finally {
      setExporting(false);
    }
  }

  const data = reportQuery.data;
  const sum = data?.summary ?? {};
  const buckets = data?.buckets ?? [];
  const rows = data?.rows ?? [];

  return (
    <WorkspaceLayout
      title="Reports"
      subtitle="Filter receivables, overdue ageing, customer balances, and payment collections."
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Reports" }]}
      actions={
        <Button
          variant="primary"
          size="md"
          disabled={exporting || reportQuery.isLoading || rows.length === 0}
          onClick={handleExportCsv}
        >
          <Download className="h-3.5 w-3.5" aria-hidden="true" />
          {exporting ? "Exporting…" : "Export CSV"}
        </Button>
      }
    >
      <SectionSubNav ariaLabel="Reports sections" items={REPORTS_SUBNAV} />

      <div className="space-y-5">
        <Tabs<ReportType>
          ariaLabel="Report type"
          value={reportType}
          onChange={setReportType}
          tabs={[
            { id: "receivables", label: "Outstanding receivables" },
            { id: "aging", label: "Overdue ageing" },
            { id: "customers", label: "Customer balances" },
            { id: "collections", label: "Payment collections" },
          ]}
        />

        {/* Filter Bar */}
        <Card className="p-4">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-full sm:w-56">
              <label
                htmlFor="rep-customer"
                className="mb-1 block text-[11px] font-medium text-[#64748B]"
              >
                Customer
              </label>
              <Select
                id="rep-customer"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                className="py-1.5 text-xs"
              >
                <option value="">All customers</option>
                {(customersQuery.data?.items ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name}
                  </option>
                ))}
              </Select>
            </div>

            <div className="w-full sm:w-40">
              <label
                htmlFor="rep-from"
                className="mb-1 block text-[11px] font-medium text-[#64748B]"
              >
                {reportType === "collections" ? "Payment from" : "Invoice date from"}
              </label>
              <Input
                id="rep-from"
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="py-1.5 text-xs"
              />
            </div>

            <div className="w-full sm:w-40">
              <label htmlFor="rep-to" className="mb-1 block text-[11px] font-medium text-[#64748B]">
                {reportType === "collections" ? "Payment to" : "Invoice date to"}
              </label>
              <Input
                id="rep-to"
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="py-1.5 text-xs"
              />
            </div>

            {reportType === "receivables" && (
              <div className="w-full sm:w-36">
                <label
                  htmlFor="rep-status"
                  className="mb-1 block text-[11px] font-medium text-[#64748B]"
                >
                  Status
                </label>
                <Select
                  id="rep-status"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="py-1.5 text-xs"
                >
                  <option value="open">Open</option>
                  <option value="overdue">Overdue</option>
                  <option value="paid">Paid</option>
                  <option value="cancelled">Cancelled</option>
                  <option value="all">All</option>
                </Select>
              </div>
            )}

            {hasFilters && (
              <Button variant="ghost" size="sm" onClick={clearFilters} className="mb-0.5">
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                Clear filters
              </Button>
            )}
          </div>
          <p className="mt-2.5 text-[11px] text-[#64748B]">
            {reportType === "collections"
              ? "Date filters apply to recorded payment dates."
              : "Date filters apply to invoice issue dates (current ledger balances shown, not historical as-of reconstruction)."}{" "}
            CSV exports include all matching rows in UTF-8 format with formula protection.
          </p>
        </Card>

        {exportErr && <ErrorBanner message={exportErr} onRetry={handleExportCsv} />}
        {reportQuery.isLoading && <SkeletonTable rows={6} cols={5} />}
        {reportQuery.isError && (
          <ErrorBanner
            message="Could not load report data. Please try again."
            onRetry={() => reportQuery.refetch()}
          />
        )}

        {data && (
          <>
            {/* KPI Summary Row */}
            <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {reportType === "collections" ? (
                <>
                  <KpiCard
                    label="Recorded payments"
                    value={String(sum.record_count ?? 0)}
                    meta={`As of ${formatShortDate(data.as_of_date)}`}
                  />
                  <KpiCard
                    label="Total collected"
                    value={formatINR(String(sum.total_collected ?? "0"))}
                    tone="success"
                    meta="Excludes reversed entries"
                  />
                  <KpiCard
                    label="Unallocated advances"
                    value={formatINR(String(sum.total_unallocated ?? "0"))}
                    tone="primary"
                    meta="Ready to match against bills"
                  />
                  <KpiCard
                    label="Export ready"
                    value={`${rows.length} row(s)`}
                    meta="Full filtered dataset in CSV"
                  />
                </>
              ) : (
                <>
                  <KpiCard
                    label="Matching records"
                    value={String(sum.record_count ?? 0)}
                    meta={`As of ${formatShortDate(data.as_of_date)}`}
                  />
                  <KpiCard
                    label="Total outstanding"
                    value={formatINR(String(sum.total_outstanding ?? "0"))}
                    meta="Current open balance"
                  />
                  <KpiCard
                    label="Overdue balance"
                    value={formatINR(String(sum.total_overdue ?? "0"))}
                    tone={Number(sum.total_overdue ?? 0) > 0 ? "danger" : "default"}
                    meta="Past due date"
                  />
                  <KpiCard
                    label={reportType === "receivables" ? "Total billed" : "Export ready"}
                    value={
                      reportType === "receivables"
                        ? formatINR(String(sum.total_billed ?? "0"))
                        : `${rows.length} row(s)`
                    }
                    meta={
                      reportType === "receivables"
                        ? `Paid: ${formatINR(String(sum.total_paid ?? "0"))}`
                        : "Full filtered dataset in CSV"
                    }
                  />
                </>
              )}
            </section>

            {/* Chart for Ageing */}
            {reportType === "aging" && buckets.length > 0 && (
              <Card>
                <SectionHeader
                  title="Overdue ageing breakdown"
                  description={`Open balances grouped by days past due as of ${formatShortDate(data.as_of_date)}.`}
                />
                <div className="p-5">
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
                            borderRadius: 8,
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
            )}

            {/* Dynamic Report Table */}
            {rows.length === 0 ? (
              <EmptyState
                title="No matching records"
                description="Try clearing or adjusting your customer, date, or status filters."
                action={
                  hasFilters ? (
                    <Button variant="secondary" size="sm" onClick={clearFilters}>
                      Clear filters
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <TableShell>
                <table className="w-full min-w-[760px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      {data.columns.map((col) => (
                        <th
                          key={col.key}
                          className={`px-4 py-3 ${RIGHT_COLS.has(col.key) ? "text-right" : ""}`}
                        >
                          {col.label}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {rows.map((row, idx) => (
                      <tr
                        key={String(row.id ?? row.customer_id ?? row.bucket ?? idx)}
                        className="hover:bg-[#F8FAFC]"
                      >
                        {data.columns.map((col) => {
                          const raw = row[col.key];
                          if (MONEY_COLS.has(col.key)) {
                            return (
                              <td
                                key={col.key}
                                className="tabular-nums px-4 py-3 text-right font-medium text-[#0F172A]"
                              >
                                {formatINR(String(raw ?? "0"))}
                              </td>
                            );
                          }
                          if (col.key === "source_label") {
                            const isSim = Boolean(row.is_simulated);
                            return (
                              <td key={col.key} className="px-4 py-3">
                                {isSim ? (
                                  <span className="inline-flex rounded border border-[#FCD34D] bg-[#FFFBEB] px-2 py-0.5 text-[11px] font-semibold text-[#B45309]">
                                    Simulated (Demo)
                                  </span>
                                ) : (
                                  <span className="text-[#475569]">Recorded</span>
                                )}
                              </td>
                            );
                          }
                          if (col.key === "status") {
                            return (
                              <td key={col.key} className="px-4 py-3">
                                <StatusBadge
                                  status={String(raw ?? "")}
                                  label={String(raw ?? "").replace(/_/g, " ")}
                                />
                              </td>
                            );
                          }
                          if (
                            col.key === "invoice_date" ||
                            col.key === "due_date" ||
                            col.key === "payment_date"
                          ) {
                            return (
                              <td key={col.key} className="px-4 py-3 text-[#475569]">
                                {formatShortDate(String(raw ?? ""))}
                              </td>
                            );
                          }
                          return (
                            <td
                              key={col.key}
                              className={`px-4 py-3 ${
                                RIGHT_COLS.has(col.key)
                                  ? "tabular-nums text-right text-[#475569]"
                                  : col.key === "customer_name" ||
                                      col.key === "invoice_number" ||
                                      col.key === "label"
                                    ? "font-medium text-[#0F172A]"
                                    : "text-[#475569]"
                              }`}
                            >
                              {raw === null || raw === undefined || raw === "" ? "—" : String(raw)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}

            {/* Supporting Links */}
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
          </>
        )}
      </div>
    </WorkspaceLayout>
  );
}
