import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Eye,
  Info,
  Link2,
  Lock,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
} from "lucide-react";
import { useMemo, useState } from "react";
import { ConfirmDialog, Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  KpiCard,
  Select,
  TableShell,
  Tabs,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { PAYMENTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { appEnv } from "@/utils/env";
import { formatINR, formatShortDate } from "@/utils/format";

interface SimulatorStatus {
  provider: string;
  payment_mode: string;
  simulator_enabled: boolean;
  demo_only: boolean;
  is_demo_workspace: boolean;
  can_create_links: boolean;
  live_mode_disabled: boolean;
  status_label: string;
  message: string;
  public_frontend_url: string;
}

interface SimLinkSummary {
  active_links: number;
  awaiting_payment: string;
  payments_received: string;
  payments_received_count: number;
  expired_links: number;
}

interface SimLinkItem {
  id: string;
  invoice_id: string;
  customer_id: string;
  customer_name: string;
  invoice_number: string;
  invoice_due_date: string;
  invoice_outstanding: string;
  disputed_amount: string;
  eligible_amount: string;
  provider: string;
  mode: string;
  is_simulated: boolean;
  provider_link_id: string | null;
  short_url: string | null;
  amount: string;
  paid_amount: string;
  remaining_amount: string;
  allow_partial_payments: boolean;
  currency: string;
  status: string;
  last_outcome: string | null;
  latest_attempt_status: string | null;
  latest_attempt_id: string | null;
  receipt_number: string | null;
  has_pending_attempt: boolean;
  attempt_count: number;
  payment_id: string | null;
  expires_at: string | null;
  created_at: string;
}

interface SimLinkListResponse {
  summary: SimLinkSummary;
  items: SimLinkItem[];
}

interface SimLinkDetail {
  id: string;
  provider: string;
  mode: string;
  is_simulated: boolean;
  provider_link_id: string | null;
  short_url: string | null;
  description: string | null;
  amount: string;
  paid_amount: string;
  remaining_amount: string;
  allow_partial_payments: boolean;
  currency: string;
  status: string;
  last_outcome: string | null;
  receipt_number: string | null;
  payment_id: string | null;
  expires_at: string | null;
  created_at: string;
  customer: { id: string; display_name: string };
  invoice: {
    id: string;
    invoice_number: string;
    invoice_date: string;
    due_date: string;
    total_amount: string;
    paid_amount: string;
    outstanding_amount: string;
    disputed_amount: string;
    eligible_amount: string;
    has_active_dispute: boolean;
    status: string;
  };
  attempts: Array<{
    id: string;
    attempt_ref: string;
    event_id: string;
    method: string;
    amount: string;
    remaining_after_payment: string | null;
    status: string;
    outcome: string;
    receipt_number: string | null;
    reconciliation_ref: string | null;
    failure_reason: string | null;
    payment_id: string | null;
    reconciled_at: string | null;
    created_at: string;
  }>;
  timeline: Array<{
    event: string;
    label: string;
    timestamp: string;
    amount: string | null;
    status: string;
    reference?: string;
    receipt_number?: string | null;
  }>;
}

interface InvoiceEligibleBreakdown {
  invoice_id: string;
  invoice_number: string;
  status: string;
  total_amount: string;
  paid_amount: string;
  outstanding_amount: string;
  disputed_amount: string;
  eligible_amount: string;
  has_active_dispute: boolean;
  dispute_requires_review: boolean;
}

interface ReminderDraftResp {
  language: string;
  payment_link: string;
  customer_name: string;
  invoice_number: string;
  amount: string;
  message: string;
  external_send_disabled: boolean;
}

interface MerchantConfig {
  configured: boolean;
  provider: string;
  mode: string;
  live_mode_disabled: boolean;
  credential_source: "env" | "org_db" | string;
  allowed_organization_configured: boolean;
  organization_allowed: boolean;
  key_id_masked: string;
  webhook_secret_configured: boolean;
  verified_at: string | null;
  status: "connected" | "configured" | "not_configured" | string;
  status_label: string;
  message: string;
}

interface LinkItem {
  id: string;
  customer_name: string;
  invoice_number: string;
  provider: string;
  mode: string;
  provider_link_id: string | null;
  short_url: string | null;
  amount: string;
  status: string;
  created_at?: string;
}

interface ReconEvent {
  id: string;
  provider: string;
  event_id: string;
  event_type: string;
  signature_valid: boolean;
  processing_status: string;
  error_message: string | null;
  received_at: string;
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

function formatCredentialSource(source: string): string {
  if (source === "env") return "Backend Environment";
  if (source === "org_db") return "Organization Database";
  return source;
}

function statusPillClasses(status: string): string {
  if (status === "connected") return "border-[#BBF7D0] bg-[#F0FDF4] text-[#16A34A]";
  if (status === "configured") return "border-[#BFDBFE] bg-[#EFF6FF] text-[#2563EB]";
  return "border-[#FDE68A] bg-[#FFFBEB] text-[#D97706]";
}

function linkStatusLabel(status: string): string {
  const map: Record<string, string> = {
    created: "Active",
    partially_paid: "Partially Paid",
    paid: "Paid",
    expired: "Expired",
    cancelled: "Cancelled",
    succeeded: "Succeeded",
    failed: "Failed",
    pending: "Pending",
  };
  return map[status] ?? status.replace(/_/g, " ");
}

function defaultExpiryDate(daysAhead = 7): string {
  const d = new Date();
  d.setDate(d.getDate() + daysAhead);
  return d.toISOString().slice(0, 10);
}

export function RecoverIQPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();

  const simStatusQuery = useQuery({
    queryKey: ["simulator-status"],
    queryFn: () => apiRequest<SimulatorStatus>("/api/v1/simulator/status"),
    retry: false,
  });

  const isSimulatorActive = Boolean(
    simStatusQuery.data &&
    typeof simStatusQuery.data === "object" &&
    !Array.isArray(simStatusQuery.data) &&
    simStatusQuery.data.can_create_links === true,
  );

  // Simulator dashboard state
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [paymentStatusFilter, setPaymentStatusFilter] = useState("all");
  const [showSimCreate, setShowSimCreate] = useState(false);
  const [selectedCustId, setSelectedCustId] = useState("");
  const [simInvoiceId, setSimInvoiceId] = useState("");
  const [simAmount, setSimAmount] = useState("");
  const [simAllowPartial, setSimAllowPartial] = useState(true);
  const [simExpiryDate, setSimExpiryDate] = useState(() => defaultExpiryDate(7));
  const [simDescription, setSimDescription] = useState("");
  const [detailLinkId, setDetailLinkId] = useState<string | null>(null);
  const [simCancelTarget, setSimCancelTarget] = useState<SimLinkItem | null>(null);
  const [reminderLang, setReminderLang] = useState<"english" | "hinglish" | "hindi" | "marathi">(
    "english",
  );
  const [reminderText, setReminderText] = useState("");
  const [reminderOpenFor, setReminderOpenFor] = useState<string | null>(null);

  // Legacy / Razorpay mode state
  const [tab, setTab] = useState<"links" | "recon" | "tasks">("links");
  const [showCreate, setShowCreate] = useState(false);
  const [invoiceId, setInvoiceId] = useState("");
  const [amount, setAmount] = useState("");
  const [cancelTarget, setCancelTarget] = useState<LinkItem | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  // --- Simulator queries ---
  const simLinksQuery = useQuery({
    queryKey: ["sim-links", search, statusFilter, paymentStatusFilter],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (search.trim()) qs.set("search", search.trim());
      if (statusFilter !== "all") qs.set("status", statusFilter);
      if (paymentStatusFilter !== "all") qs.set("payment_status", paymentStatusFilter);
      const q = qs.toString();
      return apiRequest<SimLinkListResponse>(`/api/v1/simulator/payment-links${q ? `?${q}` : ""}`);
    },
    enabled: isSimulatorActive,
    refetchOnWindowFocus: true,
  });

  const simDetailQuery = useQuery({
    queryKey: ["sim-link-detail", detailLinkId],
    queryFn: () => apiRequest<SimLinkDetail>(`/api/v1/simulator/payment-links/${detailLinkId}`),
    enabled: isSimulatorActive && Boolean(detailLinkId),
    refetchOnWindowFocus: true,
  });

  const customersQuery = useQuery({
    queryKey: ["sim-customers"],
    queryFn: () => apiRequest<PaginatedResponse<CustomerItem>>("/api/v1/customers?limit=100"),
    enabled: isSimulatorActive && showSimCreate,
  });

  const eligibleBreakdownQuery = useQuery({
    queryKey: ["sim-invoice-eligible", simInvoiceId],
    queryFn: () =>
      apiRequest<InvoiceEligibleBreakdown>(`/api/v1/simulator/invoices/${simInvoiceId}/eligible`),
    enabled: isSimulatorActive && showSimCreate && Boolean(simInvoiceId),
  });

  const reminderQuery = useQuery({
    queryKey: ["sim-reminder", reminderOpenFor, reminderLang],
    queryFn: async () => {
      const res = await apiRequest<ReminderDraftResp>(
        `/api/v1/simulator/payment-links/${reminderOpenFor}/reminder?language=${reminderLang}`,
      );
      setReminderText(res.message);
      return res;
    },
    enabled: isSimulatorActive && Boolean(reminderOpenFor),
  });

  // --- Shared / Razorpay queries ---
  const cfgQuery = useQuery({
    queryKey: ["recoveriq-config"],
    queryFn: () => apiRequest<MerchantConfig>("/api/v1/recoveriq/config"),
    enabled: !isSimulatorActive,
  });

  const verifyMutation = useMutation({
    mutationFn: () => apiRequest<MerchantConfig>("/api/v1/recoveriq/config?verify=true"),
    onSuccess: (updated) => {
      queryClient.setQueryData(["recoveriq-config"], updated);
    },
  });

  const linksQuery = useQuery({
    queryKey: ["recoveriq-links"],
    queryFn: () => apiRequest<LinkItem[]>("/api/v1/recoveriq/payment-links"),
    enabled: !isSimulatorActive,
  });

  const reconQuery = useQuery({
    queryKey: ["recoveriq-recon"],
    queryFn: () => apiRequest<ReconEvent[]>("/api/v1/recoveriq/reconciliation-queue"),
    enabled: !isSimulatorActive && tab === "recon",
  });

  const tasksQuery = useQuery({
    queryKey: ["collections-tasks"],
    queryFn: () => apiRequest<TaskItem[]>("/api/v1/collections/tasks"),
    enabled: !isSimulatorActive && tab === "tasks",
  });

  const invoicesQuery = useQuery({
    queryKey: ["invoices-for-link"],
    queryFn: () => apiRequest<PaginatedResponse<InvoiceItem>>("/api/v1/invoices?limit=100"),
    enabled: showCreate || showSimCreate,
  });

  // --- Mutations ---
  const createSimLinkMutation = useMutation({
    mutationFn: () => {
      const expiresAtIso = simExpiryDate ? `${simExpiryDate}T18:29:59Z` : undefined;
      return apiRequest<SimLinkDetail>("/api/v1/simulator/payment-links", {
        method: "POST",
        body: JSON.stringify({
          invoice_id: simInvoiceId,
          amount: Number(simAmount).toFixed(2),
          allow_partial_payments: simAllowPartial,
          expires_at: expiresAtIso,
          description: simDescription.trim() || undefined,
        }),
      });
    },
    onSuccess: (created) => {
      setShowSimCreate(false);
      setSelectedCustId("");
      setSimInvoiceId("");
      setSimAmount("");
      setSimDescription("");
      setActionErr(null);
      setDetailLinkId(created.id);
      setFeedback("Demonstration payment link created.");
      queryClient.invalidateQueries({ queryKey: ["sim-links"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Failed to create demo payment link.");
    },
  });

  const cancelSimLinkMutation = useMutation({
    mutationFn: (id: string) =>
      apiRequest<SimLinkDetail>(`/api/v1/simulator/payment-links/${id}/cancel`, {
        method: "POST",
      }),
    onSuccess: (updated) => {
      setSimCancelTarget(null);
      setActionErr(null);
      setFeedback("Payment link cancelled.");
      queryClient.invalidateQueries({ queryKey: ["sim-links"] });
      queryClient.setQueryData(["sim-link-detail", updated.id], updated);
    },
    onError: (err) => {
      setSimCancelTarget(null);
      setActionErr(err instanceof Error ? err.message : "Failed to cancel payment link.");
    },
  });

  const resolvePendingMutation = useMutation({
    mutationFn: (args: { attemptId: string; outcome: "success" | "failed" | "cancelled" }) =>
      apiRequest(`/api/v1/simulator/attempts/${args.attemptId}/resolve-pending`, {
        method: "POST",
        body: JSON.stringify({ outcome: args.outcome }),
      }),
    onSuccess: () => {
      setFeedback("Pending payment status updated.");
      queryClient.invalidateQueries({ queryKey: ["sim-links"] });
      queryClient.invalidateQueries({ queryKey: ["sim-link-detail", detailLinkId] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Failed to resolve pending payment.");
    },
  });

  const createLinkMutation = useMutation({
    mutationFn: () =>
      apiRequest("/api/v1/recoveriq/payment-links", {
        method: "POST",
        body: JSON.stringify({ invoice_id: invoiceId, amount: amount.trim() }),
      }),
    onSuccess: () => {
      setShowCreate(false);
      setInvoiceId("");
      setAmount("");
      setActionErr(null);
      setFeedback("Payment link created.");
      queryClient.invalidateQueries({ queryKey: ["recoveriq-links"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Failed to create payment link.");
    },
  });

  const cancelLinkMutation = useMutation({
    mutationFn: (id: string) =>
      apiRequest(`/api/v1/recoveriq/payment-links/${id}/cancel`, { method: "POST" }),
    onSuccess: () => {
      setCancelTarget(null);
      setActionErr(null);
      setFeedback("Payment link cancelled.");
      queryClient.invalidateQueries({ queryKey: ["recoveriq-links"] });
    },
    onError: (err) => {
      setCancelTarget(null);
      setActionErr(err instanceof Error ? err.message : "Failed to cancel payment link.");
    },
  });

  const copyText = async (text: string, msg: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback(msg);
    } catch {
      setFeedback("Copy unavailable in this browser context.");
    }
  };

  const openInvoices = useMemo(
    () =>
      (invoicesQuery.data?.items ?? []).filter(
        (inv) => Number(inv.outstanding_amount) > 0 && inv.status !== "cancelled",
      ),
    [invoicesQuery.data],
  );

  const filteredSimInvoices = useMemo(
    () =>
      selectedCustId
        ? openInvoices.filter((inv) => inv.customer_id === selectedCustId)
        : openInvoices,
    [openInvoices, selectedCustId],
  );

  // ==================== SIMULATOR MODE DASHBOARD ====================
  if (isSimulatorActive) {
    const summary = simLinksQuery.data?.summary;
    const simItems = simLinksQuery.data?.items ?? [];
    const bd = eligibleBreakdownQuery.data;
    const detail = simDetailQuery.data;

    return (
      <WorkspaceLayout
        title="Payment links"
        subtitle="Create payment links and track customer payments."
        breadcrumbs={[
          { label: "Home", to: "/" },
          { label: "Payments", to: "/payments" },
          { label: "Payment links" },
        ]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#BFDBFE] bg-[#EFF6FF] px-3 py-1.5 text-xs font-semibold text-[#1D4ED8]">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              Demo payments enabled
            </span>
            <Button
              variant="secondary"
              size="md"
              onClick={() => simLinksQuery.refetch()}
              aria-label="Refresh payment links"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${simLinksQuery.isFetching ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </Button>
            {canWrite && (
              <Button
                variant="primary"
                size="md"
                onClick={() => {
                  setActionErr(null);
                  setShowSimCreate(true);
                }}
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                Create payment link
              </Button>
            )}
          </div>
        }
      >
        <SectionSubNav ariaLabel="Payments sections" items={PAYMENTS_SUBNAV} />

        <div className="space-y-5">
          {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
          {actionErr && !showSimCreate && <ErrorBanner message={actionErr} />}

          {/* Compact demo provenance note */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#FCD34D] bg-[#FFFBEB] px-3.5 py-2 text-xs text-[#B45309]">
            <span>
              Demo payment links simulate checkout and reconcile through the CollectIQ ledger
              without transferring real money.
            </span>
          </div>

          {/* 4 real backend KPIs */}
          <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <KpiCard
              label="Active links"
              value={summary?.active_links ?? 0}
              meta="Open & payable"
            />
            <KpiCard
              label="Awaiting payment"
              value={formatINR(summary?.awaiting_payment ?? "0.00")}
              tone="primary"
              meta="Deduplicated by invoice"
            />
            <KpiCard
              label="Payments received"
              value={formatINR(summary?.payments_received ?? "0.00")}
              tone="success"
              meta={`${summary?.payments_received_count ?? 0} simulated receipt(s)`}
            />
            <KpiCard
              label="Expired links"
              value={summary?.expired_links ?? 0}
              meta="No longer payable"
            />
          </section>

          {/* Search & Filters */}
          <div className="flex flex-col gap-3 rounded-lg border border-[#E2E8F0] bg-white p-3 sm:flex-row sm:items-center">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[#94A3B8]"
                aria-hidden="true"
              />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search customer or invoice number…"
                className="pl-9"
                aria-label="Search payment links"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <div className="w-40 shrink-0">
                <Select
                  aria-label="Filter by link status"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                >
                  <option value="all">All statuses</option>
                  <option value="created">Active</option>
                  <option value="partially_paid">Partially paid</option>
                  <option value="paid">Paid</option>
                  <option value="expired">Expired</option>
                  <option value="cancelled">Cancelled</option>
                </Select>
              </div>
              <div className="w-40 shrink-0">
                <Select
                  aria-label="Filter by payment status"
                  value={paymentStatusFilter}
                  onChange={(e) => setPaymentStatusFilter(e.target.value)}
                >
                  <option value="all">All attempts</option>
                  <option value="unpaid">Unpaid</option>
                  <option value="succeeded">Succeeded</option>
                  <option value="pending">Pending</option>
                  <option value="failed">Failed</option>
                </Select>
              </div>
            </div>
          </div>

          {simLinksQuery.isLoading && <SkeletonTable rows={4} cols={7} />}
          {simLinksQuery.isError && (
            <ErrorBanner
              message="Failed to load payment links."
              onRetry={() => simLinksQuery.refetch()}
            />
          )}

          {!simLinksQuery.isLoading && !simLinksQuery.isError && simItems.length === 0 && (
            <EmptyState
              icon={<Link2 className="h-5 w-5" aria-hidden="true" />}
              title="No payment links match"
              description="Create a demonstration payment link for an open invoice to test the customer checkout and automatic ledger reconciliation."
            />
          )}

          {simItems.length > 0 && (
            <TableShell>
              <table className="w-full min-w-[880px] text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-4 py-3">Customer</th>
                    <th className="px-4 py-3">Invoice</th>
                    <th className="px-4 py-3 text-right">Requested</th>
                    <th className="px-4 py-3 text-right">Received</th>
                    <th className="px-4 py-3 text-right">Remaining</th>
                    <th className="px-4 py-3">Expiry</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {simItems.map((l) => (
                    <tr key={l.id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-[#0F172A]">{l.customer_name}</p>
                        <div className="mt-0.5 flex items-center gap-1.5">
                          <span className="inline-flex rounded border border-[#FCD34D] bg-[#FFFBEB] px-1.5 py-0.5 text-[10px] font-semibold text-[#B45309]">
                            Demo
                          </span>
                          {l.allow_partial_payments && (
                            <span className="text-[10px] text-[#64748B]">Partial allowed</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-medium text-[#0F172A]">{l.invoice_number}</p>
                        {Number(l.disputed_amount) > 0 && (
                          <p className="text-[10px] text-[#B45309]">
                            {formatINR(l.disputed_amount)} disputed hold
                          </p>
                        )}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-medium text-[#0F172A]">
                        {formatINR(l.amount)}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right text-[#047857]">
                        {formatINR(l.paid_amount)}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                        {formatINR(l.remaining_amount)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-[#64748B]">
                        {formatShortDate(l.expires_at)}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={l.status} label={linkStatusLabel(l.status)} />
                        {l.has_pending_attempt && (
                          <p className="mt-0.5 text-[10px] font-medium text-[#B45309]">
                            Pending attempt
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => setDetailLinkId(l.id)}>
                            <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                            Details
                          </Button>
                          {l.short_url &&
                            (l.status === "created" || l.status === "partially_paid") && (
                              <a
                                href={l.short_url}
                                target="_blank"
                                rel="noreferrer noopener"
                                className="inline-flex h-8 items-center gap-1 rounded-md border border-[#BFDBFE] bg-[#EFF6FF] px-2.5 text-[11px] font-semibold text-[#1D4ED8] hover:bg-[#DBEAFE]"
                              >
                                Checkout
                                <ExternalLink className="h-3 w-3" aria-hidden="true" />
                              </a>
                            )}
                          {canWrite &&
                            l.status !== "paid" &&
                            l.status !== "cancelled" &&
                            l.status !== "expired" && (
                              <Button
                                variant="ghost"
                                size="sm"
                                className="text-[#B91C1C] hover:bg-[#FEF2F2]"
                                onClick={() => setSimCancelTarget(l)}
                              >
                                Cancel
                              </Button>
                            )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableShell>
          )}
        </div>

        {/* Create Demo Payment Link Modal */}
        <Modal
          open={showSimCreate}
          onClose={() => setShowSimCreate(false)}
          title="Create demonstration payment link"
          subtitle="No real money will be transferred. Eligible amounts automatically exclude active disputes."
          maxWidth="max-w-lg"
        >
          {actionErr && (
            <div className="mb-3">
              <ErrorBanner message={actionErr} />
            </div>
          )}
          <div className="space-y-4">
            <Field label="Customer" htmlFor="sim-cust">
              <Select
                id="sim-cust"
                value={selectedCustId}
                onChange={(e) => {
                  setSelectedCustId(e.target.value);
                  setSimInvoiceId("");
                  setSimAmount("");
                }}
              >
                <option value="">All customers with open invoices</option>
                {(customersQuery.data?.items ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.display_name}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Open invoice" htmlFor="sim-inv" required>
              <Select
                id="sim-inv"
                value={simInvoiceId}
                onChange={async (e) => {
                  const id = e.target.value;
                  setSimInvoiceId(id);
                  setSimAmount("");
                  if (id) {
                    const info = await apiRequest<InvoiceEligibleBreakdown>(
                      `/api/v1/simulator/invoices/${id}/eligible`,
                    ).catch(() => null);
                    if (info && Number(info.eligible_amount) > 0) {
                      setSimAmount(info.eligible_amount);
                    }
                  }
                }}
              >
                <option value="">Select open invoice…</option>
                {filteredSimInvoices.map((inv) => (
                  <option key={inv.id} value={inv.id}>
                    {inv.invoice_number} — {inv.customer_name} ({formatINR(inv.outstanding_amount)})
                  </option>
                ))}
              </Select>
            </Field>

            {bd && (
              <div className="grid grid-cols-2 gap-2 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3 text-xs sm:grid-cols-4">
                <div>
                  <p className="text-[#64748B]">Invoice total</p>
                  <p className="tabular-nums font-semibold text-[#0F172A]">
                    {formatINR(bd.total_amount)}
                  </p>
                </div>
                <div>
                  <p className="text-[#64748B]">Already paid</p>
                  <p className="tabular-nums font-semibold text-[#047857]">
                    {formatINR(bd.paid_amount)}
                  </p>
                </div>
                <div>
                  <p className="text-[#64748B]">Disputed hold</p>
                  <p className="tabular-nums font-semibold text-[#B45309]">
                    {formatINR(bd.disputed_amount)}
                  </p>
                </div>
                <div>
                  <p className="text-[#64748B]">Eligible now</p>
                  <p className="tabular-nums font-bold text-[#1D4ED8]">
                    {formatINR(bd.eligible_amount)}
                  </p>
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label="Requested amount (INR)" htmlFor="sim-amt" required>
                <Input
                  id="sim-amt"
                  type="number"
                  min="1"
                  step="0.01"
                  value={simAmount}
                  onChange={(e) => setSimAmount(e.target.value)}
                  placeholder="100000.00"
                />
              </Field>
              <Field label="Expiry date" htmlFor="sim-exp" required>
                <Input
                  id="sim-exp"
                  type="date"
                  value={simExpiryDate}
                  onChange={(e) => setSimExpiryDate(e.target.value)}
                />
              </Field>
            </div>

            <label className="flex items-center gap-2 text-xs font-medium text-[#1E293B]">
              <input
                type="checkbox"
                checked={simAllowPartial}
                onChange={(e) => setSimAllowPartial(e.target.checked)}
                className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
              />
              Allow customer to make partial payments
            </label>

            <Field label="Description (optional)" htmlFor="sim-desc">
              <Input
                id="sim-desc"
                value={simDescription}
                onChange={(e) => setSimDescription(e.target.value)}
                placeholder="e.g. Settlement for overdue auto component lot"
              />
            </Field>

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="secondary" onClick={() => setShowSimCreate(false)}>
                Cancel
              </Button>
              <Button
                variant="primary"
                size="md"
                disabled={
                  !simInvoiceId ||
                  !simAmount.trim() ||
                  Number(simAmount) <= 0 ||
                  createSimLinkMutation.isPending
                }
                onClick={() => createSimLinkMutation.mutate()}
              >
                {createSimLinkMutation.isPending ? "Generating…" : "Generate demo link"}
              </Button>
            </div>
          </div>
        </Modal>

        {/* Payment Link Detail Drawer */}
        <Drawer
          open={Boolean(detailLinkId)}
          onClose={() => setDetailLinkId(null)}
          title={detail ? `${detail.invoice.invoice_number} · Payment link` : "Payment details"}
        >
          {simDetailQuery.isLoading && <SkeletonTable rows={3} cols={2} />}
          {detail && (
            <div className="space-y-5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusBadge status={detail.status} label={linkStatusLabel(detail.status)} />
                  <span className="inline-flex rounded border border-[#FCD34D] bg-[#FFFBEB] px-2 py-0.5 text-[11px] font-semibold text-[#B45309]">
                    Simulated payment
                  </span>
                </div>
                <span className="font-mono text-[11px] text-[#64748B]">
                  {detail.provider_link_id}
                </span>
              </div>

              <div className="grid grid-cols-2 gap-3 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
                <div>
                  <p className="text-[#64748B]">Customer</p>
                  <p className="font-semibold text-[#0F172A]">{detail.customer.display_name}</p>
                </div>
                <div>
                  <p className="text-[#64748B]">Invoice outstanding</p>
                  <p className="tabular-nums font-semibold text-[#0F172A]">
                    {formatINR(detail.invoice.outstanding_amount)}
                  </p>
                </div>
                <div>
                  <p className="text-[#64748B]">Requested / Paid</p>
                  <p className="tabular-nums font-semibold text-[#0F172A]">
                    {formatINR(detail.amount)} /{" "}
                    <span className="text-[#047857]">{formatINR(detail.paid_amount)}</span>
                  </p>
                </div>
                <div>
                  <p className="text-[#64748B]">Remaining on link</p>
                  <p className="tabular-nums font-bold text-[#1D4ED8]">
                    {formatINR(detail.remaining_amount)}
                  </p>
                </div>
              </div>

              {detail.short_url && (
                <div className="flex flex-wrap gap-2">
                  {(detail.status === "created" || detail.status === "partially_paid") && (
                    <>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => copyText(detail.short_url!, "Demo checkout link copied.")}
                      >
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                        Copy link
                      </Button>
                      <a
                        href={detail.short_url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="inline-flex h-8 items-center gap-1.5 rounded-md bg-[#2563EB] px-3 text-[11px] font-semibold text-white hover:bg-[#1D4ED8]"
                      >
                        Open checkout
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          setReminderLang("english");
                          setReminderOpenFor(detail.id);
                        }}
                      >
                        <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
                        Copy reminder
                      </Button>
                    </>
                  )}
                  {detail.payment_id && (
                    <a
                      href={`${appEnv.VITE_API_BASE_URL}/api/v1/simulator/payments/${detail.payment_id}/receipt.pdf`}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-3 text-[11px] font-semibold text-[#0F172A] hover:bg-[#F8FAFC]"
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      Demo receipt PDF
                    </a>
                  )}
                </div>
              )}

              {/* Attempts & Pending resolution */}
              <div>
                <h3 className="font-heading text-xs font-bold tracking-wide text-[#0F172A] uppercase">
                  Payment Attempts ({detail.attempts.length})
                </h3>
                {detail.attempts.length === 0 ? (
                  <p className="mt-2 text-[#64748B]">No checkout attempts yet.</p>
                ) : (
                  <div className="mt-2 space-y-2">
                    {detail.attempts.map((a) => (
                      <div
                        key={a.id}
                        className="rounded-lg border border-[#E2E8F0] bg-white p-3 space-y-1.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-[#0F172A]">
                            {a.attempt_ref}
                          </span>
                          <StatusBadge status={a.status} label={linkStatusLabel(a.status)} />
                        </div>
                        <p className="text-[#475569]">
                          <span className="tabular-nums font-semibold">{formatINR(a.amount)}</span>{" "}
                          via {a.method.toUpperCase()}
                          {a.reconciliation_ref ? ` · Recon: ${a.reconciliation_ref}` : ""}
                        </p>
                        {a.failure_reason && <p className="text-[#B91C1C]">{a.failure_reason}</p>}
                        {a.status === "pending" && canWrite && (
                          <div className="flex flex-wrap gap-2 pt-1">
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={resolvePendingMutation.isPending}
                              onClick={() =>
                                resolvePendingMutation.mutate({
                                  attemptId: a.id,
                                  outcome: "success",
                                })
                              }
                            >
                              Mark succeeded
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={resolvePendingMutation.isPending}
                              onClick={() =>
                                resolvePendingMutation.mutate({
                                  attemptId: a.id,
                                  outcome: "failed",
                                })
                              }
                            >
                              Mark failed
                            </Button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Chronological timeline */}
              <div>
                <h3 className="font-heading text-xs font-bold tracking-wide text-[#0F172A] uppercase">
                  Timeline
                </h3>
                <ol className="mt-2 space-y-2 border-l border-[#E2E8F0] pl-4">
                  {detail.timeline.map((t, i) => (
                    <li key={`${t.event}-${i}`} className="relative">
                      <span className="absolute top-1.5 -left-[21px] h-2.5 w-2.5 rounded-full bg-[#2563EB] ring-4 ring-white" />
                      <p className="font-medium text-[#0F172A]">{t.label}</p>
                      <p className="text-[11px] text-[#64748B]">
                        {formatShortDate(t.timestamp)}
                        {t.amount ? ` · ${formatINR(t.amount)}` : ""}
                        {t.receipt_number ? ` · ${t.receipt_number}` : ""}
                      </p>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          )}
        </Drawer>

        {/* Shareable Multilingual Reminder Draft Modal */}
        <Modal
          open={Boolean(reminderOpenFor)}
          onClose={() => setReminderOpenFor(null)}
          title="Copy payment reminder draft"
          subtitle="Preview, edit, and copy. Messages are never sent automatically."
          maxWidth="max-w-lg"
        >
          <div className="space-y-3">
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Reminder language">
              {(
                [
                  ["english", "English"],
                  ["hinglish", "Hinglish"],
                  ["hindi", "हिन्दी"],
                  ["marathi", "मराठी"],
                ] as const
              ).map(([code, label]) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setReminderLang(code)}
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
                    reminderLang === code
                      ? "border-[#2563EB] bg-[#EFF6FF] text-[#1D4ED8]"
                      : "border-[#E2E8F0] bg-white text-[#475569]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <Field label="Editable reminder text" htmlFor="rem-body">
              <Textarea
                id="rem-body"
                rows={9}
                value={reminderQuery.isFetching ? "Loading draft…" : reminderText}
                onChange={(e) => setReminderText(e.target.value)}
              />
            </Field>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setReminderOpenFor(null)}>
                Close
              </Button>
              <Button
                variant="primary"
                size="md"
                onClick={() => {
                  copyText(reminderText, "Reminder draft copied to clipboard.");
                  setReminderOpenFor(null);
                }}
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                Copy draft
              </Button>
            </div>
          </div>
        </Modal>

        <ConfirmDialog
          open={Boolean(simCancelTarget)}
          onClose={() => setSimCancelTarget(null)}
          onConfirm={() => simCancelTarget && cancelSimLinkMutation.mutate(simCancelTarget.id)}
          title="Cancel payment link"
          description={
            simCancelTarget
              ? `Cancel demonstration payment link for ${simCancelTarget.invoice_number} (${formatINR(simCancelTarget.amount)})? Existing transaction history is preserved.`
              : ""
          }
          confirmLabel="Cancel link"
          isPending={cancelSimLinkMutation.isPending}
        />
      </WorkspaceLayout>
    );
  }

  // ==================== RAZORPAY / LEGACY MODE (Preserves existing tests) ====================
  const cfg = cfgQuery.data;
  const links = linksQuery.data ?? [];
  const reconEvents = reconQuery.data ?? [];
  const tasks = tasksQuery.data ?? [];

  return (
    <WorkspaceLayout
      title="Payment links"
      subtitle="Share online payment links for open invoices and track verified Razorpay payment updates"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Payments", to: "/payments" },
        { label: "Payment links" },
      ]}
      actions={
        canWrite && (
          <Button
            variant="primary"
            size="md"
            disabled={!cfg?.configured}
            onClick={() => {
              setShowCreate(true);
              setActionErr(null);
            }}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Create Payment Link
          </Button>
        )
      }
    >
      <SectionSubNav ariaLabel="Payments sections" items={PAYMENTS_SUBNAV} />
      <div className="space-y-5">
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {actionErr && !showCreate && <ErrorBanner message={actionErr} />}

        {cfgQuery.isLoading && (
          <div className="rounded-lg border border-[#E2E8F0] bg-white p-5">
            <div className="h-4 w-48 animate-pulse rounded bg-[#E2E8F0]" />
            <div className="mt-4 grid gap-3 sm:grid-cols-3">
              {Array.from({ length: 6 }).map((_, idx) => (
                <div key={idx} className="h-12 animate-pulse rounded bg-[#F1F5F9]" />
              ))}
            </div>
          </div>
        )}

        {cfgQuery.isError && (
          <ErrorBanner
            message="Failed to load Razorpay connection status."
            onRetry={() => cfgQuery.refetch()}
          />
        )}

        {cfg && (
          <section
            aria-labelledby="razorpay-status-heading"
            className="rounded-lg border border-[#E2E8F0] bg-white p-5 shadow-subtle"
          >
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#E2E8F0] pb-4">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-5 w-5 shrink-0 text-[#2563EB]" aria-hidden="true" />
                <div>
                  <h2
                    id="razorpay-status-heading"
                    className="font-heading text-sm font-bold text-[#0F172A]"
                  >
                    Razorpay Connection Status
                  </h2>
                  <p className="text-xs text-[#64748B]">
                    Read-only server status. Credentials are managed exclusively on the backend and
                    never sent to the browser.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-xs font-semibold ${statusPillClasses(
                    cfg.status,
                  )}`}
                >
                  {cfg.status === "connected" ? (
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : cfg.status === "configured" ? (
                    <Info className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {cfg.status_label}
                </span>
                <button
                  type="button"
                  onClick={() => verifyMutation.mutate()}
                  disabled={verifyMutation.isPending || !cfg.configured}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-medium text-[#111827] transition-colors hover:bg-[#F8FAFC] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${verifyMutation.isPending ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  {verifyMutation.isPending ? "Verifying…" : "Verify Connection"}
                </button>
              </div>
            </div>

            <details className="mt-3 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2">
              <summary className="cursor-pointer text-xs font-medium text-[#475569] hover:text-[#0F172A]">
                Connection &amp; security details (admin)
              </summary>
              <dl className="mt-3 grid gap-3 pb-1 text-xs sm:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Provider</dt>
                  <dd className="mt-1 font-semibold text-[#0F172A] capitalize">{cfg.provider}</dd>
                </div>
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Mode</dt>
                  <dd className="mt-1 font-semibold text-[#0F172A] capitalize">{cfg.mode}</dd>
                </div>
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Credential Source</dt>
                  <dd className="mt-1 font-semibold text-[#0F172A]">
                    {formatCredentialSource(cfg.credential_source)}
                  </dd>
                </div>
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Key ID</dt>
                  <dd className="mt-1 font-mono font-semibold text-[#0F172A]">
                    {cfg.key_id_masked || "—"}
                  </dd>
                </div>
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Webhook Secret</dt>
                  <dd className="mt-1 font-semibold text-[#0F172A]">
                    {cfg.webhook_secret_configured ? "Configured" : "Not set"}
                  </dd>
                </div>
                <div className="rounded-md border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                  <dt className="font-medium text-[#64748B]">Live Mode</dt>
                  <dd className="mt-1 inline-flex items-center gap-1 font-semibold text-[#0F172A]">
                    <Lock className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
                    {cfg.live_mode_disabled ? "Disabled" : "Enabled"}
                  </dd>
                </div>
              </dl>
            </details>

            <div
              role="status"
              className={`mt-4 flex items-start gap-2 rounded-md border px-3.5 py-2.5 text-xs ${
                cfg.status === "connected"
                  ? "border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]"
                  : cfg.status === "configured"
                    ? "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E40AF]"
                    : "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]"
              }`}
            >
              {cfg.status === "connected" ? (
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-[#16A34A]"
                  aria-hidden="true"
                />
              ) : cfg.status === "configured" ? (
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#2563EB]" aria-hidden="true" />
              ) : (
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-[#D97706]"
                  aria-hidden="true"
                />
              )}
              <div>
                <p>{cfg.message}</p>
                {cfg.verified_at && (
                  <p className="mt-1 text-[11px] opacity-80">
                    Last verified: {new Date(cfg.verified_at).toLocaleString("en-IN")}
                  </p>
                )}
              </div>
            </div>

            {verifyMutation.isError && (
              <div className="mt-3">
                <ErrorBanner
                  message={
                    verifyMutation.error instanceof Error
                      ? verifyMutation.error.message
                      : "Failed to verify Razorpay connection."
                  }
                  onRetry={() => verifyMutation.mutate()}
                />
              </div>
            )}
          </section>
        )}

        <Tabs
          ariaLabel="Payment links sections"
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "links", label: "Payment Links", count: links.length },
            { id: "recon", label: "Reconciliation Queue" },
            { id: "tasks", label: "Task Pipeline" },
          ]}
        />

        {tab === "links" && (
          <>
            {linksQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
            {linksQuery.isError && (
              <ErrorBanner
                message="Failed to load payment links."
                onRetry={() => linksQuery.refetch()}
              />
            )}
            {!linksQuery.isLoading && !linksQuery.isError && links.length === 0 && (
              <EmptyState
                icon={<Link2 className="h-5 w-5" aria-hidden="true" />}
                title="No payment links issued yet"
                description="When Razorpay Test credentials are configured for this organization, payment links created for open invoices appear here alongside verified webhook status."
              />
            )}
            {links.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[760px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Customer / Invoice</th>
                      <th className="px-4 py-3">Provider / Mode</th>
                      <th className="px-4 py-3 text-right">Amount</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">URL</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {links.map((l) => (
                      <tr key={l.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3">
                          <p className="font-semibold text-[#0F172A]">{l.customer_name}</p>
                          <p className="text-[#64748B]">{l.invoice_number}</p>
                        </td>
                        <td className="px-4 py-3 text-[#64748B] uppercase">
                          {l.provider} · {l.mode}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                          {formatINR(l.amount)}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={l.status} />
                        </td>
                        <td className="px-4 py-3 text-[#2563EB]">
                          {l.short_url ? (
                            <a
                              href={l.short_url}
                              target="_blank"
                              rel="noreferrer"
                              className="hover:underline"
                            >
                              Open link
                            </a>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          {canWrite && l.status !== "paid" && l.status !== "cancelled" && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setCancelTarget(l)}
                              className="text-[#DC2626] hover:bg-[#FEF2F2]"
                            >
                              Cancel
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

        {tab === "recon" && (
          <>
            {reconQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
            {reconQuery.isError && (
              <ErrorBanner
                message="Failed to load webhook reconciliation queue."
                onRetry={() => reconQuery.refetch()}
              />
            )}
            {!reconQuery.isLoading && !reconQuery.isError && reconEvents.length === 0 && (
              <EmptyState
                title="No webhook events received yet"
                description="Signed Razorpay callbacks received at POST /api/v1/webhooks/razorpay appear here with signature validation and reconciliation status."
              />
            )}
            {reconEvents.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[760px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Received</th>
                      <th className="px-4 py-3">Event Type</th>
                      <th className="px-4 py-3">Event ID</th>
                      <th className="px-4 py-3">Signature</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {reconEvents.map((e) => (
                      <tr key={e.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(e.received_at)}
                        </td>
                        <td className="px-4 py-3 font-medium text-[#0F172A]">{e.event_type}</td>
                        <td className="px-4 py-3 font-mono text-[11px] text-[#64748B]">
                          {e.event_id}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge
                            status={e.signature_valid ? "recorded" : "failed"}
                            label={e.signature_valid ? "Valid HMAC" : "Invalid"}
                          />
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={e.processing_status} />
                        </td>
                        <td className="max-w-xs truncate px-4 py-3 text-[#64748B]">
                          {e.error_message ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}

        {tab === "tasks" && (
          <>
            {tasksQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
            {tasksQuery.isError && (
              <ErrorBanner
                message="Failed to load collection tasks."
                onRetry={() => tasksQuery.refetch()}
              />
            )}
            {!tasksQuery.isLoading && !tasksQuery.isError && tasks.length === 0 && (
              <EmptyState
                title="No collection tasks queued"
                description="Follow-up tasks created from Today's tasks or approved from Customer messages appear here."
              />
            )}
            {tasks.length > 0 && (
              <TableShell>
                <table className="w-full min-w-[700px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Task</th>
                      <th className="px-4 py-3">Customer / Invoice</th>
                      <th className="px-4 py-3">Scheduled</th>
                      <th className="px-4 py-3">Priority</th>
                      <th className="px-4 py-3">Status</th>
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
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </>
        )}
      </div>

      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Create Test Payment Link"
        subtitle="Uses backend environment Razorpay test credentials (no live charge)."
        maxWidth="max-w-md"
      >
        {actionErr && (
          <div className="mb-3">
            <ErrorBanner message={actionErr} />
          </div>
        )}
        <div className="space-y-3">
          <Field label="Open Invoice" htmlFor="rzp-inv" required>
            <Select
              id="rzp-inv"
              value={invoiceId}
              onChange={(e) => {
                const id = e.target.value;
                setInvoiceId(id);
                const match = openInvoices.find((i) => i.id === id);
                if (match) setAmount(match.outstanding_amount);
              }}
            >
              <option value="">Select open invoice…</option>
              {openInvoices.map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.invoice_number} — {inv.customer_name} ({formatINR(inv.outstanding_amount)})
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Amount (INR)" htmlFor="rzp-amt" required>
            <Input
              id="rzp-amt"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="1000.00"
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="md"
              disabled={!invoiceId || !amount.trim() || createLinkMutation.isPending}
              onClick={() => createLinkMutation.mutate()}
            >
              {createLinkMutation.isPending ? "Creating…" : "Create Link"}
            </Button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={Boolean(cancelTarget)}
        onClose={() => setCancelTarget(null)}
        onConfirm={() => cancelTarget && cancelLinkMutation.mutate(cancelTarget.id)}
        title="Cancel Payment Link"
        description={
          cancelTarget
            ? `Cancel payment link for ${cancelTarget.invoice_number} (${formatINR(cancelTarget.amount)}) using configured Razorpay credentials?`
            : ""
        }
        confirmLabel="Cancel Link"
        isPending={cancelLinkMutation.isPending}
      />
    </WorkspaceLayout>
  );
}
