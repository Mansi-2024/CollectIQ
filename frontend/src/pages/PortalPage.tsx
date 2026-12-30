import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Download,
  ExternalLink,
  Handshake,
  MessageSquare,
  ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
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
import { appEnv } from "@/utils/env";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

interface PortalDispute {
  id: string;
  invoice_number: string | null;
  category: string;
  status: string;
  status_label: string;
  description: string;
  disputed_amount: string | null;
  created_at: string;
  shared_proposals: Array<{
    id: string;
    title: string;
    proposed_immediate_payment: string | null;
    expected_resolution_date: string | null;
    status: string;
  }>;
  updates: Array<{ summary: string; created_at: string }>;
}

interface PortalInvoice {
  id: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  total_amount: string;
  outstanding_amount: string;
  currency: string;
  status: string;
  line_items?: Array<{
    id: string;
    description: string;
    quantity: string;
    unit: string;
    unit_price: string;
    final_line_amount: string;
  }>;
  payment_link: {
    url: string;
    amount: string;
    mode: string;
    provider?: string;
    is_simulated?: boolean;
    expires_at: string | null;
  } | null;
}

interface PortalView {
  organization_name: string;
  customer_name: string;
  currency: string;
  as_of_date: string;
  total_outstanding: string;
  payment_mode: string;
  invoices: PortalInvoice[];
  my_disputes?: PortalDispute[];
  confirmed_payments: Array<{
    payment_date: string;
    amount: string;
    payment_mode: string;
    reference_number: string | null;
    is_simulated?: boolean;
  }>;
}

