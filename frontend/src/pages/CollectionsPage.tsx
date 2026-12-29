import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, CheckSquare, ListChecks, Plus, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Modal } from "@/components/ui/Overlay";
import {
  Button,
  Card,
  Field,
  Input,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  Tabs,
  ToastBanner,
} from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

interface SummaryResp {
  as_of_date: string;
  overdue_invoices_count: number;
  open_promises_count: number;
  broken_promises_count: number;
  open_disputes_count: number;
  pending_approvals_count: number;
  open_tasks_count: number;
}

interface UnifiedActionItem {
  id: string;
  raw_task_id?: string;
  action_type: string;
  source_engine: string;
  priority: string;
  customer_id: string | null;
  customer_name: string;
  invoice_id: string | null;
  invoice_number: string | null;
  amount: string;
  reason: string;
  recommended_next_step: string;
  due_date: string;
  status: string;
  requires_approval: boolean;
  target_route: string;
}

interface UnifiedActionsResp {
  as_of_date: string;
  total_actions: number;
  counts_by_type: Record<string, number>;
  items: UnifiedActionItem[];
}

interface TaskItem {
  id: string;
  customer_name: string;
  invoice_number: string | null;
  title: string;
  priority: string;
  status: string;
  paused_reason: string | null;
  scheduled_for: string | null;
}

interface ApprovalItem {
  id: string;
  action_type: string;
  customer_name: string | null;
  invoice_number: string | null;
  explanation: string;
  risk_level: string;
  status: string;
}

