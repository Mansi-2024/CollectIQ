import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpDown, Ban, FileText, Link2, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useSearchParams } from "react-router-dom";
import { z } from "zod";
import { ConfirmDialog, Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  Pagination,
  SearchInput,
  Select,
  TableShell,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { INVOICES_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

const invoiceSchema = z.object({
  customer_id: z.string().min(1, "Select a customer."),
  invoice_number: z.string().min(1, "Invoice number is required."),
  invoice_date: z.string().min(10, "Select invoice date."),
  due_date: z.string().optional(),
  subtotal_amount: z.string().min(1, "Enter subtotal."),
  cgst_amount: z.string().optional(),
  sgst_amount: z.string().optional(),
  igst_amount: z.string().optional(),
  tds_deducted_amount: z.string().optional(),
});

type InvoiceFormValues = z.infer<typeof invoiceSchema>;

interface CreditNoteOut {
  id: string;
  credit_note_number: string;
  credit_note_date: string;
  amount: string;
  reason: string | null;
}

interface RiskLookup {
  items?: Array<{
    invoice_id: string;
    late_probability: number;
    risk_tier: string;
    expected_delay_days: number;
  }>;
}

const PAGE_SIZE = 25;

export function InvoicesPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(() => searchParams.get("overdue") === "true");

  useEffect(() => {
    setOverdueOnly(searchParams.get("overdue") === "true");
    setOffset(0);
  }, [searchParams]);
  const [sortBy, setSortBy] = useState<"due_date" | "outstanding" | "total" | "dpd">("due_date");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [offset, setOffset] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(() => searchParams.get("invoice"));
  const [cancelReason, setCancelReason] = useState("");
  const [showCancelConfirm, setShowCancelConfirm] = useState(false);
  const [cnNumber, setCnNumber] = useState("");
  const [cnAmount, setCnAmount] = useState("");
  const [cnReason, setCnReason] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [drawerErr, setDrawerErr] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const customerParam = searchParams.get("customer") ?? "";

  useEffect(() => {
    const invParam = searchParams.get("invoice");
    if (invParam) setSelectedId(invParam);
  }, [searchParams]);

  const invoicesQuery = useQuery({
    queryKey: ["invoices", search, statusFilter, overdueOnly, customerParam, offset],
    queryFn: () => {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (search.trim()) params.set("search", search.trim());
      if (statusFilter) params.set("status", statusFilter);
      if (overdueOnly) params.set("overdue_only", "true");
      if (customerParam) params.set("customer_id", customerParam);
      return apiRequest<PaginatedResponse<InvoiceItem>>(`/api/v1/invoices?${params.toString()}`);
    },
  });

  const riskQuery = useQuery({
    queryKey: ["predictiq-risk"],
    queryFn: () => apiRequest<RiskLookup>("/api/v1/predictiq/risk"),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const selectedInvoiceQuery = useQuery({
    queryKey: ["invoice-detail", selectedId],
    queryFn: () => apiRequest<InvoiceItem>(`/api/v1/invoices/${selectedId}`),
    enabled: Boolean(selectedId),
  });

  const creditNotesQuery = useQuery({
    queryKey: ["invoice-credit-notes", selectedId],
    queryFn: () => apiRequest<CreditNoteOut[]>(`/api/v1/invoices/${selectedId}/credit-notes`),
    enabled: Boolean(selectedId),
  });

  const form = useForm<InvoiceFormValues>({
    resolver: zodResolver(invoiceSchema),
    defaultValues: {
      customer_id: "",
      invoice_number: "",
      invoice_date: todayIsoDate(),
      due_date: "",
      subtotal_amount: "",
      cgst_amount: "0.00",
      sgst_amount: "0.00",
      igst_amount: "0.00",
      tds_deducted_amount: "0.00",
    },
  });

  const createMutation = useMutation({
    mutationFn: (values: InvoiceFormValues) =>
      apiRequest<InvoiceItem>("/api/v1/invoices", {
        method: "POST",
        body: JSON.stringify({
          customer_id: values.customer_id,
          invoice_number: values.invoice_number.trim(),
          invoice_date: values.invoice_date,
          due_date: values.due_date?.trim() ? values.due_date : undefined,
          subtotal_amount: values.subtotal_amount.trim(),
          cgst_amount: values.cgst_amount?.trim() || "0.00",
          sgst_amount: values.sgst_amount?.trim() || "0.00",
          igst_amount: values.igst_amount?.trim() || "0.00",
          tds_deducted_amount: values.tds_deducted_amount?.trim() || "0.00",
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["customers"] });
      setShowCreate(false);
      setFormError(null);
      form.reset({
        customer_id: "",
        invoice_number: "",
        invoice_date: todayIsoDate(),
        due_date: "",
        subtotal_amount: "",
        cgst_amount: "0.00",
        sgst_amount: "0.00",
        igst_amount: "0.00",
        tds_deducted_amount: "0.00",
      });
      setFeedback("Invoice created successfully.");
    },
    onError: (err) =>
      setFormError(err instanceof Error ? err.message : "Failed to create invoice."),
  });

  const cancelMutation = useMutation({
    mutationFn: () =>
      apiRequest<InvoiceItem>(`/api/v1/invoices/${selectedId}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: cancelReason.trim() || "Cancelled from invoice drawer" }),
      }),
    onSuccess: () => {
      setShowCancelConfirm(false);
      setCancelReason("");
      setDrawerErr(null);
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["invoice-detail", selectedId] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setFeedback("Invoice cancelled and recorded in the audit log.");
    },
    onError: (err) => {
      setShowCancelConfirm(false);
      setDrawerErr(err instanceof Error ? err.message : "Failed to cancel invoice.");
    },
  });

  const creditNoteMutation = useMutation({
    mutationFn: () =>
      apiRequest<CreditNoteOut>(`/api/v1/invoices/${selectedId}/credit-notes`, {
        method: "POST",
        body: JSON.stringify({
          credit_note_number: cnNumber.trim(),
          credit_note_date: todayIsoDate(),
          amount: cnAmount.trim(),
          reason: cnReason.trim() || undefined,
        }),
      }),
    onSuccess: () => {
      setCnNumber("");
      setCnAmount("");
      setCnReason("");
      setDrawerErr(null);
      queryClient.invalidateQueries({ queryKey: ["invoice-credit-notes", selectedId] });
      queryClient.invalidateQueries({ queryKey: ["invoice-detail", selectedId] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setFeedback("Credit note applied to invoice balance.");
    },
    onError: (err) =>
      setDrawerErr(err instanceof Error ? err.message : "Failed to add credit note."),
  });

  const paymentLinkMutation = useMutation({
    mutationFn: (inv: InvoiceItem) =>
      apiRequest<{ short_url?: string }>("/api/v1/recoveriq/payment-links", {
        method: "POST",
        body: JSON.stringify({ invoice_id: inv.id, amount: inv.outstanding_amount }),
      }),
    onSuccess: () => {
      setDrawerErr(null);
      queryClient.invalidateQueries({ queryKey: ["recoveriq-links"] });
      setFeedback("Payment link created.");
    },
    onError: (err) =>
      setDrawerErr(err instanceof Error ? err.message : "Could not create payment link."),
  });

  const riskByInvoice = new Map((riskQuery.data?.items ?? []).map((r) => [r.invoice_id, r]));

  const rawItems = invoicesQuery.data?.items ?? [];
  const total = invoicesQuery.data?.pagination?.total ?? rawItems.length;
  const items = [...rawItems].sort((a, b) => {
    const dir = sortDir === "asc" ? 1 : -1;
    if (sortBy === "due_date") return a.due_date.localeCompare(b.due_date) * dir;
    if (sortBy === "outstanding")
      return (Number(a.outstanding_amount) - Number(b.outstanding_amount)) * dir;
    if (sortBy === "total") return (Number(a.total_amount) - Number(b.total_amount)) * dir;
    return (a.days_past_due - b.days_past_due) * dir;
  });

  function toggleSort(col: typeof sortBy) {
    if (sortBy === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir(col === "due_date" ? "asc" : "desc");
    }
  }

  const selectedInvoice =
    selectedInvoiceQuery.data ?? rawItems.find((i) => i.id === selectedId) ?? null;

  function closeDrawer() {
    setSelectedId(null);
    setDrawerErr(null);
    if (searchParams.has("invoice")) {
      const next = new URLSearchParams(searchParams);
      next.delete("invoice");
      setSearchParams(next, { replace: true });
    }
  }

  return (
    <WorkspaceLayout
      title={overdueOnly ? "Overdue invoices" : "Invoices"}
      subtitle="Track unpaid bills, overdue balances, credit notes, and expected payment risk"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Invoices" }]}
      actions={
        canWrite && (
          <Button
            variant="primary"
            size="md"
            onClick={() => {
              setShowCreate(true);
              setFormError(null);
            }}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New invoice
          </Button>
        )
      }
    >
      <SectionSubNav
        ariaLabel="Invoices sections"
        items={INVOICES_SUBNAV}
        activeOverride={overdueOnly ? "/invoices?overdue=true" : "/invoices"}
      />
      <div className="space-y-4">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={search}
              onChange={(v) => {
                setSearch(v);
                setOffset(0);
              }}
              placeholder="Search invoice # or customer"
              className="w-full sm:w-64"
            />
            <Select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
              className="w-auto py-1.5 text-xs"
            >
              <option value="">All statuses</option>
              <option value="issued">Issued</option>
              <option value="partially_paid">Partially Paid</option>
              <option value="paid">Paid</option>
              <option value="disputed">Disputed</option>
              <option value="cancelled">Cancelled</option>
            </Select>
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A]">
              <input
                type="checkbox"
                checked={overdueOnly}
                onChange={(e) => {
                  setOverdueOnly(e.target.checked);
                  setOffset(0);
                }}
                className="rounded border-[#CBD5E1] text-[#2563EB] focus:ring-[#2563EB]"
              />
              Overdue only
            </label>
            {customerParam && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  const next = new URLSearchParams(searchParams);
                  next.delete("customer");
                  setSearchParams(next, { replace: true });
                }}
              >
                Clear customer filter
              </Button>
            )}
          </div>
          <span className="tabular-nums text-xs text-[#64748B]">{total} invoices</span>
        </div>

        {invoicesQuery.isLoading && <SkeletonTable rows={6} cols={7} />}
        {invoicesQuery.isError && (
          <ErrorBanner
            message={
              invoicesQuery.error instanceof Error
                ? invoicesQuery.error.message
                : "Could not load invoices."
            }
            onRetry={() => invoicesQuery.refetch()}
          />
        )}

        {!invoicesQuery.isLoading && !invoicesQuery.isError && items.length === 0 && (
          <EmptyState
            icon={<FileText className="h-5 w-5" aria-hidden="true" />}
            title="No invoices found"
            description="Create a GST invoice manually or upload a Tally/Zoho export from Data Imports."
          />
        )}

        {items.length > 0 && (
          <TableShell
            footer={
              <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
            }
          >
            <table className="w-full min-w-[880px] text-left text-xs">
              <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">Invoice #</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => toggleSort("due_date")}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A]"
                    >
                      Due Date <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort("dpd")}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A]"
                    >
                      DPD <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort("total")}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A]"
                    >
                      Total <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => toggleSort("outstanding")}
                      className="inline-flex items-center gap-1 hover:text-[#0F172A]"
                    >
                      Outstanding <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
                    </button>
                  </th>
                  <th className="px-4 py-3">Risk</th>
                  <th className="px-4 py-3">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {items.map((inv) => {
                  const risk = riskByInvoice.get(inv.id);
                  return (
                    <tr key={inv.id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedId(inv.id);
                            setDrawerErr(null);
                          }}
                          className="font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                        >
                          {inv.invoice_number}
                        </button>
                        <p className="text-[10px] text-[#94A3B8] uppercase">{inv.source}</p>
                      </td>
                      <td className="px-4 py-3 text-[#475569]">{inv.customer_name}</td>
                      <td className="px-4 py-3 text-[#64748B]">{formatShortDate(inv.due_date)}</td>
                      <td
                        className={`tabular-nums px-4 py-3 text-right font-medium ${
                          inv.days_past_due > 0 ? "text-[#DC2626]" : "text-[#94A3B8]"
                        }`}
                      >
                        {inv.days_past_due > 0 ? `${inv.days_past_due}d` : "—"}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                        {formatINR(inv.total_amount)}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                        {formatINR(inv.outstanding_amount)}
                      </td>
                      <td className="px-4 py-3">
                        {risk ? (
                          <StatusBadge
                            status={risk.risk_tier}
                            label={`${risk.risk_tier} ${(risk.late_probability * 100).toFixed(0)}%`}
                          />
                        ) : (
                          <span className="text-[11px] text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={inv.effective_status || inv.status} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </TableShell>
        )}
      </div>

      {/* Invoice Detail Drawer */}
      <Drawer
        open={Boolean(selectedId)}
        onClose={closeDrawer}
        title={selectedInvoice?.invoice_number ?? "Invoice Details"}
        subtitle={
          selectedInvoice
            ? `${selectedInvoice.customer_name} · Issued ${formatShortDate(selectedInvoice.invoice_date)} · Due ${formatShortDate(selectedInvoice.due_date)}`
            : "Loading…"
        }
      >
        {selectedInvoice && (
          <div className="space-y-5 text-xs">
            {drawerErr && <ErrorBanner message={drawerErr} />}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={selectedInvoice.effective_status || selectedInvoice.status} />
                {riskByInvoice.get(selectedInvoice.id) && (
                  <StatusBadge
                    status={riskByInvoice.get(selectedInvoice.id)!.risk_tier}
                    label={`Delay risk: ${Math.round(
                      riskByInvoice.get(selectedInvoice.id)!.late_probability * 100,
                    )}% (~+${Math.round(riskByInvoice.get(selectedInvoice.id)!.expected_delay_days)}d)`}
                  />
                )}
              </div>
              {canWrite && Number(selectedInvoice.outstanding_amount) > 0 && (
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={paymentLinkMutation.isPending}
                    onClick={() => paymentLinkMutation.mutate(selectedInvoice)}
                  >
                    <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
                    {paymentLinkMutation.isPending ? "Creating…" : "Create Payment Link"}
                  </Button>
                  {selectedInvoice.status !== "cancelled" && (
                    <Button variant="danger" size="sm" onClick={() => setShowCancelConfirm(true)}>
                      <Ban className="h-3.5 w-3.5" aria-hidden="true" />
                      Cancel
                    </Button>
                  )}
                </div>
              )}
            </div>

            {/* Balance Invariant Breakdown */}
            <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4">
              <h3 className="mb-2.5 font-heading text-xs font-semibold text-[#0F172A]">
                Balance Breakdown (INR)
              </h3>
              <dl className="space-y-1.5">
                {[
                  ["Taxable Subtotal", selectedInvoice.subtotal_amount],
                  ["CGST", selectedInvoice.cgst_amount],
                  ["SGST", selectedInvoice.sgst_amount],
                  ["IGST", selectedInvoice.igst_amount],
                  ["Invoice Total", selectedInvoice.total_amount],
                  ["Less: Credit Notes", `-${selectedInvoice.credit_notes_amount}`],
                  ["Less: TDS Deducted", `-${selectedInvoice.tds_deducted_amount}`],
                  ["Less: Paid / Allocated", `-${selectedInvoice.paid_amount}`],
                ].map(([label, val]) => (
                  <div key={String(label)} className="flex justify-between">
                    <dt className="text-[#64748B]">{label}</dt>
                    <dd className="tabular-nums font-medium text-[#0F172A]">
                      {String(val).startsWith("-")
                        ? `− ${formatINR(String(val).slice(1))}`
                        : formatINR(val)}
                    </dd>
                  </div>
                ))}
                <div className="mt-2 flex justify-between border-t border-[#E2E8F0] pt-2 text-sm font-bold">
                  <dt className="text-[#0F172A]">Outstanding Balance</dt>
                  <dd className="tabular-nums text-[#2563EB]">
                    {formatINR(selectedInvoice.outstanding_amount)}
                  </dd>
                </div>
              </dl>
            </div>

            {/* Credit Notes */}
            <div className="space-y-3">
              <h3 className="font-heading text-xs font-semibold text-[#0F172A]">
                Credit Notes ({creditNotesQuery.data?.length ?? 0})
              </h3>
              {(creditNotesQuery.data ?? []).map((cn) => (
                <div
                  key={cn.id}
                  className="flex items-center justify-between rounded-md border border-[#E2E8F0] px-3 py-2"
                >
                  <div>
                    <p className="font-medium text-[#0F172A]">{cn.credit_note_number}</p>
                    <p className="text-[11px] text-[#64748B]">
                      {formatShortDate(cn.credit_note_date)} {cn.reason ? `· ${cn.reason}` : ""}
                    </p>
                  </div>
                  <span className="tabular-nums font-semibold text-[#0F172A]">
                    {formatINR(cn.amount)}
                  </span>
                </div>
              ))}
              {canWrite && selectedInvoice.status !== "cancelled" && (
                <div className="rounded-md border border-[#E2E8F0] bg-white p-3">
                  <p className="mb-2 text-[11px] font-semibold text-[#475569]">Add Credit Note</p>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <Input
                      placeholder="CN # (e.g. CN-001)"
                      value={cnNumber}
                      onChange={(e) => setCnNumber(e.target.value)}
                      className="text-xs"
                    />
                    <Input
                      placeholder="Amount (INR)"
                      value={cnAmount}
                      onChange={(e) => setCnAmount(e.target.value)}
                      className="text-xs"
                    />
                    <Input
                      placeholder="Reason (optional)"
                      value={cnReason}
                      onChange={(e) => setCnReason(e.target.value)}
                      className="text-xs"
                    />
                  </div>
                  <div className="mt-2 flex justify-end">
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={
                        !cnNumber.trim() || !cnAmount.trim() || creditNoteMutation.isPending
                      }
                      onClick={() => creditNoteMutation.mutate()}
                    >
                      {creditNoteMutation.isPending ? "Applying…" : "Apply Credit Note"}
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        open={showCancelConfirm}
        onClose={() => setShowCancelConfirm(false)}
        onConfirm={() => cancelMutation.mutate()}
        title="Cancel Invoice"
        description="Invoices are never deleted. Cancelling sets this invoice to 'cancelled' status with an immutable audit trail entry."
        confirmLabel="Confirm Cancellation"
        isPending={cancelMutation.isPending}
      >
        <Field label="Cancellation Reason" htmlFor="inv-cancel-reason" required>
          <Input
            id="inv-cancel-reason"
            value={cancelReason}
            onChange={(e) => setCancelReason(e.target.value)}
            placeholder="Duplicate billing / revised invoice issued"
          />
        </Field>
      </ConfirmDialog>

      {/* New Invoice Modal */}
      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="New Invoice"
        subtitle="Create a GST-aware invoice with exact Decimal balance calculation."
      >
        {formError && (
          <div className="mb-4">
            <ErrorBanner message={formError} />
          </div>
        )}
        <form
          onSubmit={form.handleSubmit((v) => createMutation.mutate(v))}
          className="space-y-3"
          noValidate
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field
              label="Customer"
              htmlFor="inv-cust"
              required
              error={form.formState.errors.customer_id?.message}
            >
              <Select id="inv-cust" {...form.register("customer_id")}>
                <option value="">Select customer…</option>
                {(customersQuery.data?.items ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              label="Invoice Number"
              htmlFor="inv-num"
              required
              error={form.formState.errors.invoice_number?.message}
            >
              <Input
                id="inv-num"
                {...form.register("invoice_number")}
                placeholder="INV/26-27/001"
              />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Invoice Date" htmlFor="inv-date" required>
              <Input id="inv-date" type="date" {...form.register("invoice_date")} />
            </Field>
            <Field label="Due Date (Optional)" htmlFor="inv-due">
              <Input id="inv-due" type="date" {...form.register("due_date")} />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field
              label="Taxable Subtotal (INR)"
              htmlFor="inv-sub"
              required
              error={form.formState.errors.subtotal_amount?.message}
            >
              <Input id="inv-sub" {...form.register("subtotal_amount")} placeholder="50000.00" />
            </Field>
            <Field label="TDS Deducted (INR)" htmlFor="inv-tds">
              <Input id="inv-tds" {...form.register("tds_deducted_amount")} />
            </Field>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <Field label="CGST" htmlFor="inv-cgst">
              <Input id="inv-cgst" {...form.register("cgst_amount")} />
            </Field>
            <Field label="SGST" htmlFor="inv-sgst">
              <Input id="inv-sgst" {...form.register("sgst_amount")} />
            </Field>
            <Field label="IGST" htmlFor="inv-igst">
              <Input id="inv-igst" {...form.register("igst_amount")} />
            </Field>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button variant="primary" size="md" type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Creating…" : "Create Invoice"}
            </Button>
          </div>
        </form>
      </Modal>
    </WorkspaceLayout>
  );
}