async function portalFetch<T>(path: string, token: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${appEnv.VITE_API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Portal-Token": token,
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.error?.message ?? `Request failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

export function PortalPage() {
  const { token = "" } = useParams<{ token: string }>();
  const [tab, setTab] = useState<"invoices" | "payments" | "actions">("invoices");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);

  const [promiseInvId, setPromiseInvId] = useState("");
  const [promiseAmt, setPromiseAmt] = useState("");
  const [promiseDate, setPromiseDate] = useState(todayIsoDate());
  const [promiseNote, setPromiseNote] = useState("");

  const [disputeInvId, setDisputeInvId] = useState("");
  const [disputeCat, setDisputeCat] = useState("quantity_mismatch");
  const [disputeDesc, setDisputeDesc] = useState("");
  const [disputeQty, setDisputeQty] = useState("");
  const [disputeClaimedAmt, setDisputeClaimedAmt] = useState("");
  const [disputeLineId, setDisputeLineId] = useState("");
  const [portalEvFile, setPortalEvFile] = useState<File | null>(null);

  const [clarifyMsg, setClarifyMsg] = useState("");

  const viewQuery = useQuery({
    queryKey: ["buyer-portal", token],
    queryFn: () => portalFetch<PortalView>("/api/v1/portal/view", token),
    enabled: Boolean(token),
    retry: false,
  });

  const promiseMutation = useMutation({
    mutationFn: () =>
      portalFetch<{ message: string }>("/api/v1/portal/commitments", token, {
        method: "POST",
        body: JSON.stringify({
          invoice_id: promiseInvId,
          promised_amount: promiseAmt,
          expected_payment_date: promiseDate,
          notes: promiseNote,
        }),
      }),
    onSuccess: (res) => {
      setActionErr(null);
      setFeedback(res.message);
      setPromiseAmt("");
      setPromiseNote("");
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Submission failed."),
  });

  const disputeMutation = useMutation({
    mutationFn: () =>
      portalFetch<{ id: string; message: string }>("/api/v1/portal/disputes", token, {
        method: "POST",
        body: JSON.stringify({
          invoice_id: disputeInvId,
          category: disputeCat,
          description: disputeDesc,
          disputed_quantity: disputeQty.trim() || undefined,
          claimed_amount: disputeClaimedAmt.trim() || undefined,
          invoice_line_item_id: disputeLineId || undefined,
        }),
      }),
    onSuccess: (res) => {
      setActionErr(null);
      setFeedback(res.message);
      setDisputeDesc("");
      setDisputeQty("");
      setDisputeClaimedAmt("");
      setDisputeLineId("");
      viewQuery.refetch();
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Dispute failed."),
  });

  const portalProposalMutation = useMutation({
    mutationFn: ({
      disputeId,
      proposalId,
      decision,
    }: {
      disputeId: string;
      proposalId: string;
      decision: "accept" | "reject";
    }) =>
      portalFetch(`/api/v1/portal/disputes/${disputeId}/proposals/${proposalId}/respond`, token, {
        method: "POST",
        body: JSON.stringify({ decision }),
      }),
    onSuccess: () => {
      setActionErr(null);
      setFeedback("Your response has been shared with the supplier.");
      viewQuery.refetch();
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Could not send response."),
  });

  const portalEvidenceMutation = useMutation({
    mutationFn: async (disputeId: string) => {
      if (!portalEvFile) throw new Error("Choose a file first.");
      const form = new FormData();
      form.append("file", portalEvFile);
      form.append("checklist_key", "supporting_doc");
      const res = await fetch(
        `${appEnv.VITE_API_BASE_URL}/api/v1/portal/disputes/${disputeId}/evidence`,
        { method: "POST", headers: { "X-Portal-Token": token }, body: form },
      );
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error?.message ?? "Upload failed.");
      }
      return res.json();
    },
    onSuccess: () => {
      setPortalEvFile(null);
      setActionErr(null);
      setFeedback("Document uploaded for review.");
      viewQuery.refetch();
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Upload failed."),
  });

  const clarifyMutation = useMutation({
    mutationFn: () =>
      portalFetch<{ status: string }>("/api/v1/portal/clarifications", token, {
        method: "POST",
        body: JSON.stringify({ message: clarifyMsg }),
      }),
    onSuccess: () => {
      setActionErr(null);
      setFeedback("Clarification message sent to the supplier accounts team.");
      setClarifyMsg("");
    },
    onError: (err) => setActionErr(err instanceof Error ? err.message : "Message failed."),
  });

  async function downloadStatement() {
    try {
      const res = await fetch(`${appEnv.VITE_API_BASE_URL}/api/v1/portal/statement.csv`, {
        headers: { "X-Portal-Token": token },
      });
      if (!res.ok) throw new Error("Unable to download statement.");
      const csvText = await res.text();
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "collectiq-statement.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : "Statement download failed.");
    }
  }

  const data = viewQuery.data;
  const openInvoices = (data?.invoices ?? []).filter((inv) => Number(inv.outstanding_amount) > 0);

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#111827]">
      <header className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[#2563EB] text-white">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <p className="font-heading text-sm font-extrabold text-[#0F172A]">
                {data?.organization_name ?? "CollectIQ"} — Customer Portal
              </p>
              <p className="text-[11px] text-[#64748B]">
                View your invoices, make a payment, or share an update
              </p>
            </div>
          </div>
          {data && (
            <Button variant="secondary" onClick={downloadStatement}>
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              Download Statement CSV
            </Button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
        {viewQuery.isLoading && <SkeletonTable rows={4} cols={5} />}
        {viewQuery.isError && (
          <Card className="p-6">
            <ErrorBanner
              message={
                viewQuery.error instanceof Error
                  ? viewQuery.error.message
                  : "Unable to verify portal access link."
              }
            />
            <p className="mt-2 text-xs text-[#64748B]">
              Portal links expire automatically and can be revoked by the supplier at any time.
            </p>
          </Card>
        )}

        {data && (
          <>
            {data.payment_mode === "test" && (
              <InsightPanel tone="warning" title="Sandbox / Test Payment Mode">
                Online payment links shown here operate in test mode only. Never enter real bank or
                card credentials on sandbox screens.
              </InsightPanel>
            )}
            {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
            {actionErr && <ErrorBanner message={actionErr} />}

            <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <KpiCard label="Buyer Account" value={data.customer_name} />
              <KpiCard
                label="Total Outstanding"
                value={formatINR(data.total_outstanding)}
                tone={Number(data.total_outstanding) > 0 ? "primary" : "success"}
                meta={`${openInvoices.length} open invoice(s)`}
              />
              <KpiCard
                label="Confirmed Payments"
                value={data.confirmed_payments.length}
                meta={`Statement as of ${formatShortDate(data.as_of_date)}`}
              />
            </section>

            <Tabs
              ariaLabel="Buyer portal sections"
              value={tab}
              onChange={setTab}
              tabs={[
                { id: "invoices", label: "My invoices", count: data.invoices.length },
                {
                  id: "payments",
                  label: "Payment history",
                  count: data.confirmed_payments.length,
                },
                { id: "actions", label: "Promise a payment / Report an issue" },
              ]}
            />

            {tab === "invoices" && (
              <TableShell>
                <table className="w-full min-w-[680px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Invoice</th>
                      <th className="px-4 py-3">Invoice Date</th>
                      <th className="px-4 py-3">Due Date</th>
                      <th className="px-4 py-3 text-right">Total</th>
                      <th className="px-4 py-3 text-right">Outstanding</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3 text-right">Payment</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {data.invoices.map((inv) => (
                      <tr key={inv.id} className="hover:bg-[#F8FAFC]">
                        <td className="px-4 py-3 font-semibold text-[#0F172A]">
                          {inv.invoice_number}
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(inv.invoice_date)}
                        </td>
                        <td className="px-4 py-3 text-[#64748B]">
                          {formatShortDate(inv.due_date)}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                          {formatINR(inv.total_amount)}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                          {formatINR(inv.outstanding_amount)}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={inv.status} />
                        </td>
                        <td className="px-4 py-3 text-right">
                          {inv.payment_link ? (
                            <a
                              href={inv.payment_link.url}
                              target="_blank"
                              rel="noreferrer noopener"
                              className="inline-flex items-center gap-1 rounded-md bg-[#2563EB] px-2.5 py-1 text-[11px] font-medium text-white hover:bg-[#1D4ED8]"
                            >
                              {inv.payment_link.is_simulated
                                ? "Pay now — Demo"
                                : `Pay ${formatINR(inv.payment_link.amount)}`}
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          ) : (
                            <span className="text-[11px] text-[#94A3B8]">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableShell>
            )}

            {tab === "payments" && (
              <TableShell>
                <table className="w-full min-w-[540px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Payment Date</th>
                      <th className="px-4 py-3">Mode</th>
                      <th className="px-4 py-3">Reference / UTR</th>
                      <th className="px-4 py-3 text-right">Verified Amount</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {data.confirmed_payments.map((p, idx) => (
                      <tr key={`${p.payment_date}-${idx}`}>
                        <td className="px-4 py-3 text-[#0F172A]">
                          {formatShortDate(p.payment_date)}
                        </td>
                        <td className="px-4 py-3 text-[#64748B] uppercase">{p.payment_mode}</td>
                        <td className="px-4 py-3 font-mono text-[11px] text-[#475569]">
                          <span>{p.reference_number ?? "—"}</span>
                          {p.is_simulated && (
                            <span className="ml-2 inline-flex rounded border border-[#FCD34D] bg-[#FFFBEB] px-1.5 py-0.5 font-sans text-[10px] font-semibold text-[#B45309]">
                              Demo
                            </span>
                          )}
                        </td>
                        <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#16A34A]">
                          {formatINR(p.amount)}
                        </td>
                      </tr>
                    ))}
                    {data.confirmed_payments.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-4 py-6 text-center text-[#64748B]">
                          No verified payments recorded yet.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </TableShell>
            )}

            {tab === "actions" && (
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <Card>
                  <SectionHeader
                    title="Submit Payment Commitment"
                    description="Propose a full or partial payment date. Balance updates only after verified receipt."
                  />
                  <div className="space-y-3 p-5 text-xs">
                    <Field label="Invoice" htmlFor="p-inv">
                      <Select
                        id="p-inv"
                        value={promiseInvId}
                        onChange={(e) => setPromiseInvId(e.target.value)}
                      >
                        <option value="">Select open invoice…</option>
                        {openInvoices.map((inv) => (
                          <option key={inv.id} value={inv.id}>
                            {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <div className="grid grid-cols-2 gap-3">
                      <Field label="Amount (INR)" htmlFor="p-amt">
                        <Input
                          id="p-amt"
                          type="number"
                          value={promiseAmt}
                          onChange={(e) => setPromiseAmt(e.target.value)}
                        />
                      </Field>
                      <Field label="Expected Date" htmlFor="p-date">
                        <Input
                          id="p-date"
                          type="date"
                          value={promiseDate}
                          onChange={(e) => setPromiseDate(e.target.value)}
                        />
                      </Field>
                    </div>
                    <Field label="Note (Optional)" htmlFor="p-note">
                      <Input
                        id="p-note"
                        value={promiseNote}
                        onChange={(e) => setPromiseNote(e.target.value)}
                        placeholder="NEFT scheduled after approval"
                      />
                    </Field>
                    <Button
                      variant="primary"
                      size="md"
                      disabled={!promiseInvId || !promiseAmt || promiseMutation.isPending}
                      onClick={() => promiseMutation.mutate()}
                    >
                      <Handshake className="h-3.5 w-3.5" aria-hidden="true" />
                      Submit Promise
                    </Button>
                  </div>
                </Card>

                <Card>
                  <SectionHeader
                    title="Report an issue"
                    description="Let us know about a quantity, quality, or billing issue. Reminders pause while it is checked."
                  />
                  <div className="space-y-3 p-5 text-xs">
                    <Field label="Invoice" htmlFor="d-inv">
                      <Select
                        id="d-inv"
                        value={disputeInvId}
                        onChange={(e) => {
                          setDisputeInvId(e.target.value);
                          setDisputeLineId("");
                        }}
                      >
                        <option value="">Select open invoice…</option>
                        {openInvoices.map((inv) => (
                          <option key={inv.id} value={inv.id}>
                            {inv.invoice_number} — {formatINR(inv.outstanding_amount)}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    {(() => {
                      const selInv = openInvoices.find((i) => i.id === disputeInvId);
                      const lines = selInv?.line_items ?? [];
                      if (lines.length === 0) return null;
                      return (
                        <Field label="Affected item (optional)" htmlFor="d-line">
                          <Select
                            id="d-line"
                            value={disputeLineId}
                            onChange={(e) => setDisputeLineId(e.target.value)}
                          >
                            <option value="">Whole invoice / unspecified</option>
                            {lines.map((li) => (
                              <option key={li.id} value={li.id}>
                                {li.description} ({Number(li.quantity)} {li.unit})
                              </option>
                            ))}
                          </Select>
                        </Field>
                      );
                    })()}
                    <div className="grid grid-cols-2 gap-3">
                      <Field label="Disputed qty (optional)" htmlFor="d-qty">
                        <Input
                          id="d-qty"
                          value={disputeQty}
                          onChange={(e) => setDisputeQty(e.target.value)}
                        />
                      </Field>
                      <Field label="Claimed amount (optional)" htmlFor="d-amt">
                        <Input
                          id="d-amt"
                          value={disputeClaimedAmt}
                          onChange={(e) => setDisputeClaimedAmt(e.target.value)}
                        />
                      </Field>
                    </div>
                    <Field label="Category" htmlFor="d-cat">
                      <Select
                        id="d-cat"
                        value={disputeCat}
                        onChange={(e) => setDisputeCat(e.target.value)}
                      >
                        <option value="quantity_mismatch">Quantity Mismatch</option>
                        <option value="quality_defect">Quality Issue</option>
                        <option value="pricing_error">Pricing / GST Error</option>
                        <option value="delivery_missing">Delivery Proof Missing</option>
                      </Select>
                    </Field>
                    <Field label="Description" htmlFor="d-desc">
                      <Textarea
                        id="d-desc"
                        rows={2}
                        value={disputeDesc}
                        onChange={(e) => setDisputeDesc(e.target.value)}
                        placeholder="Describe the discrepancy clearly…"
                      />
                    </Field>
                    <Button
                      variant="secondary"
                      disabled={
                        !disputeInvId || disputeDesc.trim().length < 5 || disputeMutation.isPending
                      }
                      onClick={() => disputeMutation.mutate()}
                    >
                      <AlertTriangle className="h-3.5 w-3.5 text-[#D97706]" aria-hidden="true" />
                      Report Issue
                    </Button>
                  </div>
                </Card>

                {(data.my_disputes ?? []).length > 0 && (
                  <Card className="lg:col-span-2">
                    <SectionHeader
                      title="My reported issues"
                      description="Published status and shared proposals only."
                    />
                    <div className="divide-y divide-[#E2E8F0] px-5 py-2 text-xs">
                      {(data.my_disputes ?? []).map((md) => (
                        <div key={md.id} className="space-y-2 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-[#0F172A]">
                              {md.invoice_number ?? "Invoice"} — {md.category.replace(/_/g, " ")}
                            </span>
                            <StatusBadge status={md.status} label={md.status_label} />
                          </div>
                          <p className="text-[#475569]">{md.description}</p>
                          <div className="flex flex-wrap items-center gap-2">
                            <input
                              type="file"
                              accept=".jpg,.jpeg,.png,.webp,.pdf"
                              onChange={(e) => setPortalEvFile(e.target.files?.[0] ?? null)}
                              className="text-[11px] text-[#475569]"
                            />
                            <Button
                              variant="secondary"
                              size="sm"
                              disabled={!portalEvFile || portalEvidenceMutation.isPending}
                              onClick={() => portalEvidenceMutation.mutate(md.id)}
                            >
                              Attach document
                            </Button>
                          </div>
                          {md.shared_proposals.map((sp) => (
                            <div
                              key={sp.id}
                              className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#E2E8F0] bg-[#F8FAFC] p-2.5"
                            >
                              <div>
                                <p className="font-medium text-[#0F172A]">{sp.title}</p>
                                {sp.proposed_immediate_payment && (
                                  <p className="text-[11px] text-[#64748B]">
                                    Proposed payment: {formatINR(sp.proposed_immediate_payment)}
                                  </p>
                                )}
                              </div>
                              {sp.status === "draft" ? (
                                <div className="flex gap-2">
                                  <Button
                                    variant="primary"
                                    size="sm"
                                    onClick={() =>
                                      portalProposalMutation.mutate({
                                        disputeId: md.id,
                                        proposalId: sp.id,
                                        decision: "accept",
                                      })
                                    }
                                  >
                                    Accept
                                  </Button>
                                  <Button
                                    variant="secondary"
                                    size="sm"
                                    onClick={() =>
                                      portalProposalMutation.mutate({
                                        disputeId: md.id,
                                        proposalId: sp.id,
                                        decision: "reject",
                                      })
                                    }
                                  >
                                    Decline
                                  </Button>
                                </div>
                              ) : (
                                <StatusBadge status={sp.status} />
                              )}
                            </div>
                          ))}
                        </div>
                      ))}
                    </div>
                  </Card>
                )}

                <Card className="lg:col-span-2">
                  <SectionHeader
                    title="Request Clarification"
                    description="Ask the supplier accounts team for invoice copies, GST breakup, or ledger reconciliation."
                  />
                  <div className="flex flex-col gap-3 p-5 sm:flex-row sm:items-end">
                    <div className="flex-1">
                      <Field label="Message" htmlFor="c-msg">
                        <Input
                          id="c-msg"
                          value={clarifyMsg}
                          onChange={(e) => setClarifyMsg(e.target.value)}
                          placeholder="Please share signed delivery challan for our audit."
                        />
                      </Field>
                    </div>
                    <Button
                      variant="primary"
                      size="md"
                      disabled={clarifyMsg.trim().length < 3 || clarifyMutation.isPending}
                      onClick={() => clarifyMutation.mutate()}
                    >
                      <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
                      Send Message
                    </Button>
                  </div>
                </Card>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
