import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertOctagon, PauseCircle, Plus } from "lucide-react";
import { useState } from "react";
import { Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  KpiCard,
  SearchInput,
  Select,
  TableShell,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { FOLLOWUPS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { DisputeDetailView } from "@/features/disputes/DisputeDetailView";
import { DISPUTE_CATEGORY_LABELS, type DisputeListResponse } from "@/features/disputes/types";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

export function DisputesPage() {
  const { canWrite, organization } = useAuth();
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [search, setSearch] = useState("");
  const [pendingEvidenceOnly, setPendingEvidenceOnly] = useState(false);
  const [page, setPage] = useState(1);

  const [showCreate, setShowCreate] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [category, setCategory] = useState("damaged_goods");
  const [priority, setPriority] = useState("high");
  const [disputedAmount, setDisputedAmount] = useState("");
  const [disputedQty, setDisputedQty] = useState("");
  const [description, setDescription] = useState("");
  const [pauseReminders, setPauseReminders] = useState(true);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const queryParams = new URLSearchParams({
    page: String(page),
    limit: "25",
  });
  if (search.trim()) queryParams.set("search", search.trim());
  if (statusFilter) queryParams.set("status", statusFilter);
  if (categoryFilter) queryParams.set("category", categoryFilter);
  if (pendingEvidenceOnly) queryParams.set("pending_evidence", "true");

  const disputesQuery = useQuery({
    queryKey: ["disputes", orgId, page, search, statusFilter, categoryFilter, pendingEvidenceOnly],
    queryFn: () => apiRequest<DisputeListResponse>(`/api/v1/disputes?${queryParams.toString()}`),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select", orgId],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const custInvoicesQuery = useQuery({
    queryKey: ["dispute-cust-invoices", orgId, customerId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${customerId}&limit=50`,
      ),
    enabled: showCreate && Boolean(customerId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiRequest<{ id: string }>("/api/v1/disputes", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customerId,
          invoice_id: invoiceId || undefined,
          category,
          priority,
          description: description.trim(),
          disputed_amount: disputedAmount.trim() || undefined,
          disputed_quantity: disputedQty.trim() || undefined,
          pause_reminders: pauseReminders,
        }),
      }),
    onSuccess: (res) => {
      setShowCreate(false);
      setCustomerId("");
      setInvoiceId("");
      setDisputedAmount("");
      setDisputedQty("");
      setDescription("");
      setErrMsg(null);
      setFeedback("Payment issue logged. Routine reminders paused for this invoice.");
      queryClient.invalidateQueries({ queryKey: ["disputes"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
      setSelectedId(res.id);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to log issue."),
  });

  const summary = disputesQuery.data?.summary;
  const items = disputesQuery.data?.items ?? [];
  const total = disputesQuery.data?.total ?? 0;

  return (
    <WorkspaceLayout
      title="Payment issues"
      subtitle="Track customer complaints, resolve outstanding issues and recover eligible payments."
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Follow-ups", to: "/collections" },
        { label: "Payment issues" },
      ]}
      actions={
        canWrite &&
        !selectedId && (
          <Button variant="primary" size="md" onClick={() => setShowCreate(true)}>
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Report an issue
          </Button>
        )
      }
    >
      <SectionSubNav ariaLabel="Follow-ups sections" items={FOLLOWUPS_SUBNAV} />

      {selectedId ? (
        <DisputeDetailView disputeId={selectedId} onBack={() => setSelectedId(null)} />
      ) : (
        <div className="space-y-4">
          {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}

          {summary && (
            <section
              aria-label="Payment issue summary"
              className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
            >
              <KpiCard
                label="Open issues"
                value={summary.open_issues_count}
                meta="Active cases needing review"
              />
              <KpiCard
                label="Amount under dispute"
                value={formatINR(summary.amount_under_dispute)}
                tone={Number(summary.amount_under_dispute) > 0 ? "warning" : "default"}
                meta="Protected from routine reminders"
              />
              <KpiCard
                label="Eligible for recovery"
                value={formatINR(summary.eligible_for_recovery)}
                tone="primary"
                meta="Undisputed balance estimate"
              />
              <KpiCard
                label="Waiting for customer"
                value={summary.waiting_for_customer_count}
                meta="Evidence or reply requested"
              />
            </section>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <SearchInput
              value={search}
              onChange={(v) => {
                setSearch(v);
                setPage(1);
              }}
              placeholder="Search customer or invoice"
              className="w-full sm:w-64"
            />
            <div className="w-full sm:w-44">
              <Select
                aria-label="Filter by status"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All statuses</option>
                <option value="open">New issue</option>
                <option value="waiting_for_evidence">Waiting for evidence</option>
                <option value="under_investigation">Under review</option>
                <option value="waiting_for_customer">Waiting for customer</option>
                <option value="resolution_proposed">Resolution proposed</option>
                <option value="resolved">Resolved</option>
                <option value="closed">Closed</option>
                <option value="reopened">Reopened</option>
              </Select>
            </div>
            <div className="w-full sm:w-48">
              <Select
                aria-label="Filter by category"
                value={categoryFilter}
                onChange={(e) => {
                  setCategoryFilter(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All categories</option>
                {Object.entries(DISPUTE_CATEGORY_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </div>
            <label className="inline-flex items-center gap-1.5 text-xs text-[#334155]">
              <input
                type="checkbox"
                checked={pendingEvidenceOnly}
                onChange={(e) => {
                  setPendingEvidenceOnly(e.target.checked);
                  setPage(1);
                }}
              />
              Pending evidence
            </label>
          </div>

          {disputesQuery.isLoading && <SkeletonTable rows={5} cols={7} />}
          {disputesQuery.isError && (
            <ErrorBanner
              message="Failed to load payment issues."
              onRetry={() => disputesQuery.refetch()}
            />
          )}
          {!disputesQuery.isLoading && !disputesQuery.isError && items.length === 0 && (
            <EmptyState
              icon={<AlertOctagon className="h-5 w-5" aria-hidden="true" />}
              title="No payment issues found"
              description="Customer complaints pause routine reminders on the affected invoice only—undisputed invoices stay eligible for follow-up."
            />
          )}

          {items.length > 0 && (
            <TableShell>
              <table className="w-full min-w-[900px] text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-4 py-3">Customer / Invoice</th>
                    <th className="px-4 py-3">Issue</th>
                    <th className="px-3 py-3 text-right">Outstanding</th>
                    <th className="px-3 py-3 text-right">Disputed</th>
                    <th className="px-3 py-3 text-right">Eligible</th>
                    <th className="px-3 py-3">Status</th>
                    <th className="px-3 py-3">Last updated</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {items.map((d) => (
                    <tr key={d.id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => setSelectedId(d.id)}
                          className="text-left font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                        >
                          {d.customer_name}
                        </button>
                        <p className="font-mono text-[11px] text-[#64748B]">
                          {d.invoice_number ?? "Unlinked"}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-medium text-[#0F172A]">
                          {DISPUTE_CATEGORY_LABELS[d.category] ??
                            d.category
                              .replace(/_/g, " ")
                              .replace(/^\w/, (ch) => ch.toUpperCase())
                              .replace(/\bgst\b/gi, "GST")}
                        </p>
                        {d.pause_reminders && (
                          <span className="inline-flex items-center gap-1 text-[10px] text-[#B45309]">
                            <PauseCircle className="h-3 w-3" aria-hidden="true" />
                            Reminders paused
                          </span>
                        )}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right text-[#334155]">
                        {d.invoice_outstanding ? formatINR(d.invoice_outstanding) : "—"}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-medium text-[#B45309]">
                        {d.disputed_amount ? formatINR(d.disputed_amount) : "Unknown"}
                      </td>
                      <td className="tabular-nums px-3 py-3 text-right font-semibold text-[#2563EB]">
                        {d.eligible_collection_amount
                          ? formatINR(d.eligible_collection_amount)
                          : "Review"}
                      </td>
                      <td className="px-3 py-3">
                        <StatusBadge status={d.status} label={d.status_label} />
                      </td>
                      <td className="px-3 py-3 text-[#64748B]">
                        {formatShortDate(d.last_activity_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <Button variant="secondary" size="sm" onClick={() => setSelectedId(d.id)}>
                          Resolve
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableShell>
          )}

          {total > 25 && (
            <div className="flex items-center justify-between text-xs text-[#64748B]">
              <span>
                Showing page {page} ({total} total issues)
              </span>
              <div className="flex gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={page * 25 >= total}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Report a payment issue"
        maxWidth="max-w-md"
      >
        {errMsg && (
          <div className="mb-3">
            <ErrorBanner message={errMsg} />
          </div>
        )}
        <div className="space-y-3">
          <Field label="Customer" htmlFor="dc-cust" required>
            <Select
              id="dc-cust"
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
          <Field label="Affected invoice" htmlFor="dc-inv">
            <Select id="dc-inv" value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)}>
              <option value="">Select invoice…</option>
              {(custInvoicesQuery.data?.items ?? []).map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Category" htmlFor="dc-cat">
              <Select id="dc-cat" value={category} onChange={(e) => setCategory(e.target.value)}>
                {Object.entries(DISPUTE_CATEGORY_LABELS).map(([k, lbl]) => (
                  <option key={k} value={k}>
                    {lbl}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Priority" htmlFor="dc-prio">
              <Select id="dc-prio" value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </Select>
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Disputed amount (INR)" htmlFor="dc-amt">
              <Input
                id="dc-amt"
                value={disputedAmount}
                onChange={(e) => setDisputedAmount(e.target.value)}
                placeholder="Optional"
              />
            </Field>
            <Field label="Disputed quantity" htmlFor="dc-qty">
              <Input
                id="dc-qty"
                value={disputedQty}
                onChange={(e) => setDisputedQty(e.target.value)}
                placeholder="Optional"
              />
            </Field>
          </div>
          <Field label="Issue description" htmlFor="dc-desc" required>
            <Textarea
              id="dc-desc"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe what the customer reported…"
            />
          </Field>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#0F172A]">
            <input
              type="checkbox"
              checked={pauseReminders}
              onChange={(e) => setPauseReminders(e.target.checked)}
              className="rounded border-[#CBD5E1] text-[#2563EB]"
            />
            Pause routine reminders for this invoice
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={!customerId || description.trim().length < 3 || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? "Saving…" : "Log issue"}
            </Button>
          </div>
        </div>
      </Modal>
    </WorkspaceLayout>
  );
}
