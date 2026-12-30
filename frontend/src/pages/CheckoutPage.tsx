import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Clock,
  CreditCard,
  Download,
  Landmark,
  Loader2,
  ShieldAlert,
  Smartphone,
  XCircle,
} from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { Button, Field, Input } from "@/components/ui/Primitives";
import { appEnv } from "@/utils/env";
import { formatINR, formatShortDate } from "@/utils/format";

type SimMethod = "upi" | "card" | "netbanking" | "bank_transfer";
type SimOutcome = "success" | "failed" | "pending" | "cancelled";

interface CheckoutMethodMeta {
  id: SimMethod;
  label: string;
  subtitle: string;
}

interface PendingAttempt {
  id: string;
  attempt_ref: string;
  method: SimMethod;
  amount: string;
  created_at: string;
}

interface ReceiptSummary {
  attempt_id: string;
  receipt_number: string;
  attempt_ref: string;
  reconciliation_ref: string | null;
  method: string;
  amount: string;
  remaining_after_payment: string;
  reconciled_at: string | null;
}

interface PublicCheckoutData {
  status: "created" | "partially_paid" | "paid" | "expired" | "cancelled" | "on_hold" | string;
  is_simulated: boolean;
  banner_text: string;
  merchant_name: string;
  invoice_number: string;
  invoice_date: string;
  due_date: string;
  description: string;
  currency: string;
  requested_amount: string;
  paid_amount: string;
  remaining_amount: string;
  eligible_balance: string;
  has_disputed_hold: boolean;
  allow_partial_payments: boolean;
  expires_at: string | null;
  methods: CheckoutMethodMeta[];
  pending_attempt: PendingAttempt | null;
  latest_receipt: ReceiptSummary | null;
  recent_attempts: Array<{
    id: string;
    attempt_ref: string;
    method: string;
    amount: string;
    status: string;
    receipt_number: string | null;
    created_at: string;
  }>;
}

interface SimulateResult {
  attempt_id: string;
  attempt_ref: string;
  event_id: string;
  method: string;
  amount: string;
  status: "succeeded" | "failed" | "pending" | "cancelled" | string;
  outcome: string;
  link_status: string;
  receipt_number: string | null;
  reconciliation_ref: string | null;
  remaining_after_payment: string | null;
  failure_reason: string | null;
  reconciled_at: string | null;
}

const METHOD_ICON: Record<SimMethod, typeof Smartphone> = {
  upi: Smartphone,
  card: CreditCard,
  netbanking: Landmark,
  bank_transfer: Building2,
};

const METHOD_ACTION_LABEL: Record<SimMethod, string> = {
  upi: "Simulate UPI Payment",
  card: "Simulate Card Payment",
  netbanking: "Simulate Net Banking Payment",
  bank_transfer: "Simulate Bank Transfer",
};

const DEMO_BANKS = ["Demo National Bank", "Sample Commerce Bank", "Sahyadri Demo Bank"];

function generateAttemptIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `sim_ui_${crypto.randomUUID()}`;
  }
  return `sim_ui_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function formatISTTimestamp(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

async function checkoutFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${appEnv.VITE_API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.error?.message ?? `Request failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

