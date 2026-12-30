import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CreditCard, Plus, RotateCcw } from "lucide-react";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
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
import { PAYMENTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse, PaymentItem } from "@/types/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

const paymentSchema = z.object({
  customer_id: z.string().min(1, "Select a customer."),
  payment_date: z.string().min(10, "Select payment date."),
  amount: z.string().min(1, "Enter payment amount."),
  payment_mode: z.enum(["neft", "upi", "rtgs", "imps", "cheque", "cash", "card", "other"]),
  reference_number: z.string().optional(),
  invoice_id: z.string().optional(),
});

type PaymentFormValues = z.infer<typeof paymentSchema>;

const PAGE_SIZE = 25;

export function PaymentsPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [modeFilter, setModeFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selectedPayment, setSelectedPayment] = useState<PaymentItem | null>(null);
  const [reverseTarget, setReverseTarget] = useState<PaymentItem | null>(null);
  const [reverseReason, setReverseReason] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const paymentsQuery = useQuery({
    queryKey: ["payments", offset],
    queryFn: () =>
      apiRequest<PaginatedResponse<PaymentItem>>(
        `/api/v1/payments?limit=${PAGE_SIZE}&offset=${offset}`,
      ),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const form = useForm<PaymentFormValues>({
    resolver: zodResolver(paymentSchema),
    defaultValues: {
      customer_id: "",
      payment_date: todayIsoDate(),
      amount: "",
      payment_mode: "neft",
      reference_number: "",
      invoice_id: "",
    },
  });

  const selectedCustomerId = form.watch("customer_id");
  const openInvoicesQuery = useQuery({
    queryKey: ["open-invoices-for-payment", selectedCustomerId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${encodeURIComponent(selectedCustomerId)}&limit=100`,
      ),
    enabled: showCreate && Boolean(selectedCustomerId),
  });

  // Preserve Phase 1 invariant: keep original Idempotency-Key if server committed but response was lost.
  const submission = useRef<{ body: string; key: string } | null>(null);
  const recordMutation = useMutation({
    mutationFn: (values: PaymentFormValues) => {
      const allocations = values.invoice_id
        ? [{ invoice_id: values.invoice_id, allocated_amount: values.amount.trim() }]
        : [];
      const body = JSON.stringify({
        customer_id: values.customer_id,
        payment_date: values.payment_date,
        amount: values.amount.trim(),
        payment_mode: values.payment_mode,
        reference_number: values.reference_number?.trim() || undefined,
        allocations,
      });
      if (submission.current?.body !== body) {
        submission.current = { body, key: crypto.randomUUID() };
      }
      return apiRequest<PaymentItem>("/api/v1/payments", {
        method: "POST",
        headers: { "Idempotency-Key": submission.current.key },
        body,
      });
    },
    onSuccess: () => {
      submission.current = null;
      queryClient.invalidateQueries({ queryKey: ["payments"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["customers"] });
      setShowCreate(false);
      setFormError(null);
      form.reset({
        customer_id: "",
        payment_date: todayIsoDate(),
        amount: "",
        payment_mode: "neft",
        reference_number: "",
        invoice_id: "",
      });
      setFeedback("Payment recorded and allocated transactionally.");
    },
    onError: (err) => {
      setFormError(err instanceof Error ? err.message : "Failed to record payment.");
    },
  });

  const reverseMutation = useMutation({
    mutationFn: ({ paymentId, reason }: { paymentId: string; reason: string }) =>
      apiRequest<PaymentItem>(`/api/v1/payments/${paymentId}/reverse`, {
        method: "POST",
        body: JSON.stringify({ reason: reason.trim() || "Manual reversal from workspace ledger" }),
      }),
    onSuccess: (updated) => {
      setReverseTarget(null);
      setReverseReason("");
      if (selectedPayment?.id === updated.id) setSelectedPayment(updated);
      queryClient.invalidateQueries({ queryKey: ["payments"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["customers"] });
      setFeedback("Payment reversed and invoice balances restored.");
    },
    onError: (err) => {
      setReverseTarget(null);
      setFormError(err instanceof Error ? err.message : "Failed to reverse payment.");
    },
  });

  const allItems = paymentsQuery.data?.items ?? [];
  const total = paymentsQuery.data?.pagination?.total ?? allItems.length;
  const q = search.trim().toLowerCase();
  const items = allItems.filter((p) => {
    if (statusFilter && p.status !== statusFilter) return false;
    if (modeFilter && p.payment_mode !== modeFilter) return false;
    if (
      q &&
      !p.customer_name.toLowerCase().includes(q) &&
      !(p.reference_number ?? "").toLowerCase().includes(q)
    ) {
      return false;
    }
    return true;
  });

  return (
    <WorkspaceLayout
      title="Received payments"
      subtitle="Record customer payments, match them to invoices, and reverse entries safely if needed"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Payments" }]}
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
            Record Payment
          </Button>
        )
      }
    >
      <div className="space-y-4">
        <SectionSubNav ariaLabel="Payments sections" items={PAYMENTS_SUBNAV} />
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {formError && !showCreate && <ErrorBanner message={formError} />}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={search}
              onChange={setSearch}
              placeholder="Search customer or UTR reference"
              className="w-full sm:w-64"
            />
            <Select
              aria-label="Filter by payment status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="w-auto py-1.5 text-xs"
            >
              <option value="">All statuses</option>
              <option value="recorded">Recorded</option>
              <option value="reversed">Reversed</option>
            </Select>
            <Select
              aria-label="Filter by payment mode"
              value={modeFilter}
              onChange={(e) => setModeFilter(e.target.value)}
              className="w-auto py-1.5 text-xs"
            >
              <option value="">All modes</option>
              <option value="neft">NEFT</option>
              <option value="upi">UPI</option>
              <option value="rtgs">RTGS</option>
              <option value="imps">IMPS</option>
              <option value="cheque">Cheque</option>
              <option value="cash">Cash</option>
              <option value="card">Card</option>
              <option value="other">Other</option>
            </Select>
          </div>
          <span className="tabular-nums text-xs text-[#64748B]">{total} payments</span>
        </div>

        {paymentsQuery.isLoading && <SkeletonTable rows={5} cols={7} />}
        {paymentsQuery.isError && (
          <ErrorBanner
            message={
              paymentsQuery.error instanceof Error
                ? paymentsQuery.error.message
                : "Could not load payments."
            }
            onRetry={() => paymentsQuery.refetch()}
          />
        )}

        {!paymentsQuery.isLoading && !paymentsQuery.isError && items.length === 0 && (
          <EmptyState
            icon={<CreditCard className="h-5 w-5" aria-hidden="true" />}
            title="No payments recorded"
            description="Record NEFT, RTGS, UPI, or cheque receipts with idempotent allocation against open invoices."
          />
        )}

        {items.length > 0 && (
          <TableShell
            footer={
              <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
            }
          >
            <table className="w-full min-w-[840px] text-left text-xs">
              <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">Date</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Mode / UTR</th>
                  <th className="px-4 py-3 text-right">Amount</th>
                  <th className="px-4 py-3 text-right">Allocated</th>
                  <th className="px-4 py-3 text-right">Unallocated</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {items.map((p) => (
                  <tr key={p.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-4 py-3 text-[#64748B]">{formatShortDate(p.payment_date)}</td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => setSelectedPayment(p)}
                        className="font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                      >
                        {p.customer_name}
                      </button>
                    </td>
                    <td className="px-4 py-3">
                      <span className="font-medium text-[#0F172A] uppercase">{p.payment_mode}</span>
                      {p.reference_number && (
                        <span className="ml-2 font-mono text-[11px] text-[#64748B]">
                          {p.reference_number}
                        </span>
                      )}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                      {formatINR(p.amount)}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                      {formatINR(p.allocated_amount)}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#2563EB]">
                      {formatINR(p.unallocated_amount)}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={p.status} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      {canWrite && p.status === "recorded" && (
                        <button
                          type="button"
                          onClick={() => {
                            setReverseTarget(p);
                            setReverseReason("");
                          }}
                          className="inline-flex items-center gap-1 rounded border border-[#E2E8F0] px-2 py-1 text-[11px] font-medium text-[#64748B] hover:border-[#FECACA] hover:bg-[#FEF2F2] hover:text-[#DC2626]"
                        >
                          <RotateCcw className="h-3 w-3" aria-hidden="true" />
                          Reverse
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableShell>
        )}
      </div>

      {/* Payment Detail Drawer */}
      <Drawer
        open={Boolean(selectedPayment)}
        onClose={() => setSelectedPayment(null)}
        title={selectedPayment ? formatINR(selectedPayment.amount) : "Payment Details"}
        subtitle={
          selectedPayment
            ? `${selectedPayment.customer_name} · ${selectedPayment.payment_mode.toUpperCase()} · ${formatShortDate(selectedPayment.payment_date)}`
            : ""
        }
      >
        {selectedPayment && (
          <div className="space-y-5 text-xs">
            <div className="flex items-center justify-between">
              <StatusBadge status={selectedPayment.status} />
              <span className="font-mono text-[11px] text-[#64748B]">
                Ref: {selectedPayment.reference_number ?? "None"}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Total Receipt</p>
                <p className="tabular-nums mt-1 font-bold text-[#0F172A]">
                  {formatINR(selectedPayment.amount)}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Allocated</p>
                <p className="tabular-nums mt-1 font-bold text-[#16A34A]">
                  {formatINR(selectedPayment.allocated_amount)}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Unallocated</p>
                <p className="tabular-nums mt-1 font-bold text-[#2563EB]">
                  {formatINR(selectedPayment.unallocated_amount)}
                </p>
              </div>
            </div>

            {selectedPayment.status === "reversed" && (
              <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] p-3 text-[#991B1B]">
                <p className="font-semibold">Payment Reversed</p>
                <p className="mt-0.5">
                  {selectedPayment.reversal_reason ?? "No reason recorded."} (
                  {formatShortDate(selectedPayment.reversed_at)})
                </p>
              </div>
            )}

            <div>
              <h3 className="mb-2 font-heading text-xs font-semibold text-[#0F172A]">
                Allocation Breakdown ({selectedPayment.allocations.length})
              </h3>
              {selectedPayment.allocations.length === 0 ? (
                <p className="text-[#64748B]">Held as unallocated advance.</p>
              ) : (
                <div className="space-y-2">
                  {selectedPayment.allocations.map((alloc) => (
                    <div
                      key={alloc.id}
                      className="flex items-center justify-between rounded-md border border-[#E2E8F0] px-3 py-2"
                    >
                      <div>
                        <p className="font-medium text-[#0F172A]">{alloc.invoice_number}</p>
                        <p className="text-[10px] text-[#64748B]">
                          {formatShortDate(alloc.created_at)}
                        </p>
                      </div>
                      <div className="flex items-center gap-2.5">
                        <StatusBadge status={alloc.status} />
                        <span className="tabular-nums font-semibold text-[#0F172A]">
                          {formatINR(alloc.allocated_amount)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {selectedPayment.notes && (
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-[#475569]">
                <p className="text-[10px] font-semibold text-[#64748B] uppercase">Notes</p>
                <p className="mt-1">{selectedPayment.notes}</p>
              </div>
            )}
          </div>
        )}
      </Drawer>

      <ConfirmDialog
        open={Boolean(reverseTarget)}
        onClose={() => setReverseTarget(null)}
        onConfirm={() => {
          if (reverseTarget) {
            reverseMutation.mutate({ paymentId: reverseTarget.id, reason: reverseReason });
          }
        }}
        title="Reverse Payment"
        description={
          reverseTarget
            ? `Reversing ${formatINR(reverseTarget.amount)} from ${reverseTarget.customer_name} restores all linked invoice balances and preserves an immutable audit record.`
            : ""
        }
        confirmLabel="Reverse Payment"
        isPending={reverseMutation.isPending}
      >
        <Field label="Reversal Reason" htmlFor="pay-rev-reason" required>
          <Input
            id="pay-rev-reason"
            value={reverseReason}
            onChange={(e) => setReverseReason(e.target.value)}
            placeholder="Cheque bounced / bank recall / duplicate entry"
          />
        </Field>
      </ConfirmDialog>

      {/* Record Payment Modal */}
      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Record Payment"
        subtitle="Idempotent receipt entry with atomic invoice allocation."
        maxWidth="max-w-md"
      >
        {formError && (
          <div className="mb-4">
            <ErrorBanner message={formError} />
          </div>
        )}
        <form
          onSubmit={form.handleSubmit((v) => recordMutation.mutate(v))}
          className="space-y-3"
          noValidate
        >
          <Field
            label="Customer"
            htmlFor="pay-cust"
            required
            error={form.formState.errors.customer_id?.message}
          >
            <Select id="pay-cust" {...form.register("customer_id")}>
              <option value="">Select customer…</option>
              {(customersQuery.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.display_name}
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Date" htmlFor="pay-date" required>
              <Input id="pay-date" type="date" {...form.register("payment_date")} />
            </Field>
            <Field
              label="Amount (INR)"
              htmlFor="pay-amt"
              required
              error={form.formState.errors.amount?.message}
            >
              <Input id="pay-amt" {...form.register("amount")} placeholder="25000.00" />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Mode" htmlFor="pay-mode">
              <Select id="pay-mode" {...form.register("payment_mode")}>
                <option value="neft">NEFT</option>
                <option value="upi">UPI</option>
                <option value="rtgs">RTGS</option>
                <option value="imps">IMPS</option>
                <option value="cheque">Cheque</option>
                <option value="cash">Cash</option>
                <option value="card">Card</option>
                <option value="other">Other</option>
              </Select>
            </Field>
            <Field label="UTR / Reference" htmlFor="pay-utr">
              <Input id="pay-utr" {...form.register("reference_number")} placeholder="UTR..." />
            </Field>
          </div>
          <Field label="Allocate to Open Invoice (Optional)" htmlFor="pay-inv">
            <Select id="pay-inv" {...form.register("invoice_id")}>
              <option value="">Keep as unallocated advance</option>
              {(openInvoicesQuery.data?.items ?? [])
                .filter((inv) => Number(inv.outstanding_amount) > 0)
                .map((inv) => (
                  <option key={inv.id} value={inv.id}>
                    {inv.invoice_number} — Bal {formatINR(inv.outstanding_amount)}
                  </option>
                ))}
            </Select>
          </Field>
          <div className="flex justify-end gap-2 pt-3">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button variant="primary" size="md" type="submit" disabled={recordMutation.isPending}>
              {recordMutation.isPending ? "Recording…" : "Record Payment"}
            </Button>
          </div>
        </form>
      </Modal>
    </WorkspaceLayout>
  );
}
