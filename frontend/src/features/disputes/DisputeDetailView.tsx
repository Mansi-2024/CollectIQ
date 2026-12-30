import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CheckCircle2,
  Copy,
  Download,
  FileUp,
  History,
  PauseCircle,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Button,
  Card,
  Field,
  Input,
  InsightPanel,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  Tabs,
  Textarea,
  ToastBanner,
} from "@/components/ui/Primitives";
import { ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import {
  DISPUTE_CATEGORY_LABELS,
  type ComparisonResult,
  type DisputeDetail,
  type FinancialImpactResponse,
} from "@/features/disputes/types";
import { apiRequest, getStoredToken } from "@/services/api";
import { appEnv } from "@/utils/env";
import { formatINR, formatShortDate } from "@/utils/format";

export function DisputeDetailView({
  disputeId,
  onBack,
}: {
  disputeId: string;
  onBack: () => void;
}) {
  const { canWrite, organization, role } = useAuth();
  const isAdmin = role === "owner" || role === "admin";
  const orgId = organization?.id ?? "none";
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<
    "summary" | "items" | "evidence" | "options" | "communication" | "timeline"
  >("summary");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  // Calculation state
  const [manualAmt, setManualAmt] = useState("");
  const [lineQtyInputs, setLineQtyInputs] = useState<Record<string, string>>({});
  const [linePriceInputs, setLinePriceInputs] = useState<Record<string, string>>({});
  const [fullInvDisputed, setFullInvDisputed] = useState(false);

  // Evidence upload state
  const [evKey, setEvKey] = useState("damage_photos");
  const [evDesc, setEvDesc] = useState("");
  const [evFile, setEvFile] = useState<File | null>(null);

  // Comparison state
  const [compReplacementCost, setCompReplacementCost] = useState("");
  const [compTransportCost, setCompTransportCost] = useState("");
  const [compAdjAmt, setCompAdjAmt] = useState("");
  const [comparison, setComparison] = useState<ComparisonResult | null>(null);

  // Communication state
  const [commLang, setCommLang] = useState("english");
  const [commTone, setCommTone] = useState("professional");
  const [commManualBody, setCommManualBody] = useState("");

  // Partial recovery & resolve/reopen state
  const [partialAmt, setPartialAmt] = useState("");
  const [resolveNotes, setResolveNotes] = useState("");
  const [reopenReason, setReopenReason] = useState("");

  const detailQuery = useQuery({
    queryKey: ["dispute-detail", orgId, disputeId],
    queryFn: () => apiRequest<DisputeDetail>(`/api/v1/disputes/${disputeId}`),
  });

  const impactQuery = useQuery({
    queryKey: ["dispute-impact", orgId, disputeId],
    queryFn: () =>
      apiRequest<FinancialImpactResponse>(`/api/v1/disputes/${disputeId}/financial-impact`),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["dispute-detail", orgId, disputeId] });
    queryClient.invalidateQueries({ queryKey: ["dispute-impact", orgId, disputeId] });
    queryClient.invalidateQueries({ queryKey: ["disputes"] });
    queryClient.invalidateQueries({ queryKey: ["collections-summary"] });
    queryClient.invalidateQueries({ queryKey: ["cashiq-forecast"] });
  };

  const calcMutation = useMutation({
    mutationFn: (confirm: boolean) => {
      const allocs = Object.entries(lineQtyInputs)
        .filter(([, q]) => q.trim() !== "")
        .map(([lid, q]) => ({
          invoice_line_item_id: lid,
          disputed_quantity: q.trim(),
        }));
      const priceAllocs = Object.entries(linePriceInputs)
        .filter(([, p]) => p.trim() !== "")
        .map(([lid, p]) => ({
          invoice_line_item_id: lid,
          claimed_unit_price: p.trim(),
        }));
      const merged = [...allocs, ...priceAllocs];
      return apiRequest(`/api/v1/disputes/${disputeId}/calculate`, {
        method: "POST",
        body: JSON.stringify({
          line_allocations: merged.length > 0 ? merged : undefined,
          manual_disputed_amount:
            merged.length === 0 && manualAmt.trim() ? manualAmt.trim() : undefined,
          full_invoice_disputed: fullInvDisputed,
          confirm_amounts: confirm,
        }),
      });
    },
    onSuccess: (_, confirm) => {
      setErrMsg(null);
      setFeedback(confirm ? "Amounts confirmed and saved." : "Calculation updated.");
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Calculation failed."),
  });

  const evidenceMutation = useMutation({
    mutationFn: async () => {
      if (!evFile) throw new Error("Choose a file first.");
      const form = new FormData();
      form.append("file", evFile);
      form.append("checklist_key", evKey);
      form.append("description", evDesc);
      const token = getStoredToken();
      const res = await fetch(`${appEnv.VITE_API_BASE_URL}/api/v1/disputes/${disputeId}/evidence`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: form,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error?.message ?? "Upload failed.");
      }
      return res.json();
    },
    onSuccess: (res: { duplicate?: boolean }) => {
      setErrMsg(null);
      setEvFile(null);
      setEvDesc("");
      setFeedback(
        res.duplicate ? "This exact document is already attached." : "Document uploaded privately.",
      );
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Upload failed."),
  });

  const compareMutation = useMutation({
    mutationFn: () =>
      apiRequest<ComparisonResult>(`/api/v1/disputes/${disputeId}/compare-options`, {
        method: "POST",
        body: JSON.stringify({
          options: [
            { option_type: "request_evidence" },
            {
              option_type: "replace_goods",
              estimated_replacement_cost: compReplacementCost.trim() || undefined,
              estimated_transport_cost: compTransportCost.trim() || undefined,
            },
            {
              option_type: "review_credit_note",
              proposed_adjustment_amount: compAdjAmt.trim() || undefined,
            },
            { option_type: "wait_for_full_resolution" },
          ],
        }),
      }),
    onSuccess: (res) => {
      setComparison(res);
      setErrMsg(null);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Comparison failed."),
  });

  const saveProposalMutation = useMutation({
    mutationFn: (optType: string) =>
      apiRequest(`/api/v1/disputes/${disputeId}/proposals`, {
        method: "POST",
        body: JSON.stringify({
          option_type: optType,
          title:
            optType === "replace_goods"
              ? "Replace damaged items & request undisputed balance"
              : "Review proposed credit note",
          proposed_immediate_payment:
            detailQuery.data?.financial_summary.potentially_undisputed_amount ?? undefined,
          estimated_replacement_cost:
            optType === "replace_goods" && compReplacementCost.trim()
              ? compReplacementCost.trim()
              : undefined,
          estimated_transport_cost:
            optType === "replace_goods" && compTransportCost.trim()
              ? compTransportCost.trim()
              : undefined,
          proposed_adjustment_amount:
            optType === "review_credit_note" && compAdjAmt.trim() ? compAdjAmt.trim() : undefined,
          is_customer_visible: true,
        }),
      }),
    onSuccess: () => {
      setErrMsg(null);
      setFeedback("Resolution proposal saved and shared on customer timeline.");
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not save proposal."),
  });

  const draftMutation = useMutation({
    mutationFn: (manual: boolean) =>
      apiRequest<{ ai_status: string; message?: string }>(
        `/api/v1/disputes/${disputeId}/draft-message`,
        {
          method: "POST",
          body: JSON.stringify({
            language: commLang,
            tone: commTone,
            manual_body: manual ? commManualBody.trim() : undefined,
          }),
        },
      ),
    onSuccess: (res) => {
      if (res.ai_status === "unavailable") {
        setErrMsg(res.message ?? "AI drafting is unavailable. Write a manual reply below.");
      } else {
        setErrMsg(null);
        setCommManualBody("");
        setFeedback(res.ai_status === "manual" ? "Manual draft saved." : "Draft ready for review.");
        invalidate();
      }
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not prepare draft."),
  });

  const approvePartialMutation = useMutation({
    mutationFn: () =>
      apiRequest<{ authorized_amount: string }>(
        `/api/v1/disputes/${disputeId}/authorize-partial-recovery`,
        {
          method: "POST",
          body: JSON.stringify({
            authorized_amount:
              partialAmt.trim() ||
              detailQuery.data?.financial_summary.potentially_undisputed_amount ||
              "0",
          }),
        },
      ),
    onSuccess: (res) => {
      setErrMsg(null);
      setFeedback(
        `Approved partial payment request for ${formatINR(res.authorized_amount)}. Full-invoice reminders remain paused.`,
      );
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Authorization failed."),
  });

  const resolveMutation = useMutation({
    mutationFn: () =>
      apiRequest(`/api/v1/disputes/${disputeId}/resolve`, {
        method: "POST",
        body: JSON.stringify({ resolution_notes: resolveNotes.trim() || "Resolved after review." }),
      }),
    onSuccess: () => {
      setErrMsg(null);
      setFeedback("Payment issue marked resolved. Invoice balance remains unchanged until paid.");
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not resolve issue."),
  });

  const reopenMutation = useMutation({
    mutationFn: () =>
      apiRequest(`/api/v1/disputes/${disputeId}/reopen`, {
        method: "POST",
        body: JSON.stringify({ reason: reopenReason.trim() || "Reopened for further review." }),
      }),
    onSuccess: () => {
      setErrMsg(null);
      setReopenReason("");
      setFeedback("Payment issue reopened. Reminders paused again.");
      invalidate();
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Could not reopen issue."),
  });

  async function downloadEvidence(evId: string, filename: string) {
    try {
      const token = getStoredToken();
      const res = await fetch(
        `${appEnv.VITE_API_BASE_URL}/api/v1/disputes/${disputeId}/evidence/${evId}`,
        { headers: token ? { Authorization: `Bearer ${token}` } : {} },
      );
      if (!res.ok) throw new Error("Unable to download document.");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Download failed.");
    }
  }

  if (detailQuery.isLoading) {
    return <SkeletonTable rows={6} cols={4} />;
  }
  if (detailQuery.isError || !detailQuery.data) {
    return (
      <ErrorBanner
        message="Unable to load payment issue details."
        onRetry={() => detailQuery.refetch()}
      />
    );
  }

  const d = detailQuery.data;
  const fs = d.financial_summary;
  const firstRec = d.recommendations[0];
  const isClosed = d.status === "resolved" || d.status === "closed";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#2563EB] hover:text-[#1D4ED8]"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Back to payment issues
        </button>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={d.status} label={d.status_label} />
          <StatusBadge
            status={d.priority}
            label={`${d.priority.charAt(0).toUpperCase()}${d.priority.slice(1)} priority`}
          />
          {d.pause_reminders && (
            <span className="inline-flex items-center gap-1 rounded-full bg-[#FFFBEB] px-2.5 py-0.5 text-[11px] font-medium text-[#B45309]">
              <PauseCircle className="h-3 w-3" aria-hidden="true" />
              Full reminders paused
            </span>
          )}
        </div>
      </div>

      {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
      {errMsg && <ErrorBanner message={errMsg} />}

      {/* Header + Financial Summary */}
      <Card className="p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="font-heading text-lg font-extrabold text-[#0F172A]">
              {d.customer_name}
              {d.invoice_number && (
                <span className="ml-2 font-mono text-sm font-semibold text-[#64748B]">
                  {d.invoice_number}
                </span>
              )}
            </h2>
            <p className="mt-0.5 text-xs text-[#64748B]">
              {DISPUTE_CATEGORY_LABELS[d.category] ?? d.category.replace(/_/g, " ")} · Reported{" "}
              {formatShortDate(d.created_at)} ({d.age_days}d ago)
              {d.invoice_days_overdue > 0 ? ` · ${d.invoice_days_overdue}d overdue` : ""}
            </p>
          </div>
          {d.partial_recovery_authorized && d.partial_recovery_authorized_amount && (
            <span className="inline-flex items-center gap-1.5 rounded-md border border-[#BBF7D0] bg-[#F0FDF4] px-2.5 py-1 text-xs font-medium text-[#166534]">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
              Partial request approved: {formatINR(d.partial_recovery_authorized_amount)}
            </span>
          )}
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <KpiCard
            label="Outstanding balance"
            value={fs.outstanding_balance ? formatINR(fs.outstanding_balance) : "Unlinked"}
            meta="Actual ledger balance"
          />
          <KpiCard
            label="Under dispute"
            value={fs.claimed_disputed_amount ? formatINR(fs.claimed_disputed_amount) : "Unknown"}
            tone={fs.claimed_disputed_amount ? "warning" : "default"}
            meta={
              fs.calculation_basis === "line_item_verified"
                ? "Calculated from invoice items"
                : fs.calculation_basis === "pricing_mismatch"
                  ? "Unverified pricing claim"
                  : fs.calculation_basis === "manual_amount"
                    ? "Manually entered amount"
                    : "Needs confirmation"
            }
          />
          <KpiCard
            label="Eligible for recovery"
            value={
              fs.potentially_undisputed_amount
                ? formatINR(fs.potentially_undisputed_amount)
                : "Needs review"
            }
            tone="primary"
            meta={fs.requires_review ? "Review required before follow-up" : "Undisputed portion"}
          />
        </div>
      </Card>

      {/* Recommended Next Step */}
      {!isClosed && firstRec && (
        <InsightPanel
          tone="info"
          title="Recommended next step"
          action={
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" size="sm" onClick={() => setTab("options")}>
                Compare options
              </Button>
              <Button variant="primary" size="sm" onClick={() => setTab("communication")}>
                Draft response
              </Button>
            </div>
          }
        >
          <p className="font-medium text-[#0F172A]">{firstRec.label}</p>
          <p className="mt-0.5 text-xs text-[#334155]">
            {firstRec.reason}{" "}
            {firstRec.evidence_required.length > 0
              ? `Still needed: ${firstRec.evidence_required.join(", ")}.`
              : ""}
          </p>
        </InsightPanel>
      )}

      <Tabs
        ariaLabel="Payment issue sections"
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "summary", label: "Summary" },
          { id: "items", label: "Affected items", count: d.invoice_line_items.length },
          { id: "evidence", label: "Evidence", count: d.evidence.length },
          { id: "options", label: "Resolution options" },
          { id: "communication", label: "Communication", count: d.communications.length },
          { id: "timeline", label: "Activity history", count: d.timeline.length },
        ]}
      />

      {tab === "summary" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card className="space-y-3 p-5 text-xs">
            <h3 className="font-heading text-sm font-bold text-[#0F172A]">Issue details</h3>
            <p className="leading-relaxed text-[#334155]">{d.description}</p>
            {d.source_message && (
              <div className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[10px] font-semibold text-[#64748B] uppercase">
                  Original customer message
                </p>
                <p className="mt-1 whitespace-pre-wrap text-[#0F172A]">
                  {d.source_message.raw_text}
                </p>
              </div>
            )}
            {fs.flags.length > 0 && (
              <ul className="space-y-1 rounded border border-[#FDE68A] bg-[#FFFBEB] p-3 text-[#92400E]">
                {fs.flags.map((f, i) => (
                  <li key={i}>• {f}</li>
                ))}
              </ul>
            )}
            {impactQuery.data && impactQuery.data.affected_collection_goals.length > 0 && (
              <div className="rounded border border-[#BFDBFE] bg-[#EFF6FF] p-3">
                <p className="font-semibold text-[#1E40AF]">Collection goal affected</p>
                {impactQuery.data.affected_collection_goals.map((g) => (
                  <p key={g.goal_id} className="mt-1 text-[#1E3A8A]">
                    {g.goal_name} (v{g.plan_version}): planned{" "}
                    {formatINR(g.previously_planned_amount)} → eligible{" "}
                    {formatINR(g.eligible_after_dispute)} (gap +
                    {formatINR(g.potential_additional_gap)}).{" "}
                    <Link to="/cashiq?tab=planner" className="font-semibold underline">
                      Review plan
                    </Link>
                  </p>
                ))}
              </div>
            )}
          </Card>

          <Card className="space-y-4 p-5 text-xs">
            <h3 className="font-heading text-sm font-bold text-[#0F172A]">
              Partial recovery &amp; closure
            </h3>
            {isAdmin && !isClosed && fs.potentially_undisputed_amount && (
              <div className="space-y-2 rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="font-semibold text-[#0F172A]">Approve partial payment request</p>
                <p className="text-[#64748B]">
                  Keeps full-invoice reminders paused while authorizing a single follow-up on the
                  undisputed amount only.
                </p>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Input
                    aria-label="Authorized partial amount"
                    value={partialAmt}
                    onChange={(e) => setPartialAmt(e.target.value)}
                    placeholder={fs.potentially_undisputed_amount}
                    className="w-40"
                  />
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={approvePartialMutation.isPending}
                    onClick={() => approvePartialMutation.mutate()}
                  >
                    Approve request
                  </Button>
                </div>
              </div>
            )}

            {canWrite && !isClosed && (
              <div className="space-y-2">
                <Field label="Resolution notes" htmlFor="res-notes">
                  <Textarea
                    id="res-notes"
                    rows={2}
                    value={resolveNotes}
                    onChange={(e) => setResolveNotes(e.target.value)}
                    placeholder="Record outcome. Resolving does not mark the invoice paid."
                  />
                </Field>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={resolveMutation.isPending}
                  onClick={() => resolveMutation.mutate()}
                >
                  <CheckCircle2 className="h-3.5 w-3.5 text-[#16A34A]" aria-hidden="true" />
                  Mark resolved
                </Button>
              </div>
            )}

            {canWrite && isClosed && (
              <div className="space-y-2">
                <Field label="Reason to reopen" htmlFor="reopen-reason">
                  <Input
                    id="reopen-reason"
                    value={reopenReason}
                    onChange={(e) => setReopenReason(e.target.value)}
                    placeholder="Customer reported further issue"
                  />
                </Field>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={reopenMutation.isPending}
                  onClick={() => reopenMutation.mutate()}
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  Reopen issue
                </Button>
              </div>
            )}
          </Card>
        </div>
      )}

      {tab === "items" && (
        <Card>
          <SectionHeader
            title="Affected invoice items"
            description="Calculate disputed and undisputed amounts from invoice line items or enter a verified manual amount."
          />
          <div className="space-y-4 p-5 text-xs">
            {d.invoice_line_items.length > 0 ? (
              <TableShell>
                <table className="w-full min-w-[680px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-2.5">Item</th>
                      <th className="px-3 py-2.5 text-right">Qty</th>
                      <th className="px-3 py-2.5 text-right">Unit price</th>
                      <th className="px-3 py-2.5 text-right">Line total</th>
                      <th className="px-3 py-2.5 text-right">Disputed qty</th>
                      <th className="px-4 py-2.5 text-right">Claimed rate</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {d.invoice_line_items.map((li) => (
                      <tr key={li.id}>
                        <td className="px-4 py-2.5 font-medium text-[#0F172A]">{li.description}</td>
                        <td className="tabular-nums px-3 py-2.5 text-right text-[#64748B]">
                          {Number(li.quantity)} {li.unit}
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right text-[#64748B]">
                          {formatINR(li.unit_price)}
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right font-semibold text-[#0F172A]">
                          {formatINR(li.final_line_amount)}
                        </td>
                        <td className="px-3 py-2.5 text-right">
                          <Input
                            aria-label={`Disputed quantity for ${li.description}`}
                            value={lineQtyInputs[li.id] ?? ""}
                            onChange={(e) =>
                              setLineQtyInputs((p) => ({ ...p, [li.id]: e.target.value }))
                            }
                            placeholder="e.g. 20"
                            className="ml-auto w-24 text-right"
                          />
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <Input
                            aria-label={`Claimed unit price for ${li.description}`}
                            value={linePriceInputs[li.id] ?? ""}
                            onChange={(e) =>
                              setLinePriceInputs((p) => ({ ...p, [li.id]: e.target.value }))
                            }
                            placeholder="Optional"
                            className="ml-auto w-24 text-right"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            ) : (
              <p className="text-[#64748B]">
                No line-item breakdown exists on this invoice yet. Enter a manual disputed amount
                below without inventing quantities.
              </p>
            )}

            <div className="flex flex-wrap items-end gap-3">
              <Field label="Manual disputed amount (INR)" htmlFor="man-disp">
                <Input
                  id="man-disp"
                  value={manualAmt}
                  onChange={(e) => setManualAmt(e.target.value)}
                  placeholder="Optional"
                  className="w-44"
                />
              </Field>
              <label className="inline-flex items-center gap-2 pb-2 text-xs text-[#0F172A]">
                <input
                  type="checkbox"
                  checked={fullInvDisputed}
                  onChange={(e) => setFullInvDisputed(e.target.checked)}
                />
                Entire invoice disputed
              </label>
              {canWrite && (
                <>
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={calcMutation.isPending}
                    onClick={() => calcMutation.mutate(false)}
                  >
                    Recalculate
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={calcMutation.isPending}
                    onClick={() => calcMutation.mutate(true)}
                  >
                    Confirm calculation
                  </Button>
                </>
              )}
            </div>
          </div>
        </Card>
      )}

      {tab === "evidence" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card className="p-5 text-xs">
            <h3 className="font-heading text-sm font-bold text-[#0F172A]">Document checklist</h3>
            <p className="mt-1 text-[#64748B]">{d.evidence_checklist.progress_label}</p>
            <ul className="mt-3 space-y-2">
              {d.evidence_checklist.items.map((item) => (
                <li
                  key={item.key}
                  className="flex items-center justify-between rounded border border-[#E2E8F0] px-3 py-2"
                >
                  <span className="text-[#0F172A]">
                    {item.label}{" "}
                    {item.required && (
                      <span className="text-[10px] text-[#64748B]">(required)</span>
                    )}
                  </span>
                  <StatusBadge
                    status={item.received ? "paid" : "pending"}
                    label={item.received ? "Received" : "Needed"}
                  />
                </li>
              ))}
            </ul>
            {canWrite && (
              <div className="mt-4 space-y-3 border-t border-[#E2E8F0] pt-4">
                {!d.evidence_storage_configured && (
                  <InsightPanel tone="warning" title="Private storage not configured">
                    Uploads are disabled in this environment until persistent private storage is
                    configured.
                  </InsightPanel>
                )}
                <Field label="Document type" htmlFor="ev-key">
                  <Select id="ev-key" value={evKey} onChange={(e) => setEvKey(e.target.value)}>
                    {d.evidence_checklist.items.map((it) => (
                      <option key={it.key} value={it.key}>
                        {it.label}
                      </option>
                    ))}
                    <option value="other">Other document</option>
                  </Select>
                </Field>
                <Field label="File (JPG, PNG, WebP, or PDF, max 10 MB)" htmlFor="ev-file">
                  <input
                    id="ev-file"
                    type="file"
                    accept=".jpg,.jpeg,.png,.webp,.pdf"
                    onChange={(e) => setEvFile(e.target.files?.[0] ?? null)}
                    className="block w-full text-xs text-[#334155]"
                  />
                </Field>
                <Input
                  value={evDesc}
                  onChange={(e) => setEvDesc(e.target.value)}
                  placeholder="Brief note (optional)"
                />
                <Button
                  variant="primary"
                  size="sm"
                  disabled={!evFile || evidenceMutation.isPending || !d.evidence_storage_configured}
                  onClick={() => evidenceMutation.mutate()}
                >
                  <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
                  Upload document
                </Button>
              </div>
            )}
          </Card>

          <Card className="p-5 text-xs">
            <h3 className="font-heading text-sm font-bold text-[#0F172A]">Attached documents</h3>
            {d.evidence.length === 0 ? (
              <p className="mt-3 text-[#64748B]">No documents uploaded yet.</p>
            ) : (
              <ul className="mt-3 divide-y divide-[#E2E8F0]">
                {d.evidence.map((ev) => (
                  <li key={ev.id} className="flex items-center justify-between gap-2 py-2.5">
                    <div>
                      <p className="font-medium text-[#0F172A]">
                        {ev.original_filename}
                        {ev.is_synthetic && (
                          <span className="ml-2 text-[10px] text-[#64748B]">(sample)</span>
                        )}
                      </p>
                      <p className="text-[11px] text-[#64748B]">
                        {Math.max(1, Math.round(ev.file_size_bytes / 1024))} KB ·{" "}
                        {formatShortDate(ev.created_at)}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => downloadEvidence(ev.id, ev.original_filename)}
                    >
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                      Download
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {tab === "options" && (
        <Card>
          <SectionHeader
            title="Compare resolution options"
            description="Scenario preview only — incoming cash, replacement cost, and credit adjustments are kept strictly separate."
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Field label="Est. replacement cost (INR)" htmlFor="cmp-rep">
                <Input
                  id="cmp-rep"
                  value={compReplacementCost}
                  onChange={(e) => setCompReplacementCost(e.target.value)}
                  placeholder="Optional"
                />
              </Field>
              <Field label="Est. transport cost (INR)" htmlFor="cmp-trp">
                <Input
                  id="cmp-trp"
                  value={compTransportCost}
                  onChange={(e) => setCompTransportCost(e.target.value)}
                  placeholder="Optional"
                />
              </Field>
              <Field label="Proposed adjustment (INR)" htmlFor="cmp-adj">
                <Input
                  id="cmp-adj"
                  value={compAdjAmt}
                  onChange={(e) => setCompAdjAmt(e.target.value)}
                  placeholder={fs.claimed_disputed_amount ?? "Optional"}
                />
              </Field>
            </div>
            <Button
              variant="primary"
              size="sm"
              disabled={compareMutation.isPending}
              onClick={() => compareMutation.mutate()}
            >
              Compare options
            </Button>

            {comparison && (
              <TableShell>
                <table className="w-full min-w-[700px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-2.5">Option</th>
                      <th className="px-3 py-2.5 text-right">Potential payment</th>
                      <th className="px-3 py-2.5 text-right">Cash cost</th>
                      <th className="px-3 py-2.5 text-right">Credit adj.</th>
                      <th className="px-3 py-2.5 text-right">Remaining</th>
                      <th className="px-4 py-2.5 text-right">Proposal</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {comparison.options.map((opt) => (
                      <tr key={opt.option_type}>
                        <td className="px-4 py-2.5">
                          <p className="font-semibold text-[#0F172A]">{opt.label}</p>
                          <p className="text-[11px] text-[#64748B]">{opt.assumptions_label}</p>
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right text-[#0F172A]">
                          {opt.potential_immediate_payment
                            ? formatINR(opt.potential_immediate_payment)
                            : "—"}
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right text-[#64748B]">
                          {opt.total_cash_expenditure
                            ? formatINR(opt.total_cash_expenditure)
                            : "Unknown"}
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right text-[#64748B]">
                          {opt.proposed_receivable_adjustment
                            ? formatINR(opt.proposed_receivable_adjustment)
                            : "—"}
                        </td>
                        <td className="tabular-nums px-3 py-2.5 text-right font-semibold text-[#0F172A]">
                          {opt.remaining_unresolved_amount
                            ? formatINR(opt.remaining_unresolved_amount)
                            : "—"}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          {canWrite &&
                            (opt.option_type === "replace_goods" ||
                              opt.option_type === "review_credit_note") && (
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => saveProposalMutation.mutate(opt.option_type)}
                              >
                                Share proposal
                              </Button>
                            )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}
          </div>
        </Card>
      )}

      {tab === "communication" && (
        <Card>
          <SectionHeader
            title="Customer communication"
            description="Draft a reply, copy it, or write manually if AI drafting is unavailable. Messages are never auto-sent."
          />
          <div className="space-y-4 p-5 text-xs">
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Language" htmlFor="cm-lang">
                <Select id="cm-lang" value={commLang} onChange={(e) => setCommLang(e.target.value)}>
                  <option value="english">English</option>
                  <option value="hinglish">Hinglish</option>
                  <option value="hindi">Hindi</option>
                  <option value="marathi">Marathi</option>
                </Select>
              </Field>
              <Field label="Tone" htmlFor="cm-tone">
                <Select id="cm-tone" value={commTone} onChange={(e) => setCommTone(e.target.value)}>
                  <option value="professional">Professional</option>
                  <option value="friendly">Friendly</option>
                  <option value="polite_reminder">Polite reminder</option>
                  <option value="firm_respectful">Firm but respectful</option>
                  <option value="relationship_focused">Relationship-focused</option>
                </Select>
              </Field>
              {canWrite && (
                <Button
                  variant="primary"
                  size="sm"
                  disabled={draftMutation.isPending}
                  onClick={() => draftMutation.mutate(false)}
                >
                  Generate draft
                </Button>
              )}
            </div>

            {canWrite && (
              <div className="space-y-2">
                <Field label="Or write a manual response" htmlFor="cm-manual">
                  <Textarea
                    id="cm-manual"
                    rows={3}
                    value={commManualBody}
                    onChange={(e) => setCommManualBody(e.target.value)}
                    placeholder="Write your reply directly without AI…"
                  />
                </Field>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={commManualBody.trim().length < 5 || draftMutation.isPending}
                  onClick={() => draftMutation.mutate(true)}
                >
                  Save manual draft
                </Button>
              </div>
            )}

            {d.communications.length > 0 && (
              <div className="space-y-3 border-t border-[#E2E8F0] pt-4">
                {d.communications.map((c) => (
                  <div key={c.id} className="rounded border border-[#E2E8F0] bg-[#F8FAFC] p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-[#0F172A] capitalize">
                        {c.language} · {c.tone.replace(/_/g, " ")} ({c.provider_name})
                      </span>
                      <div className="flex items-center gap-2">
                        <StatusBadge status={c.status} />
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            navigator.clipboard?.writeText(c.body_text);
                            setFeedback("Draft copied to clipboard (not sent).");
                          }}
                        >
                          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                          Copy
                        </Button>
                      </div>
                    </div>
                    <p className="mt-2 whitespace-pre-wrap leading-relaxed text-[#334155]">
                      {c.body_text}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      )}

      {tab === "timeline" && (
        <Card className="p-5 text-xs">
          <h3 className="flex items-center gap-1.5 font-heading text-sm font-bold text-[#0F172A]">
            <History className="h-4 w-4 text-[#2563EB]" aria-hidden="true" />
            Activity history
          </h3>
          {d.timeline.length === 0 ? (
            <p className="mt-3 text-[#64748B]">No events recorded yet.</p>
          ) : (
            <ol className="mt-4 space-y-3 border-l border-[#E2E8F0] pl-4">
              {d.timeline.map((ev) => (
                <li key={ev.id} className="relative">
                  <span className="absolute top-1.5 -left-[21px] h-2.5 w-2.5 rounded-full border-2 border-white bg-[#2563EB]" />
                  <p className="font-medium text-[#0F172A]">{ev.summary}</p>
                  <p className="text-[11px] text-[#64748B]">
                    {ev.actor_name} · {formatShortDate(ev.created_at)}
                    {ev.amount ? ` · ${formatINR(ev.amount)}` : ""}
                    {!ev.is_customer_visible ? " · Internal" : ""}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
    </div>
  );
}
