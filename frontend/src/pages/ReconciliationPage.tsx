import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSpreadsheet, ShieldCheck, Upload } from "lucide-react";
import { useState } from "react";
import {
  Button,
  Card,
  InsightPanel,
  KpiCard,
  SectionHeader,
  Select,
  TableShell,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { PAYMENTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import { formatINR, formatShortDate } from "@/utils/format";

interface MatchCandidate {
  invoice_id: string;
  invoice_number: string;
  customer_id: string;
  customer_name: string;
  outstanding_amount: string;
  suggested_allocation: string;
  match_score: number;
  evidence: string[];
}

interface BankTxn {
  row_number: number;
  txn_key: string;
  transaction_date: string;
  value_date: string | null;
  direction: "credit" | "debit";
  amount: string;
  reference_number: string | null;
  narration: string;
  account_identifier: string | null;
  is_duplicate: boolean;
  match_band: string;
  requires_review: boolean;
  uncertainty_note: string;
  candidates: MatchCandidate[];
}

interface ReconPreviewResponse {
  file_name: string;
  file_hash_sha256: string;
  summary: {
    total_parsed: number;
    credits: number;
    high_confidence_matches: number;
    duplicates_detected: number;
    skipped_errors: number;
  };
  errors: Array<{ row: number; reason: string }>;
  transactions: BankTxn[];
}

export function ReconciliationPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [preview, setPreview] = useState<ReconPreviewResponse | null>(null);
  const [selectedInvoice, setSelectedInvoice] = useState<Record<string, string>>({});
  const [reconciledKeys, setReconciledKeys] = useState<Record<string, boolean>>({});
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const uploadMutation = useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData();
      fd.append("file", file);
      return apiRequest<ReconPreviewResponse>("/api/v1/reconciliation/bank-statement/preview", {
        method: "POST",
        body: fd,
      });
    },
    onSuccess: (res) => {
      setPreview(res);
      setErrMsg(null);
      setReconciledKeys({});
      const defaults: Record<string, string> = {};
      for (const txn of res.transactions) {
        if (txn.candidates.length > 0) {
          defaults[txn.txn_key] = txn.candidates[0].invoice_id;
        }
      }
      setSelectedInvoice(defaults);
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Failed to parse statement."),
  });

  const confirmMutation = useMutation({
    mutationFn: async ({ txn, cand }: { txn: BankTxn; cand: MatchCandidate }) =>
      apiRequest<{ status: string; payment_id: string }>(
        "/api/v1/reconciliation/bank-statement/confirm",
        {
          method: "POST",
          body: JSON.stringify({
            customer_id: cand.customer_id,
            invoice_id: cand.invoice_id,
            payment_date: txn.transaction_date,
            amount: cand.suggested_allocation,
            reference_number: txn.reference_number,
            txn_key: txn.txn_key,
            notes: `Bank statement match: ${txn.narration}`,
          }),
        },
      ),
    onSuccess: (_res, vars) => {
      setReconciledKeys((prev) => ({ ...prev, [vars.txn.txn_key]: true }));
      setFeedback(
        `Payments matched successfully: ${formatINR(vars.cand.suggested_allocation)} applied to ${vars.cand.invoice_number}.`,
      );
      setErrMsg(null);
      queryClient.invalidateQueries({ queryKey: ["payments"] });
      queryClient.invalidateQueries({ queryKey: ["invoices"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      queryClient.invalidateQueries({ queryKey: ["cashiq-forecast"] });
    },
    onError: (err) => setErrMsg(err instanceof Error ? err.message : "Reconciliation failed."),
  });

  return (
    <WorkspaceLayout
      title="Match bank payments"
      subtitle="Upload a CSV or Excel bank statement to match incoming credits against open invoices — no bank passwords required"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Payments", to: "/payments" },
        { label: "Match bank payments" },
      ]}
      actions={
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-[#2563EB] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#1D4ED8]">
          <Upload className="h-3.5 w-3.5" aria-hidden="true" />
          Upload Statement (CSV/XLSX)
          <input
            type="file"
            accept=".csv,.xlsx"
            className="hidden"
            disabled={!canWrite || uploadMutation.isPending}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) uploadMutation.mutate(f);
              e.target.value = "";
            }}
          />
        </label>
      }
    >
      <div className="space-y-5">
        <SectionSubNav ariaLabel="Payments sections" items={PAYMENTS_SUBNAV} />
        <InsightPanel tone="info" title="No Direct Bank Credentials Collected">
          CollectIQ never asks for net-banking usernames, passwords, OTPs, or screen-scraping
          tokens. Ambiguous matches always require explicit human confirmation before posting to the
          transactional payment ledger.
        </InsightPanel>

        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}
        {errMsg && <ErrorBanner message={errMsg} />}

        {!preview && (
          <Card className="p-8">
            <EmptyState
              icon={<FileSpreadsheet className="h-5 w-5" aria-hidden="true" />}
              title="Upload a CSV or XLSX bank statement"
              description="Supports Date, Value Date, Narration, Reference/UTR, Amount, or separate Deposit/Withdrawal columns. Download a sample CSV in Data Imports."
            />
          </Card>
        )}

        {preview && (
          <>
            <section className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              <KpiCard label="Rows Parsed" value={preview.summary.total_parsed} />
              <KpiCard label="Credits" value={preview.summary.credits} tone="primary" />
              <KpiCard
                label="High Confidence"
                value={preview.summary.high_confidence_matches}
                tone="success"
              />
              <KpiCard
                label="Duplicates"
                value={preview.summary.duplicates_detected}
                tone={preview.summary.duplicates_detected > 0 ? "warning" : "default"}
              />
              <KpiCard
                label="Skipped Errors"
                value={preview.summary.skipped_errors}
                tone={preview.summary.skipped_errors > 0 ? "danger" : "default"}
              />
            </section>

            <Card>
              <SectionHeader
                title={`Statement Review — ${preview.file_name}`}
                description={`SHA-256 prefix: ${preview.file_hash_sha256.slice(0, 12)} · Credits post idempotently through the real payment ledger.`}
              />
              <TableShell>
                <table className="w-full min-w-[920px] text-left text-xs">
                  <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                    <tr>
                      <th className="px-4 py-3">Date / Ref</th>
                      <th className="px-4 py-3">Narration</th>
                      <th className="px-4 py-3 text-right">Amount</th>
                      <th className="px-4 py-3">Match Status &amp; Evidence</th>
                      <th className="px-4 py-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0]">
                    {preview.transactions.map((txn) => {
                      const chosenId = selectedInvoice[txn.txn_key] ?? "";
                      const chosen = txn.candidates.find((c) => c.invoice_id === chosenId);
                      const isDone = Boolean(reconciledKeys[txn.txn_key]);
                      return (
                        <tr key={txn.txn_key} className="hover:bg-[#F8FAFC]">
                          <td className="px-4 py-3">
                            <p className="font-medium text-[#0F172A]">
                              {formatShortDate(txn.transaction_date)}
                            </p>
                            <p className="font-mono text-[10px] text-[#64748B]">
                              {txn.reference_number ?? "No ref"}
                            </p>
                          </td>
                          <td className="max-w-[240px] px-4 py-3 text-[#475569]">
                            <p className="truncate font-medium text-[#0F172A]">{txn.narration}</p>
                            <p className="text-[10px] uppercase text-[#94A3B8]">{txn.direction}</p>
                          </td>
                          <td
                            className={`tabular-nums px-4 py-3 text-right font-semibold ${
                              txn.direction === "credit" ? "text-[#16A34A]" : "text-[#64748B]"
                            }`}
                          >
                            {txn.direction === "debit" ? "−" : "+"}
                            {formatINR(txn.amount)}
                          </td>
                          <td className="max-w-[300px] px-4 py-3">
                            <div className="flex items-center gap-2">
                              <StatusBadge
                                status={
                                  isDone
                                    ? "paid"
                                    : txn.match_band === "high"
                                      ? "low"
                                      : txn.match_band === "duplicate"
                                        ? "warning"
                                        : txn.match_band === "debit_ignored"
                                          ? "cancelled"
                                          : "medium"
                                }
                                label={
                                  isDone
                                    ? "Reconciled"
                                    : txn.match_band.replace(/_/g, " ").toUpperCase()
                                }
                              />
                            </div>
                            <p className="mt-1 text-[11px] text-[#64748B]">
                              {txn.uncertainty_note}
                            </p>
                            {txn.candidates.length > 0 && !isDone && (
                              <div className="mt-1.5 space-y-1">
                                <Select
                                  aria-label={`Select invoice match for row ${txn.row_number}`}
                                  value={chosenId}
                                  onChange={(e) =>
                                    setSelectedInvoice((prev) => ({
                                      ...prev,
                                      [txn.txn_key]: e.target.value,
                                    }))
                                  }
                                  className="py-1 text-[11px]"
                                >
                                  {txn.candidates.map((c) => (
                                    <option key={c.invoice_id} value={c.invoice_id}>
                                      {c.invoice_number} ({c.customer_name}) — Score{" "}
                                      {Math.round(c.match_score * 100)}%
                                    </option>
                                  ))}
                                </Select>
                                {chosen && (
                                  <p className="text-[10px] text-[#2563EB]">
                                    {chosen.evidence.join(" · ")}
                                  </p>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right">
                            {isDone ? (
                              <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#16A34A]">
                                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                                Posted
                              </span>
                            ) : canWrite &&
                              txn.direction === "credit" &&
                              !txn.is_duplicate &&
                              chosen ? (
                              <Button
                                variant="primary"
                                disabled={confirmMutation.isPending}
                                onClick={() => confirmMutation.mutate({ txn, cand: chosen })}
                              >
                                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                                Confirm
                              </Button>
                            ) : (
                              <span className="text-[11px] text-[#94A3B8]">—</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </TableShell>
            </Card>
          </>
        )}
      </div>
    </WorkspaceLayout>
  );
}
