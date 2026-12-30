import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Link2,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { ConfirmDialog, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  Select,
  TableShell,
  Tabs,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { PAYMENTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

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

export function RecoverIQPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<"links" | "recon" | "tasks">("links");
  const [showCreate, setShowCreate] = useState(false);
  const [invoiceId, setInvoiceId] = useState("");
  const [amount, setAmount] = useState("");
  const [cancelTarget, setCancelTarget] = useState<LinkItem | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const cfgQuery = useQuery({
    queryKey: ["recoveriq-config"],
    queryFn: () => apiRequest<MerchantConfig>("/api/v1/recoveriq/config"),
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
  });

  const reconQuery = useQuery({
    queryKey: ["recoveriq-recon"],
    queryFn: () => apiRequest<ReconEvent[]>("/api/v1/recoveriq/reconciliation-queue"),
    enabled: tab === "recon",
  });

  const tasksQuery = useQuery({
    queryKey: ["collections-tasks"],
    queryFn: () => apiRequest<TaskItem[]>("/api/v1/collections/tasks"),
    enabled: tab === "tasks",
  });

  const invoicesQuery = useQuery({
    queryKey: ["invoices-for-link"],
    queryFn: () => apiRequest<PaginatedResponse<InvoiceItem>>("/api/v1/invoices?limit=100"),
    enabled: showCreate,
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

  const cfg = cfgQuery.data;
  const links = linksQuery.data ?? [];
  const reconEvents = reconQuery.data ?? [];
  const tasks = tasksQuery.data ?? [];
  const eligibleInvoices = (invoicesQuery.data?.items ?? []).filter(
    (inv) => Number(inv.outstanding_amount) > 0 && inv.status !== "cancelled",
  );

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

        {/* Preserved Read-Only Env Connection Status Panel (NO secret inputs) */}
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

            <dl className="mt-4 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Provider</dt>
                <dd className="mt-1 font-semibold text-[#0F172A] capitalize">{cfg.provider}</dd>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Mode</dt>
                <dd className="mt-1 font-semibold text-[#0F172A] capitalize">{cfg.mode}</dd>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Credential Source</dt>
                <dd className="mt-1 font-semibold text-[#0F172A]">
                  {formatCredentialSource(cfg.credential_source)}
                </dd>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Key ID</dt>
                <dd className="mt-1 font-mono font-semibold text-[#0F172A]">
                  {cfg.key_id_masked || "—"}
                </dd>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Webhook Secret</dt>
                <dd className="mt-1 font-semibold text-[#0F172A]">
                  {cfg.webhook_secret_configured ? "Configured" : "Not set"}
                </dd>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5">
                <dt className="font-medium text-[#64748B]">Live Mode</dt>
                <dd className="mt-1 inline-flex items-center gap-1 font-semibold text-[#0F172A]">
                  <Lock className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
                  {cfg.live_mode_disabled ? "Disabled" : "Enabled"}
                </dd>
              </div>
            </dl>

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
                const match = eligibleInvoices.find((i) => i.id === id);
                if (match) setAmount(match.outstanding_amount);
              }}
            >
              <option value="">Select open invoice…</option>
              {eligibleInvoices.map((inv) => (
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
