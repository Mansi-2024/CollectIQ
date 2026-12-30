import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Handshake, Plus } from "lucide-react";
import { useState } from "react";
import { Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  KpiCard,
  SearchInput,
  Select,
  TableShell,
  Tabs,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { FOLLOWUPS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface PromiseItem {
  id: string;
  customer_id: string;
  customer_name: string;
  invoice_id: string | null;
  invoice_number: string | null;
  promised_amount: string | null;
  fulfilled_amount: string;
  expected_payment_date: string | null;
  date_derivation_note: string | null;
  is_conditional: boolean;
  status: string;
  supporting_text: string | null;
  notes: string | null;
  created_at: string;
}

interface PromiseResp {
  analytics: {
    total_promises: number;
    fulfilled_count: number;
    broken_count: number;
    fulfilment_rate: number | null;
  };
  items: PromiseItem[];
}

export function PromisesPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [statusTab, setStatusTab] = useState<
    "all" | "confirmed" | "awaiting_review" | "fulfilled" | "broken"
  >("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<PromiseItem | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [amount, setAmount] = useState("");
  const [expectedDate, setExpectedDate] = useState("");
  const [supportingText, setSupportingText] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const promisesQuery = useQuery({
    queryKey: ["promises"],
    queryFn: () => apiRequest<PromiseResp>("/api/v1/promises"),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const custInvoicesQuery = useQuery({
    queryKey: ["promise-cust-invoices", customerId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${customerId}&limit=50`,
      ),
    enabled: showCreate && Boolean(customerId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/promises", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customerId,
          invoice_id: invoiceId || undefined,
          promised_amount: amount.trim() || undefined,
          expected_payment_date: expectedDate || undefined,
          supporting_text: supportingText.trim() || undefined,
        }),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setCustomerId("");
      setInvoiceId("");
      setAmount("");
      setExpectedDate("");
      setSupportingText("");
      setErrMsg(null);
      setFeedback("Payment commitment recorded.");
      queryClient.invalidateQueries({ queryKey: ["promises"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to save commitment."),
  });

  const updateStatusMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) =>
      apiRequest(`/api/v1/promises/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }),
    onSuccess: (_, vars) => {
      setFeedback(`Commitment marked as ${vars.status}.`);
      setSelected((prev) =>
        prev && prev.id === vars.id ? { ...prev, status: vars.status } : prev,
      );
      queryClient.invalidateQueries({ queryKey: ["promises"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    },
  });

  const data = promisesQuery.data;
  const q = search.trim().toLowerCase();
  const filtered = (data?.items ?? []).filter((item) => {
    if (statusTab !== "all" && item.status !== statusTab) return false;
    if (
      q &&
      !item.customer_name.toLowerCase().includes(q) &&
      !(item.invoice_number ?? "").toLowerCase().includes(q)
    ) {
      return false;
    }
    return true;
  });

  return (
    <WorkspaceLayout
      title="Payment promises"
      subtitle="Dates and amounts customers said they will pay — never counted as paid until money arrives"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Follow-ups", to: "/collections" },
        { label: "Payment promises" },
      ]}
      actions={
        canWrite && (
          <Button variant="primary" size="md" onClick={() => setShowCreate(true)}>
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Add promise
          </Button>
        )
      }
    >
      <SectionSubNav ariaLabel="Follow-ups sections" items={FOLLOWUPS_SUBNAV} />
      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {promisesQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
        {promisesQuery.isError && (
          <ErrorBanner message="Failed to load promises." onRetry={() => promisesQuery.refetch()} />
        )}
        {data && (
          <>
            <section className="grid grid-cols-2 gap-4 sm:grid-cols-4">
              <KpiCard label="Total Promises" value={data.analytics.total_promises} />
              <KpiCard label="Fulfilled" value={data.analytics.fulfilled_count} tone="success" />
              <KpiCard label="Broken" value={data.analytics.broken_count} tone="danger" />
              <KpiCard
                label="Fulfilment Rate"
                value={
                  data.analytics.fulfilment_rate !== null
                    ? `${Math.round(data.analytics.fulfilment_rate * 100)}%`
                    : "—"
                }
                tone="primary"
              />
            </section>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <Tabs
                ariaLabel="Filter promises"
                value={statusTab}
                onChange={setStatusTab}
                tabs={[
                  { id: "all", label: "All", count: data.items.length },
                  { id: "confirmed", label: "Confirmed" },
                  { id: "awaiting_review", label: "Awaiting Review" },
                  { id: "fulfilled", label: "Fulfilled" },
                  { id: "broken", label: "Broken" },
                ]}
              />
              <SearchInput
                value={search}
                onChange={setSearch}
                placeholder="Search customer or invoice"
                className="w-full sm:w-64"
              />
            </div>

            {filtered.length === 0 ? (
              <EmptyState
                icon={<Handshake className="h-5 w-5" aria-hidden="true" />}
                title="No commitments match"
                description="Approved commitments extracted from customer messages appear here. Promises never mark invoices as paid."
              />
            ) : (
              <TableShell>
                <table className="w-full min-w-[740px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Customer / Invoice</th>
                      <th className="px-4 py-3 text-right">Promised</th>
                      <th className="px-4 py-3 text-right">Fulfilled</th>
                      <th className="px-4 py-3">Expected Date</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Evidence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {filtered.map((item) => (
                      <tr key={item.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => setSelected(item)}
                            className="text-left font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                          >
                            {item.customer_name}
                          </button>
                          <p className="text-[#64748B]">
                            {item.invoice_number ?? "Unlinked invoice"}
                          </p>
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-medium text-[#0F172A]">
                          {item.promised_amount ? formatINR(item.promised_amount) : "Unclear"}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right text-[#16A34A]">
                          {formatINR(item.fulfilled_amount)}
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(item.expected_payment_date)}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={item.status} />
                          {item.is_conditional && (
                            <span className="ml-1.5 text-[10px] font-medium text-[#B45309]">
                              Conditional
                            </span>
                          )}
                        </td>
                        <td className="max-w-xs truncate px-4 py-3 text-[#64748B]">
                          {item.supporting_text ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}
      </div>

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected?.customer_name ?? "Commitment"}
        subtitle={selected ? `${selected.invoice_number ?? "Unlinked invoice"}` : ""}
        widthClass="max-w-md"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <StatusBadge status={selected.status} />
              <span className="text-[#64748B]">Logged {formatShortDate(selected.created_at)}</span>
            </div>
            <dl className="grid grid-cols-2 gap-3">
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <dt className="text-[#64748B]">Promised</dt>
                <dd className="tabular-nums mt-1 font-bold text-[#0F172A]">
                  {selected.promised_amount ? formatINR(selected.promised_amount) : "Unclear"}
                </dd>
              </div>
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <dt className="text-[#64748B]">Verified Received</dt>
                <dd className="tabular-nums mt-1 font-bold text-[#16A34A]">
                  {formatINR(selected.fulfilled_amount)}
                </dd>
              </div>
            </dl>
            <div className="rounded border border-[#E2E8F0] p-3">
              <p className="text-[10px] font-semibold text-[#64748B] uppercase">Expected Date</p>
              <p className="mt-1 font-medium text-[#0F172A]">
                {formatShortDate(selected.expected_payment_date)}
              </p>
              {selected.date_derivation_note && (
                <p className="mt-0.5 text-[11px] text-[#64748B]">{selected.date_derivation_note}</p>
              )}
            </div>
            {selected.supporting_text && (
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[10px] font-semibold text-[#64748B] uppercase">Evidence Text</p>
                <p className="mt-1 whitespace-pre-wrap text-[#111827]">
                  {selected.supporting_text}
                </p>
              </div>
            )}
            {canWrite && selected.status !== "fulfilled" && (
              <div className="flex flex-wrap gap-2 border-t border-[#E2E8F0] pt-4">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => updateStatusMutation.mutate({ id: selected.id, status: "broken" })}
                >
                  Mark Broken
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    updateStatusMutation.mutate({ id: selected.id, status: "rescheduled" })
                  }
                >
                  Rescheduled
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    updateStatusMutation.mutate({ id: selected.id, status: "cancelled" })
                  }
                >
                  Cancel
                </Button>
              </div>
            )}
          </div>
        )}
      </Drawer>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Log Payment Commitment"
        subtitle="Commitments never mark invoices paid until verified funds arrive."
        maxWidth="max-w-md"
      >
        {errMsg && (
          <div className="mb-3">
            <ErrorBanner message={errMsg} />
          </div>
        )}
        <div className="space-y-3">
          <Field label="Customer" htmlFor="pr-cust" required>
            <Select
              id="pr-cust"
              value={customerId}
              onChange={(e) => {
                setCustomerId(e.target.value);
                setInvoiceId("");
              }}
            >
              <option value="">Select customer…</option>
              {(customersQuery.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.display_name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Invoice (Optional)" htmlFor="pr-inv">
            <Select id="pr-inv" value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)}>
              <option value="">General account promise</option>
              {(custInvoicesQuery.data?.items ?? []).map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Promised Amount (INR)" htmlFor="pr-amt">
              <Input id="pr-amt" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
            <Field label="Expected Date" htmlFor="pr-date">
              <Input
                id="pr-date"
                type="date"
                value={expectedDate}
                onChange={(e) => setExpectedDate(e.target.value)}
              />
            </Field>
          </div>
          <Field label="Supporting Note / Quote" htmlFor="pr-note">
            <Textarea
              id="pr-note"
              rows={2}
              value={supportingText}
              onChange={(e) => setSupportingText(e.target.value)}
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={!customerId || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? "Saving…" : "Save Promise"}
            </Button>
          </div>
        </div>
      </Modal>
    </WorkspaceLayout>
  );
}