export function CheckoutPage() {
  const { token = "" } = useParams<{ token: string }>();
  const queryClient = useQueryClient();
  const amountInputId = useId();

  const [selectedMethod, setSelectedMethod] = useState<SimMethod>("upi");
  const [selectedOutcome, setSelectedOutcome] = useState<SimOutcome>("success");
  const [selectedBank, setSelectedBank] = useState(DEMO_BANKS[0]);
  const [amountDraft, setAmountDraft] = useState<string>("");
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() =>
    generateAttemptIdempotencyKey(),
  );
  const [lastResult, setLastResult] = useState<SimulateResult | null>(null);
  const [clientErr, setClientErr] = useState<string | null>(null);
  const [isPayingPartial, setIsPayingPartial] = useState(false);

  const checkoutQuery = useQuery({
    queryKey: ["public-checkout", token],
    queryFn: () => checkoutFetch<PublicCheckoutData>(`/api/v1/public/checkout/${token}`),
    enabled: Boolean(token),
    retry: false,
  });

  const data = checkoutQuery.data;

  useEffect(() => {
    if (data && !amountDraft) {
      setAmountDraft(data.remaining_amount);
    }
  }, [data, amountDraft]);

  const effectiveAmount = useMemo(() => {
    if (!data) return "0.00";
    if (!data.allow_partial_payments || !isPayingPartial) {
      return data.remaining_amount;
    }
    return amountDraft.trim() || data.remaining_amount;
  }, [data, isPayingPartial, amountDraft]);

  const simulateMutation = useMutation({
    mutationFn: async () => {
      setClientErr(null);
      const numeric = Number(effectiveAmount);
      if (!Number.isFinite(numeric) || numeric <= 0) {
        throw new Error("Enter a valid payment amount greater than zero.");
      }
      return checkoutFetch<SimulateResult>(`/api/v1/public/checkout/${token}/simulate`, {
        method: "POST",
        body: JSON.stringify({
          amount: numeric.toFixed(2),
          method: selectedMethod,
          outcome: selectedOutcome,
          idempotency_key: idempotencyKey,
        }),
      });
    },
    onSuccess: (res) => {
      setLastResult(res);
      setIdempotencyKey(generateAttemptIdempotencyKey());
      queryClient.invalidateQueries({ queryKey: ["public-checkout", token] });
      setAmountDraft("");
      setIsPayingPartial(false);
    },
    onError: (err) => {
      setClientErr(err instanceof Error ? err.message : "Could not process simulated payment.");
    },
  });

  const resolvePendingMutation = useMutation({
    mutationFn: async (args: { attemptId: string; outcome: "success" | "failed" | "cancelled" }) =>
      checkoutFetch<SimulateResult>(
        `/api/v1/public/checkout/${token}/attempts/${args.attemptId}/resolve`,
        {
          method: "POST",
          body: JSON.stringify({ outcome: args.outcome }),
        },
      ),
    onSuccess: (res) => {
      setLastResult(res);
      setClientErr(null);
      queryClient.invalidateQueries({ queryKey: ["public-checkout", token] });
      setAmountDraft("");
    },
    onError: (err) => {
      setClientErr(err instanceof Error ? err.message : "Could not update pending payment.");
    },
  });

  const receiptDownloadUrl = (attemptId: string) =>
    `${appEnv.VITE_API_BASE_URL}/api/v1/public/checkout/${token}/receipt/${attemptId}.pdf`;

  const isPayable =
    data &&
    (data.status === "created" || data.status === "partially_paid") &&
    Number(data.remaining_amount) > 0;

  return (
    <div className="min-h-screen overflow-x-hidden bg-[#F8FAFC] text-[#1E293B]">
      {/* Persistent tasteful demo warning banner */}
      <div
        role="status"
        className="border-b border-[#FCD34D] bg-[#FFFBEB] px-4 py-2 text-center text-xs font-medium text-[#B45309]"
      >
        Demo checkout · No real money will be transferred.
      </div>

      {/* Independent minimalist header */}
      <header className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-[#2563EB] font-heading text-sm font-bold text-white">
              C
            </span>
            <div className="leading-tight">
              <p className="font-heading text-sm font-bold text-[#0F172A]">CollectIQ</p>
              <p className="text-[11px] text-[#64748B]">Demo Checkout</p>
            </div>
          </div>
          {data && (
            <div className="text-right">
              <p className="text-[11px] text-[#64748B]">Paying to</p>
              <p className="max-w-[200px] truncate text-xs font-semibold text-[#0F172A] sm:max-w-xs">
                {data.merchant_name}
              </p>
            </div>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-6 pb-16 sm:px-6 sm:py-10">
        {checkoutQuery.isLoading && (
          <div className="flex flex-col items-center justify-center rounded-xl border border-[#E2E8F0] bg-white px-6 py-16 text-center">
            <Loader2 className="h-6 w-6 animate-spin text-[#2563EB]" aria-hidden="true" />
            <p className="mt-3 text-sm font-medium text-[#475569]">
              Loading demonstration checkout…
            </p>
          </div>
        )}

        {checkoutQuery.isError && (
          <div className="mx-auto max-w-lg rounded-xl border border-[#E2E8F0] bg-white p-8 text-center">
            <ShieldAlert className="mx-auto h-10 w-10 text-[#B91C1C]" aria-hidden="true" />
            <h1 className="mt-4 font-heading text-xl font-bold text-[#0F172A]">
              Payment link unavailable
            </h1>
            <p className="mt-2 text-sm text-[#475569]">
              {checkoutQuery.error instanceof Error
                ? checkoutQuery.error.message
                : "This demonstration payment link is invalid or no longer accessible."}
            </p>
          </div>
        )}

        {data && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* LEFT COLUMN: Payment Summary */}
            <section
              aria-labelledby="summary-heading"
              className="rounded-xl border border-[#E2E8F0] bg-white p-5 sm:p-6 lg:col-span-5"
            >
              <div className="flex items-start justify-between gap-3 border-b border-[#E2E8F0] pb-4">
                <div>
                  <p className="text-xs font-medium text-[#64748B]">Invoice Reference</p>
                  <h1
                    id="summary-heading"
                    className="mt-0.5 font-heading text-lg font-bold text-[#0F172A]"
                  >
                    {data.invoice_number}
                  </h1>
                </div>
                <span className="inline-flex shrink-0 items-center rounded-md border border-[#FCD34D] bg-[#FFFBEB] px-2 py-0.5 text-[11px] font-semibold text-[#B45309]">
                  Demo
                </span>
              </div>

              <div className="mt-4 rounded-lg border border-[#BFDBFE] bg-[#EFF6FF] p-4">
                <p className="text-xs font-medium text-[#1D4ED8]">
                  {data.status === "paid" ? "Amount Paid (Simulated)" : "Amount to Pay"}
                </p>
                <p className="tabular-nums mt-1 font-heading text-3xl font-bold tracking-tight text-[#0F172A]">
                  {data.status === "paid"
                    ? formatINR(data.paid_amount)
                    : formatINR(effectiveAmount)}
                </p>
                {Number(data.paid_amount) > 0 && data.status !== "paid" && (
                  <p className="tabular-nums mt-1 text-xs text-[#475569]">
                    Already paid: {formatINR(data.paid_amount)} of{" "}
                    {formatINR(data.requested_amount)}
                  </p>
                )}
              </div>

              <dl className="mt-5 space-y-2.5 text-xs">
                <div className="flex justify-between gap-4">
                  <dt className="text-[#64748B]">Merchant</dt>
                  <dd className="text-right font-medium text-[#0F172A]">{data.merchant_name}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-[#64748B]">Description</dt>
                  <dd className="text-right text-[#475569]">{data.description}</dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-[#64748B]">Invoice date</dt>
                  <dd className="text-right text-[#0F172A]">
                    {formatShortDate(data.invoice_date)}
                  </dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-[#64748B]">Due date</dt>
                  <dd className="text-right font-medium text-[#0F172A]">
                    {formatShortDate(data.due_date)}
                  </dd>
                </div>
                <div className="flex justify-between gap-4">
                  <dt className="text-[#64748B]">Eligible balance</dt>
                  <dd className="tabular-nums text-right font-semibold text-[#0F172A]">
                    {formatINR(data.eligible_balance)}
                  </dd>
                </div>
                {data.expires_at && (
                  <div className="flex justify-between gap-4">
                    <dt className="text-[#64748B]">Link expires</dt>
                    <dd className="text-right text-[#475569]">
                      {formatShortDate(data.expires_at)}
                    </dd>
                  </div>
                )}
              </dl>

              {data.has_disputed_hold && (
                <div className="mt-4 rounded-lg border border-[#FCD34D] bg-[#FFFBEB] p-3 text-xs text-[#B45309]">
                  A portion of this invoice is under review and protected. Only the eligible
                  undisputed amount is payable here.
                </div>
              )}

              {isPayable && data.allow_partial_payments && (
                <div className="mt-5 border-t border-[#E2E8F0] pt-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-[#0F172A]">Payment option</span>
                    <div className="flex rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-0.5 text-[11px] font-medium">
                      <button
                        type="button"
                        onClick={() => {
                          setIsPayingPartial(false);
                          setAmountDraft(data.remaining_amount);
                        }}
                        className={`rounded px-2.5 py-1 transition-colors ${
                          !isPayingPartial ? "bg-white text-[#2563EB] shadow-sm" : "text-[#64748B]"
                        }`}
                      >
                        Full
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsPayingPartial(true)}
                        className={`rounded px-2.5 py-1 transition-colors ${
                          isPayingPartial ? "bg-white text-[#2563EB] shadow-sm" : "text-[#64748B]"
                        }`}
                      >
                        Partial
                      </button>
                    </div>
                  </div>
                  {isPayingPartial && (
                    <div className="mt-3">
                      <Field label="Enter partial amount (INR)" htmlFor={amountInputId}>
                        <Input
                          id={amountInputId}
                          type="number"
                          min="1"
                          step="0.01"
                          max={data.remaining_amount}
                          value={amountDraft}
                          onChange={(e) => setAmountDraft(e.target.value)}
                          placeholder="e.g. 50000"
                        />
                      </Field>
                      <p className="mt-1 text-[11px] text-[#64748B]">
                        Maximum eligible: {formatINR(data.remaining_amount)}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </section>

            {/* RIGHT COLUMN: State panel OR Payment Methods */}
            <section
              aria-labelledby="payment-method-heading"
              className="rounded-xl border border-[#E2E8F0] bg-white p-5 sm:p-6 lg:col-span-7"
            >
              {/* Confirmed success banner if just paid OR already paid */}
              {lastResult?.status === "succeeded" ||
              (data.status === "paid" && data.latest_receipt) ? (
                <div className="space-y-5">
                  <div className="rounded-xl border border-[#A7F3D0] bg-[#ECFDF5] p-5 text-center">
                    <CheckCircle2 className="mx-auto h-10 w-10 text-[#047857]" aria-hidden="true" />
                    <h2 className="mt-3 font-heading text-xl font-bold text-[#0F172A]">
                      Simulated payment successful
                    </h2>
                    <p className="mt-1 text-xs font-medium text-[#047857]">
                      Demo confirmation only — no real money was transferred.
                    </p>
                  </div>

                  {(() => {
                    const rcpt =
                      lastResult?.status === "succeeded"
                        ? {
                            attemptId: lastResult.attempt_id,
                            receiptNo: lastResult.receipt_number ?? "—",
                            ref: lastResult.attempt_ref,
                            reconRef: lastResult.reconciliation_ref ?? "—",
                            amount: lastResult.amount,
                            remaining: lastResult.remaining_after_payment ?? "0.00",
                            method: lastResult.method,
                            paidAt: lastResult.reconciled_at,
                          }
                        : data.latest_receipt
                          ? {
                              attemptId: data.latest_receipt.attempt_id,
                              receiptNo: data.latest_receipt.receipt_number,
                              ref: data.latest_receipt.attempt_ref,
                              reconRef: data.latest_receipt.reconciliation_ref ?? "—",
                              amount: data.latest_receipt.amount,
                              remaining: data.latest_receipt.remaining_after_payment,
                              method: data.latest_receipt.method,
                              paidAt: data.latest_receipt.reconciled_at,
                            }
                          : null;
                    if (!rcpt) return null;
                    return (
                      <div className="space-y-4">
                        <dl className="divide-y divide-[#E2E8F0] rounded-lg border border-[#E2E8F0] text-xs">
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Receipt number</dt>
                            <dd className="font-mono font-semibold text-[#0F172A]">
                              {rcpt.receiptNo}
                            </dd>
                          </div>
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Simulated reference</dt>
                            <dd className="font-mono text-[#0F172A]">{rcpt.ref}</dd>
                          </div>
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Reconciliation reference</dt>
                            <dd className="font-mono text-[#0F172A]">{rcpt.reconRef}</dd>
                          </div>
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Amount paid (Simulated)</dt>
                            <dd className="tabular-nums font-semibold text-[#047857]">
                              {formatINR(rcpt.amount)}
                            </dd>
                          </div>
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Remaining invoice balance</dt>
                            <dd className="tabular-nums font-semibold text-[#0F172A]">
                              {formatINR(rcpt.remaining)}
                            </dd>
                          </div>
                          <div className="flex justify-between px-4 py-2.5">
                            <dt className="text-[#64748B]">Payment time (IST)</dt>
                            <dd className="text-[#475569]">{formatISTTimestamp(rcpt.paidAt)}</dd>
                          </div>
                        </dl>

                        <div className="flex flex-wrap items-center gap-3">
                          <a
                            href={receiptDownloadUrl(rcpt.attemptId)}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#2563EB] px-4 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                          >
                            <Download className="h-4 w-4" aria-hidden="true" />
                            Download demo receipt (PDF)
                          </a>
                          {isPayable && (
                            <Button
                              variant="secondary"
                              size="md"
                              onClick={() => setLastResult(null)}
                            >
                              Make another partial payment
                            </Button>
                          )}
                        </div>
                      </div>
                    );
                  })()}
                </div>
              ) : data.status === "expired" ? (
                <div className="py-12 text-center">
                  <Clock className="mx-auto h-10 w-10 text-[#B45309]" aria-hidden="true" />
                  <h2 className="mt-4 font-heading text-xl font-bold text-[#0F172A]">
                    This payment link has expired
                  </h2>
                  <p className="mt-2 text-sm text-[#475569]">
                    Please contact {data.merchant_name} for a fresh demonstration payment link.
                  </p>
                </div>
              ) : data.status === "cancelled" ? (
                <div className="py-12 text-center">
                  <XCircle className="mx-auto h-10 w-10 text-[#64748B]" aria-hidden="true" />
                  <h2 className="mt-4 font-heading text-xl font-bold text-[#0F172A]">
                    This payment link was cancelled
                  </h2>
                  <p className="mt-2 text-sm text-[#475569]">
                    No payment is due on this cancelled link. Reach out to {data.merchant_name} if
                    you need assistance.
                  </p>
                </div>
              ) : data.status === "on_hold" ? (
                <div className="py-12 text-center">
                  <AlertTriangle className="mx-auto h-10 w-10 text-[#B45309]" aria-hidden="true" />
                  <h2 className="mt-4 font-heading text-xl font-bold text-[#0F172A]">
                    Invoice currently under review
                  </h2>
                  <p className="mt-2 text-sm text-[#475569]">
                    Payment collection is paused while the open issue on this invoice is checked.
                  </p>
                </div>
              ) : (
                <div className="space-y-5">
                  <div>
                    <h2
                      id="payment-method-heading"
                      className="font-heading text-lg font-semibold text-[#0F172A]"
                    >
                      Choose a demo payment method
                    </h2>
                    <p className="mt-1 text-xs text-[#64748B]">
                      Select any method below to test the checkout journey. No real bank, UPI, or
                      card details are ever requested.
                    </p>
                  </div>

                  {/* Pending attempt resolution box */}
                  {data.pending_attempt && (
                    <div className="rounded-lg border border-[#FCD34D] bg-[#FFFBEB] p-4 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="font-semibold text-[#B45309]">
                            Pending demo payment ({data.pending_attempt.attempt_ref})
                          </p>
                          <p className="mt-0.5 text-[#92400E]">
                            {formatINR(data.pending_attempt.amount)} via{" "}
                            {data.pending_attempt.method.toUpperCase()} — invoice balance has NOT
                            changed yet.
                          </p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            variant="primary"
                            size="sm"
                            disabled={resolvePendingMutation.isPending}
                            onClick={() =>
                              resolvePendingMutation.mutate({
                                attemptId: data.pending_attempt!.id,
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
                                attemptId: data.pending_attempt!.id,
                                outcome: "failed",
                              })
                            }
                          >
                            Mark failed
                          </Button>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Failed / Cancelled attempt inline notice */}
                  {lastResult &&
                    (lastResult.status === "failed" || lastResult.status === "cancelled") && (
                      <div
                        role="alert"
                        className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3.5 text-xs text-[#B91C1C]"
                      >
                        <p className="font-semibold">
                          {lastResult.status === "failed"
                            ? "Simulated payment failed"
                            : "Simulated payment cancelled"}
                        </p>
                        <p className="mt-0.5">
                          Reference {lastResult.attempt_ref}. Invoice balance remains unchanged. You
                          can try again below.
                        </p>
                      </div>
                    )}

                  {clientErr && (
                    <div
                      role="alert"
                      className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3 text-xs text-[#B91C1C]"
                    >
                      {clientErr}
                    </div>
                  )}

                  {/* Selectable payment methods */}
                  <div className="space-y-2.5" role="radiogroup" aria-label="Payment method">
                    {data.methods.map((m) => {
                      const Icon = METHOD_ICON[m.id] ?? Smartphone;
                      const active = selectedMethod === m.id;
                      return (
                        <button
                          key={m.id}
                          type="button"
                          role="radio"
                          aria-checked={active}
                          onClick={() => setSelectedMethod(m.id)}
                          className={`flex w-full items-center gap-3 rounded-lg border px-4 py-3 text-left transition-colors focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                            active
                              ? "border-[#2563EB] bg-[#EFF6FF]"
                              : "border-[#E2E8F0] bg-white hover:bg-[#F8FAFC]"
                          }`}
                        >
                          <span
                            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${
                              active
                                ? "border-[#BFDBFE] bg-white text-[#2563EB]"
                                : "border-[#E2E8F0] bg-[#F8FAFC] text-[#475569]"
                            }`}
                          >
                            <Icon className="h-4 w-4" aria-hidden="true" />
                          </span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-sm font-semibold text-[#0F172A]">
                              {m.label}
                            </span>
                            <span className="block text-xs text-[#64748B]">{m.subtitle}</span>
                          </span>
                          <span
                            className={`h-4 w-4 shrink-0 rounded-full border-2 ${
                              active
                                ? "border-[#2563EB] bg-[#2563EB] shadow-[inset_0_0_0_3px_#FFFFFF]"
                                : "border-[#CBD5E1]"
                            }`}
                          />
                        </button>
                      );
                    })}
                  </div>

                  {/* Safe illustrative panel for selected method (ZERO real inputs!) */}
                  <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-xs">
                    {selectedMethod === "upi" && (
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                          <p className="font-semibold text-[#0F172A]">Illustrative UPI demo flow</p>
                          <p className="mt-1 text-[#475569]">
                            Demo handle: <span className="font-mono">demo-checkout@collectiq</span>{" "}
                            (non-payable, illustrative only).
                          </p>
                          <p className="mt-1 text-[11px] text-[#64748B]">
                            No real UPI app or PIN prompt will be opened.
                          </p>
                        </div>
                        <div className="shrink-0 rounded-lg border border-dashed border-[#CBD5E1] bg-white px-4 py-3 text-center">
                          <p className="text-[11px] font-semibold text-[#0F172A]">
                            Open demo checkout
                          </p>
                          <p className="mt-0.5 text-[10px] text-[#64748B]">Non-payable link only</p>
                        </div>
                      </div>
                    )}

                    {selectedMethod === "card" && (
                      <div className="space-y-1.5">
                        <p className="font-semibold text-[#0F172A]">
                          Preconfigured fictional demo card
                        </p>
                        <div className="mt-2 rounded-lg border border-[#CBD5E1] bg-white p-3.5">
                          <p className="font-mono text-sm font-semibold tracking-wider text-[#0F172A]">
                            XXXX XXXX XXXX 0000
                          </p>
                          <div className="mt-2 flex gap-6 text-[11px] text-[#64748B]">
                            <span>Holder: DEMO BUYER</span>
                            <span>Valid: DEMO</span>
                          </div>
                        </div>
                        <p className="text-[11px] text-[#64748B]">
                          Real card numbers, CVV, expiry dates, and OTPs are never collected.
                        </p>
                      </div>
                    )}

                    {selectedMethod === "netbanking" && (
                      <div className="space-y-2">
                        <p className="font-semibold text-[#0F172A]">Select fictional demo bank</p>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          {DEMO_BANKS.map((bank) => (
                            <button
                              key={bank}
                              type="button"
                              onClick={() => setSelectedBank(bank)}
                              className={`rounded-md border px-3 py-2 text-left text-[11px] font-medium ${
                                selectedBank === bank
                                  ? "border-[#2563EB] bg-[#EFF6FF] text-[#1D4ED8]"
                                  : "border-[#E2E8F0] bg-white text-[#475569]"
                              }`}
                            >
                              {bank}
                            </button>
                          ))}
                        </div>
                        <p className="text-[11px] text-[#64748B]">
                          No banking login or credentials are required.
                        </p>
                      </div>
                    )}

                    {selectedMethod === "bank_transfer" && (
                      <div className="space-y-1">
                        <p className="font-semibold text-[#0F172A]">
                          Fictional NEFT / RTGS demonstration details
                        </p>
                        <p className="font-mono text-[#475569]">
                          Account: DEMO-0000-0000-0000 · IFSC: DEMO0000001
                        </p>
                        <p className="text-[11px] text-[#64748B]">
                          Do not send money to this fictional reference account.
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Secondary compact demo outcome selector */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E2E8F0] bg-white px-3.5 py-2.5">
                    <span className="text-[11px] font-medium text-[#64748B]">
                      Demo outcome control
                    </span>
                    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Demo outcome">
                      {(
                        [
                          ["success", "Successful"],
                          ["failed", "Failed"],
                          ["pending", "Pending"],
                          ["cancelled", "Cancelled"],
                        ] as Array<[SimOutcome, string]>
                      ).map(([val, label]) => (
                        <button
                          key={val}
                          type="button"
                          onClick={() => setSelectedOutcome(val)}
                          className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                            selectedOutcome === val
                              ? "border-[#2563EB] bg-[#EFF6FF] text-[#1D4ED8]"
                              : "border-[#E2E8F0] bg-[#F8FAFC] text-[#475569] hover:text-[#0F172A]"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Primary CTA */}
                  <button
                    type="button"
                    disabled={simulateMutation.isPending}
                    onClick={() => simulateMutation.mutate()}
                    className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-[#2563EB] px-4 text-sm font-semibold text-white transition-colors hover:bg-[#1D4ED8] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {simulateMutation.isPending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        Processing simulated payment…
                      </>
                    ) : selectedOutcome === "success" ? (
                      `${METHOD_ACTION_LABEL[selectedMethod]} · ${formatINR(effectiveAmount)}`
                    ) : (
                      `Simulate payment of ${formatINR(effectiveAmount)}`
                    )}
                  </button>
                </div>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
