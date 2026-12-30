import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertOctagon, CheckCircle2, PauseCircle, Plus } from "lucide-react";
import { useState } from "react";
import { Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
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

interface DisputeItem {
  id: string;
  customer_id: string;
  customer_name: string;
  invoice_id: string | null;
  invoice_number: string | null;
  category: string;
  description: string;
  disputed_amount: string | null;
  priority: string;
  status: string;
  pause_reminders: boolean;
  age_days: number;
  resolution_notes: string | null;
  created_at: string;
}

export function DisputesPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [statusTab, setStatusTab] = useState<"all" | "open" | "under_investigation" | "resolved">(
    "all",
  );
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<DisputeItem | null>(null);
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [category, setCategory] = useState("quantity_mismatch");
  const [priority, setPriority] = useState("medium");
  const [disputedAmount, setDisputedAmount] = useState("");
  const [description, setDescription] = useState("");
  const [pauseReminders, setPauseReminders] = useState(true);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const disputesQuery = useQuery({
    queryKey: ["disputes"],
    queryFn: () => apiRequest<DisputeItem[]>("/api/v1/disputes"),
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const custInvoicesQuery = useQuery({
    queryKey: ["dispute-cust-invoices", customerId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${customerId}&limit=50`,
      ),
    enabled: showCreate && Boolean(customerId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/disputes", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customerId,
          invoice_id: invoiceId || undefined,
          category,
          priority,
          description: description.trim(),
          disputed_amount: disputedAmount.trim() || undefined,
          pause_reminders: pauseReminders,
        }),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setCustomerId("");
      setInvoiceId("");
      setDisputedAmount("");
      setDescription("");
      setErrMsg(null);
      setFeedback("Dispute case created.");
      queryClient.invalidateQueries({ queryKey: ["disputes"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to create dispute."),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, status, notes }: { id: string; status: string; notes?: string }) =>
      apiRequest(`/api/v1/disputes/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          status,
          resolution_notes: notes?.trim() || undefined,
        }),
      }),
    onSuccess: (_, vars) => {
      setSelected(null);
      setResolutionNotes("");
      setFeedback(`Dispute updated to ${vars.status}.`);
      queryClient.invalidateQueries({ queryKey: ["disputes"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    },
  });

  const items = disputesQuery.data ?? [];
  const q = search.trim().toLowerCase();
  const filtered = items.filter((d) => {
    if (statusTab !== "all" && d.status !== statusTab) return false;
    if (
      q &&
      !d.customer_name.toLowerCase().includes(q) &&
      !(d.invoice_number ?? "").toLowerCase().includes(q) &&
      !d.category.toLowerCase().includes(q)
    ) {
      return false;
    }
    return true;
  });

  return (
    <WorkspaceLayout
      title="Payment issues"
      subtitle="Reminders pause on the affected invoice while quantity, pricing, delivery, or GST issues are resolved"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Follow-ups", to: "/collections" },
        { label: "Payment issues" },
      ]}
      actions={
        canWrite && (
          <Button variant="primary" size="md" onClick={() => setShowCreate(true)}>
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Report issue
          </Button>
        )
      }
    >
      <SectionSubNav ariaLabel="Follow-ups sections" items={FOLLOWUPS_SUBNAV} />
      <div className="space-y-4">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs
            ariaLabel="Filter disputes"
            value={statusTab}
            onChange={setStatusTab}
            tabs={[
              { id: "all", label: "All", count: items.length },
              { id: "open", label: "Open" },
              { id: "under_investigation", label: "Investigating" },
              { id: "resolved", label: "Resolved" },
            ]}
          />
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="Search customer, invoice, or category"
            className="w-full sm:w-64"
          />
        </div>

        {disputesQuery.isLoading && <SkeletonTable rows={4} cols={6} />}
        {disputesQuery.isError && (
          <ErrorBanner message="Failed to load disputes." onRetry={() => disputesQuery.refetch()} />
        )}
        {!disputesQuery.isLoading && !disputesQuery.isError && filtered.length === 0 && (
          <EmptyState
            icon={<AlertOctagon className="h-5 w-5" aria-hidden="true" />}
            title="No disputes logged"
            description="Approved dispute cases pause routine reminders on the affected invoice only—undisputed bills remain eligible for follow-up."
          />
        )}
        {filtered.length > 0 && (
          <TableShell>
            <table className="w-full min-w-[820px] text-left text-xs">
              <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">Customer / Invoice</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3 text-right">Disputed Amt</th>
                  <th className="px-4 py-3 text-right">Age</th>
                  <th className="px-4 py-3">Priority</th>
                  <th className="px-4 py-3">Reminders</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Review</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {filtered.map((d) => (
                  <tr key={d.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => {
                          setSelected(d);
                          setResolutionNotes(d.resolution_notes ?? "");
                        }}
                        className="text-left font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                      >
                        {d.customer_name}
                      </button>
                      <p className="text-[#64748B]">{d.invoice_number ?? "Unlinked"}</p>
                    </td>
                    <td className="px-4 py-3 text-[#0F172A] capitalize">
                      {d.category.replace(/_/g, " ")}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#0F172A]">
                      {d.disputed_amount ? formatINR(d.disputed_amount) : "Unspecified"}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#64748B]">
                      {d.age_days}d
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={d.priority} />
                    </td>
                    <td className="px-4 py-3">
                      {d.pause_reminders ? (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#B45309]">
                          <PauseCircle className="h-3.5 w-3.5" aria-hidden="true" />
                          Paused
                        </span>
                      ) : (
                        <span className="text-[#64748B]">Active</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setSelected(d);
                          setResolutionNotes(d.resolution_notes ?? "");
                        }}
                      >
                        Open
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableShell>
        )}
      </div>

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={selected ? selected.category.replace(/_/g, " ") : "Dispute"}
        subtitle={
          selected ? `${selected.customer_name} · ${selected.invoice_number ?? "Unlinked"}` : ""
        }
        widthClass="max-w-lg"
      >
        {selected && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <StatusBadge status={selected.status} />
                <StatusBadge status={selected.priority} />
              </div>
              <span className="text-[#64748B]">Opened {formatShortDate(selected.created_at)}</span>
            </div>
            <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
              <p className="text-[10px] font-semibold text-[#64748B] uppercase">Description</p>
              <p className="mt-1 leading-relaxed text-[#0F172A]">{selected.description}</p>
            </div>
            {selected.pause_reminders && (
              <div className="rounded border border-[#FDE68A] bg-[#FFFBEB] px-3 py-2 text-[#92400E]">
                Automated reminders are paused for this affected invoice only.
              </div>
            )}
            {canWrite && selected.status !== "resolved" && (
              <div className="space-y-3 border-t border-[#E2E8F0] pt-4">
                <Field label="Resolution / Investigation Notes" htmlFor="disp-notes">
                  <Textarea
                    id="disp-notes"
                    rows={3}
                    value={resolutionNotes}
                    onChange={(e) => setResolutionNotes(e.target.value)}
                    placeholder="Record credit note reference, dispatch proof, or buyer confirmation…"
                  />
                </Field>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      updateMutation.mutate({
                        id: selected.id,
                        status: "under_investigation",
                        notes: resolutionNotes,
                      })
                    }
                  >
                    Mark Investigating
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() =>
                      updateMutation.mutate({
                        id: selected.id,
                        status: "resolved",
                        notes: resolutionNotes || "Resolved after review in workspace.",
                      })
                    }
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    Resolve & Resume
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}
      </Drawer>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Log Invoice Dispute"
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
          <Field label="Affected Invoice (Optional)" htmlFor="dc-inv">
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
                <option value="quantity_mismatch">Quantity Mismatch</option>
                <option value="price_mismatch">Price Mismatch</option>
                <option value="damaged_goods">Damaged Goods</option>
                <option value="gst_discrepancy">GST / Tax Discrepancy</option>
                <option value="delivery_issue">Delivery Issue</option>
                <option value="general_invoice_dispute">General Dispute</option>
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
          <Field label="Disputed Amount (INR, optional)" htmlFor="dc-amt">
            <Input
              id="dc-amt"
              value={disputedAmount}
              onChange={(e) => setDisputedAmount(e.target.value)}
            />
          </Field>
          <Field label="Description" htmlFor="dc-desc" required>
            <Textarea
              id="dc-desc"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[#0F172A]">
            <input
              type="checkbox"
              checked={pauseReminders}
              onChange={(e) => setPauseReminders(e.target.checked)}
              className="rounded border-[#CBD5E1] text-[#2563EB]"
            />
            Pause automated reminders for this invoice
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
              {createMutation.isPending ? "Saving…" : "Create Dispute"}
            </Button>
          </div>
        </div>
      </Modal>
    </WorkspaceLayout>
  );
}