export function CollectionsPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"unified" | "tasks" | "overdue" | "approvals">("unified");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [searchFilter, setSearchFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [customerId, setCustomerId] = useState("");
  const [invoiceId, setInvoiceId] = useState("");
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState("medium");
  const [scheduledFor, setScheduledFor] = useState(todayIsoDate());
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const summaryQuery = useQuery({
    queryKey: ["collections-summary"],
    queryFn: () => apiRequest<SummaryResp>("/api/v1/collections/summary"),
  });

  const unifiedQuery = useQuery({
    queryKey: ["action-centre", categoryFilter, priorityFilter, searchFilter],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (categoryFilter) qs.set("category", categoryFilter);
      if (priorityFilter) qs.set("priority", priorityFilter);
      if (searchFilter.trim()) qs.set("search", searchFilter.trim());
      const s = qs.toString();
      return apiRequest<UnifiedActionsResp>(`/api/v1/action-centre${s ? `?${s}` : ""}`);
    },
    enabled: tab === "unified",
  });

  const tasksQuery = useQuery({
    queryKey: ["collections-tasks"],
    queryFn: () => apiRequest<TaskItem[]>("/api/v1/collections/tasks"),
  });

  const overdueQuery = useQuery({
    queryKey: ["action-centre-overdue"],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>("/api/v1/invoices?overdue_only=true&limit=50"),
    enabled: tab === "overdue",
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: () => apiRequest<ApprovalItem[]>("/api/v1/approvals?status=pending"),
    enabled: tab === "approvals",
  });

  const customersQuery = useQuery({
    queryKey: ["customers-select"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: showCreate,
  });

  const customerInvoicesQuery = useQuery({
    queryKey: ["task-customer-invoices", customerId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${customerId}&limit=50`,
      ),
    enabled: showCreate && Boolean(customerId),
  });

  const createTaskMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/collections/tasks", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customerId,
          invoice_id: invoiceId || undefined,
          title: title.trim(),
          priority,
          scheduled_for: scheduledFor,
        }),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setCustomerId("");
      setInvoiceId("");
      setTitle("");
      setErrMsg(null);
      setFeedback("Follow-up task added to the Action Centre.");
      queryClient.invalidateQueries({ queryKey: ["collections-tasks"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
      queryClient.invalidateQueries({ queryKey: ["action-centre"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to create task."),
  });

  const completeTaskMutation = useMutation({
    mutationFn: (taskId: string) =>
      apiRequest(`/api/v1/action-centre/tasks/${taskId}/complete`, {
        method: "POST",
        body: JSON.stringify({ completion_notes: "Marked complete in Action Centre." }),
      }),
    onSuccess: () => {
      setFeedback("Collection task marked completed.");
      queryClient.invalidateQueries({ queryKey: ["action-centre"] });
      queryClient.invalidateQueries({ queryKey: ["collections-tasks"] });
      queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    },
    onError: (err) =>
      setErrMsg(err instanceof Error ? err.message : "Failed to complete collection task."),
  });

  const data = summaryQuery.data;
  const tasks = tasksQuery.data ?? [];
  const unifiedItems = unifiedQuery.data?.items ?? [];
  const overdueItems = overdueQuery.data?.items ?? [];
  const pendingApprovals = approvalsQuery.data ?? [];

  return (
    <WorkspaceLayout
      title="Action Centre"
      subtitle="Unified, deduplicated operational queue aggregating Disputes, Approvals, Promises, Tasks, CustomerIQ, PredictIQ & CashIQ"
      breadcrumbs={[{ label: "Workspace", to: "/" }, { label: "Action Centre" }]}
      actions={
        <div className="flex flex-wrap gap-2">
          <Link
            to="/msme-protection"
            className="rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC]"
          >
            MSME Protection
          </Link>
          <Link
            to="/settings"
            className="rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC]"
          >
            Collection Policy
          </Link>
          {canWrite && (
            <Button
              variant="primary"
              size="md"
              onClick={() => {
                setShowCreate(true);
                setErrMsg(null);
              }}
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              New Task
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && <ErrorBanner message={errMsg} />}
        {summaryQuery.isError && (
          <ErrorBanner
            message="Failed to load Action Centre summary."
            onRetry={() => summaryQuery.refetch()}
          />
        )}

        {data && (
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <KpiCard label="Overdue" value={data.overdue_invoices_count} tone="danger" />
            <KpiCard label="Approvals" value={data.pending_approvals_count} tone="primary" />
            <KpiCard label="Promises" value={data.open_promises_count} />
            <KpiCard label="Broken" value={data.broken_promises_count} tone="warning" />
            <KpiCard label="Disputes" value={data.open_disputes_count} tone="danger" />
            <KpiCard label="Open Tasks" value={data.open_tasks_count} />
          </section>
        )}

        <Tabs
          ariaLabel="Action Centre queues"
          value={tab}
          onChange={setTab}
          tabs={[
            {
              id: "unified",
              label: "Unified Queue",
              count: unifiedQuery.data?.total_actions,
            },
            { id: "tasks", label: "Follow-Up Tasks", count: tasks.length },
            { id: "overdue", label: "Overdue Bills", count: data?.overdue_invoices_count },
            { id: "approvals", label: "Pending Approvals", count: data?.pending_approvals_count },
          ]}
        />

        {tab === "unified" && (
          <div className="space-y-4">
            <Card>
              <div className="flex flex-wrap items-center gap-3 p-3.5">
                <div className="relative min-w-[200px] flex-1">
                  <Search
                    className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-[#94A3B8]"
                    aria-hidden="true"
                  />
                  <Input
                    aria-label="Search unified actions"
                    placeholder="Filter by buyer, invoice, or reason…"
                    value={searchFilter}
                    onChange={(e) => setSearchFilter(e.target.value)}
                    className="pl-8"
                  />
                </div>
                <Select
                  aria-label="Filter by action type"
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                  className="w-auto"
                >
                  <option value="">All categories</option>
                  <option value="dispute_review">Dispute Review</option>
                  <option value="approval_review">Pending Approvals</option>
                  <option value="broken_promise">Broken Commitments</option>
                  <option value="cash_shortage">Cash Shortfalls</option>
                  <option value="open_task">Open Tasks</option>
                  <option value="behaviour_drift">Behaviour Drift</option>
                  <option value="high_risk_invoice">High-Risk Invoices</option>
                </Select>
                <Select
                  aria-label="Filter by priority"
                  value={priorityFilter}
                  onChange={(e) => setPriorityFilter(e.target.value)}
                  className="w-auto"
                >
                  <option value="">All priorities</option>
                  <option value="critical">Critical</option>
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </Select>
              </div>
            </Card>

            {unifiedQuery.isLoading && <SkeletonTable rows={5} cols={6} />}
            {unifiedQuery.isError && (
              <ErrorBanner
                message="Failed to load unified Action Centre queue."
                onRetry={() => unifiedQuery.refetch()}
              />
            )}
            {!unifiedQuery.isLoading && !unifiedQuery.isError && unifiedItems.length === 0 && (
              <EmptyState
                icon={<CheckSquare className="h-5 w-5" aria-hidden="true" />}
                title="Queue is clear"
                description="No open actions match the current filters across PredictIQ, CustomerIQ, AgentIQ, RecoverIQ, or CashIQ."
              />
            )}
            {unifiedItems.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[860px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Priority / Engine</th>
                      <th className="px-4 py-3">Account / Invoice</th>
                      <th className="px-4 py-3">Reason &amp; Next Step</th>
                      <th className="px-4 py-3 text-right">Amount</th>
                      <th className="px-4 py-3">Due</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {unifiedItems.map((it) => (
                      <tr key={it.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <div className="flex flex-col items-start gap-1">
                            <StatusBadge status={it.priority} />
                            <span className="rounded bg-[#EFF6FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#2563EB]">
                              {it.source_engine}
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-[#0F172A]">{it.customer_name}</p>
                          <p className="text-[11px] text-[#64748B]">
                            {it.invoice_number ?? it.action_type.replace(/_/g, " ")}
                          </p>
                        </td>
                        <td className="max-w-[320px] px-4 py-3">
                          <p className="font-medium text-[#0F172A]">{it.reason}</p>
                          <p className="mt-0.5 text-[11px] text-[#64748B]">
                            {it.recommended_next_step}
                          </p>
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                          {Number(it.amount) > 0 ? formatINR(it.amount) : "—"}
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">{formatShortDate(it.due_date)}</td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-2">
                            {canWrite && it.action_type === "open_task" && it.raw_task_id && (
                              <Button
                                variant="secondary"
                                disabled={completeTaskMutation.isPending}
                                onClick={() => completeTaskMutation.mutate(it.raw_task_id!)}
                              >
                                <CheckCircle2
                                  className="h-3.5 w-3.5 text-[#16A34A]"
                                  aria-hidden="true"
                                />
                                Done
                              </Button>
                            )}
                            <Link
                              to={it.target_route}
                              className="inline-flex items-center gap-1 font-medium text-[#2563EB] hover:underline"
                            >
                              Open <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </div>
        )}

        {tab === "tasks" && (
          <>
            {tasksQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
            {!tasksQuery.isLoading && tasks.length === 0 && (
              <EmptyState
                icon={<ListChecks className="h-5 w-5" aria-hidden="true" />}
                title="No follow-up tasks scheduled"
                description="Create a task for any buyer or approve AgentIQ/Cash Rescue proposals to populate this operational queue."
              />
            )}
            {tasks.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[720px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Task</th>
                      <th className="px-4 py-3">Customer / Invoice</th>
                      <th className="px-4 py-3">Scheduled</th>
                      <th className="px-4 py-3">Priority</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {tasks.map((t) => (
                      <tr key={t.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <p className="font-semibold text-[#0F172A]">{t.title}</p>
                          {t.paused_reason && (
                            <p className="text-[11px] text-[#B45309]">{t.paused_reason}</p>
                          )}
                        </td>
                        <td className="px-4 py-3 text-[#475569]">
                          {t.customer_name}
                          {t.invoice_number ? ` · ${t.invoice_number}` : ""}
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(t.scheduled_for)}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={t.priority} />
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={t.status} />
                        </td>
                        <td className="px-4 py-3 text-right">
                          {canWrite && t.status === "open" && (
                            <Button
                              variant="secondary"
                              disabled={completeTaskMutation.isPending}
                              onClick={() => completeTaskMutation.mutate(t.id)}
                            >
                              Complete
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}

        {tab === "overdue" && (
          <>
            {overdueQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
            {!overdueQuery.isLoading && overdueItems.length === 0 && (
              <EmptyState
                title="No overdue invoices"
                description="All open invoices are currently within their contractual due dates."
              />
            )}
            {overdueItems.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[700px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Invoice</th>
                      <th className="px-4 py-3">Customer</th>
                      <th className="px-4 py-3">Due Date</th>
                      <th className="px-4 py-3 text-right">DPD</th>
                      <th className="px-4 py-3 text-right">Outstanding</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {overdueItems.map((inv) => (
                      <tr key={inv.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3 font-semibold text-[#0F172A]">
                          {inv.invoice_number}
                        </td>
                        <td className="px-4 py-3 text-[#475569]">{inv.customer_name}</td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(inv.due_date)}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#DC2626]">
                          {inv.days_past_due}d
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                          {formatINR(inv.outstanding_amount)}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <Link
                            to={`/invoices?invoice=${inv.id}`}
                            className="inline-flex items-center gap-1 font-medium text-[#2563EB] hover:underline"
                          >
                            Inspect <ArrowRight className="h-3 w-3" aria-hidden="true" />
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}

        {tab === "approvals" && (
          <Card>
            <SectionHeader
              title="Pending Human Approvals"
              description="Review, edit, approve, or reject proposals in the Approvals Centre."
              actions={
                <Link
                  to="/approvals"
                  className="text-xs font-medium text-[#2563EB] hover:underline"
                >
                  Open full inbox →
                </Link>
              }
            />
            <div className="divide-y divide-[#E2E8F0]">
              {approvalsQuery.isLoading && (
                <div className="p-4">
                  <SkeletonTable rows={3} cols={3} />
                </div>
              )}
              {!approvalsQuery.isLoading && pendingApprovals.length === 0 && (
                <div className="p-6 text-center text-xs text-[#64748B]">
                  <CheckSquare className="mx-auto mb-2 h-5 w-5 text-[#94A3B8]" aria-hidden="true" />
                  No pending approvals right now.
                </div>
              )}
              {pendingApprovals.map((a) => (
                <div
                  key={a.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-xs"
                >
                  <div>
                    <p className="font-semibold text-[#0F172A] capitalize">
                      {a.action_type.replace(/_/g, " ")}
                    </p>
                    <p className="mt-0.5 text-[#475569]">{a.explanation}</p>
                    <p className="mt-0.5 text-[11px] text-[#64748B]">
                      {a.customer_name ?? "Organization-level"}
                      {a.invoice_number ? ` · ${a.invoice_number}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={a.risk_level} />
                    <Link
                      to="/approvals"
                      className="rounded-md bg-[#2563EB] px-3 py-1.5 font-medium text-white hover:bg-[#1D4ED8]"
                    >
                      Review
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </Card>
        )}
      </div>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Create Follow-Up Task"
        maxWidth="max-w-md"
      >
        {errMsg && (
          <div className="mb-3">
            <ErrorBanner message={errMsg} />
          </div>
        )}
        <div className="space-y-3">
          <Field label="Customer" htmlFor="task-cust" required>
            <Select
              id="task-cust"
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
          <Field label="Invoice (Optional)" htmlFor="task-inv">
            <Select id="task-inv" value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)}>
              <option value="">General account follow-up</option>
              {(customerInvoicesQuery.data?.items ?? []).map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Task Title" htmlFor="task-title" required>
            <Input
              id="task-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Call accounts team regarding overdue bill"
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Priority" htmlFor="task-prio">
              <Select id="task-prio" value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </Select>
            </Field>
            <Field label="Scheduled For" htmlFor="task-date">
              <Input
                id="task-date"
                type="date"
                value={scheduledFor}
                onChange={(e) => setScheduledFor(e.target.value)}
              />
            </Field>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={!customerId || !title.trim() || createTaskMutation.isPending}
              onClick={() => createTaskMutation.mutate()}
            >
              {createTaskMutation.isPending ? "Saving…" : "Create Task"}
            </Button>
          </div>
        </div>
      </Modal>
    </WorkspaceLayout>
  );
}
