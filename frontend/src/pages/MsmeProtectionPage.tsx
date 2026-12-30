import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Calculator,
  CheckCircle2,
  Download,
  ExternalLink,
  Scale,
  ShieldAlert,
} from "lucide-react";
import { useState } from "react";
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
} from "@/components/ui/Primitives";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { REPORTS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import { formatINR, formatShortDate, todayIsoDate } from "@/utils/format";

interface OfficialResource {
  title: string;
  url: string;
  scope: string;
}

interface EligibilityCheck {
  item: string;
  passed: boolean;
}

interface MsmePortfolioItem {
  invoice_id: string;
  invoice_number: string;
  customer_name: string;
  invoice_date: string;
  acceptance_date_verified: boolean;
  contractual_due_date: string;
  indicative_statutory_due_date: string;
  days_to_statutory_due: number;
  outstanding_amount: string;
  indicative_interest: string;
  indicator: string;
  has_active_dispute: boolean;
  evidence_summary: {
    commitments_logged: number;
    customer_conversations: number;
    needs_delivery_acceptance_proof: boolean;
  };
}

interface MsmePortfolioResponse {
  as_of_date: string;
  eligibility: {
    eligible_for_review: boolean;
    status: string;
    enterprise_class: string;
    activity_type: string;
    checklist: EligibilityCheck[];
    note: string;
  };
  rbi_bank_rate_annual_pct_assumed: string;
  past_statutory_deadline_count: number;
  approaching_deadline_count: number;
  official_resources: OfficialResource[];
  disclaimer: string;
  items: MsmePortfolioItem[];
}

interface InterestCalcResponse {
  indicative_only: boolean;
  principal: string;
  acceptance_date: string;
  statutory_days_applied: number;
  statutory_due_date: string;
  rule_applied: string;
  as_of_date: string;
  days_beyond_statutory_due: number;
  rbi_bank_rate_annual_pct: string;
  section16_multiplier: number;
  effective_annual_interest_pct: string;
  rate_effective_note: string;
  completed_months_compounded: number;
  remaining_days_prorata: number;
  indicative_interest: string;
  indicative_total_recoverable: string;
  legal_disclaimer: string;
}

const INDICATOR_LABEL: Record<string, string> = {
  past_statutory_deadline: "Past Indicative Deadline",
  approaching_deadline: "Approaching (<=10d)",
  disputed_review_required: "Disputed — Review",
  eligibility_unverified: "Eligibility Unverified",
  within_window: "Within Window",
};

export function MsmeProtectionPage() {
  const [enterpriseClass, setEnterpriseClass] = useState("small");
  const [hasUdyam, setHasUdyam] = useState(true);
  const [activityType, setActivityType] = useState("manufacturing");
  const [hasWrittenAgreement, setHasWrittenAgreement] = useState(true);
  const [rbiBankRate, setRbiBankRate] = useState("6.75");

  // Standalone Section 16 calculator state
  const [calcPrincipal, setCalcPrincipal] = useState("100000.00");
  const [calcAcceptanceDate, setCalcAcceptanceDate] = useState("2026-09-01");
  const [calcCreditDays, setCalcCreditDays] = useState("30");
  const [calcWritten, setCalcWritten] = useState(true);
  const [calcAsOf, setCalcAsOf] = useState(todayIsoDate());
  const [calcErr, setCalcErr] = useState<string | null>(null);

  const portfolioQuery = useQuery({
    queryKey: [
      "msme-protection",
      enterpriseClass,
      hasUdyam,
      activityType,
      hasWrittenAgreement,
      rbiBankRate,
    ],
    queryFn: () => {
      const qs = new URLSearchParams({
        enterprise_class: enterpriseClass,
        has_udyam_registration: String(hasUdyam),
        activity_type: activityType,
        has_written_agreement: String(hasWrittenAgreement),
        rbi_bank_rate_annual_pct: rbiBankRate || "0",
      });
      return apiRequest<MsmePortfolioResponse>(`/api/v1/msme/protection?${qs.toString()}`);
    },
  });

  const calcMutation = useMutation({
    mutationFn: () =>
      apiRequest<InterestCalcResponse>("/api/v1/msme/interest-calculator", {
        method: "POST",
        body: JSON.stringify({
          principal: calcPrincipal,
          acceptance_date: calcAcceptanceDate,
          agreed_credit_days: Number(calcCreditDays || 0),
          has_written_agreement: calcWritten,
          as_of_date: calcAsOf,
          rbi_bank_rate_annual_pct: rbiBankRate || "0",
        }),
      }),
    onSuccess: () => setCalcErr(null),
    onError: (err) => setCalcErr(err instanceof Error ? err.message : "Calculation failed."),
  });

  const data = portfolioQuery.data;
  const items = data?.items ?? [];

  function downloadEvidenceJson() {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `collectiq-msme-evidence-${data.as_of_date}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function downloadEvidenceCsv() {
    if (!data) return;
    const header = [
      "Invoice Number",
      "Customer",
      "Invoice Date (Proxy)",
      "Contractual Due Date",
      "Indicative Statutory Due",
      "Days To Statutory Due",
      "Outstanding INR",
      "Indicative Sec 16 Interest INR",
      "Indicator",
      "Active Dispute",
      "Commitments Logged",
      "Conversations",
      "Acceptance Proof Needed",
    ];
    const escape = (v: string | number | boolean) => `"${String(v).replace(/"/g, '""')}"`;
    const rows = data.items.map((it) =>
      [
        it.invoice_number,
        it.customer_name,
        it.invoice_date,
        it.contractual_due_date,
        it.indicative_statutory_due_date,
        it.days_to_statutory_due,
        it.outstanding_amount,
        it.indicative_interest,
        it.indicator,
        it.has_active_dispute,
        it.evidence_summary.commitments_logged,
        it.evidence_summary.customer_conversations,
        it.evidence_summary.needs_delivery_acceptance_proof,
      ]
        .map(escape)
        .join(","),
    );
    const blob = new Blob([[header.map(escape).join(","), ...rows].join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `collectiq-msme-evidence-${data.as_of_date}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <WorkspaceLayout
      title="Payment rights"
      subtitle="Statutory 45-day payment deadline checks, evidence checklists, and indicative delayed-payment interest"
      breadcrumbs={[
        { label: "Home", to: "/" },
        { label: "Reports", to: "/reports" },
        { label: "Payment rights" },
      ]}
      actions={
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={!data} onClick={downloadEvidenceCsv}>
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Export CSV
          </Button>
          <Button variant="secondary" disabled={!data} onClick={downloadEvidenceJson}>
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            Evidence JSON
          </Button>
        </div>
      }
    >
      <div className="space-y-5">
        <SectionSubNav ariaLabel="Reports sections" items={REPORTS_SUBNAV} />
        <InsightPanel tone="warning" title="Indicative Legal Review Aid — Not Legal Advice">
          CollectIQ never files complaints, sends legal threats, or applies the 45-day rule
          indiscriminately. Sections 15–18 protections generally apply only to Udyam-registered{" "}
          <strong>Micro &amp; Small</strong> manufacturing or service enterprises. Verify delivery
          and acceptance dates, written agreements, Udyam validity, and the current{" "}
          <strong>RBI Bank Rate</strong> (not Repo Rate) before any formal review.
        </InsightPanel>

        {/* Eligibility & Rate Parameters */}
        <Card>
          <SectionHeader
            title="Supplier Eligibility & Calculation Assumptions"
            description="Adjust enterprise details honestly; ineligible or unverified profiles disable statutory interest totals."
          />
          <div className="grid grid-cols-1 gap-4 p-5 sm:grid-cols-2 lg:grid-cols-5">
            <Field label="Enterprise Class" htmlFor="msme-class">
              <Select
                id="msme-class"
                value={enterpriseClass}
                onChange={(e) => setEnterpriseClass(e.target.value)}
              >
                <option value="micro">Micro</option>
                <option value="small">Small</option>
                <option value="medium">Medium (Excluded Sec. 15–18)</option>
                <option value="unknown">Unknown / Unverified</option>
              </Select>
            </Field>
            <Field label="Core Activity" htmlFor="msme-activity">
              <Select
                id="msme-activity"
                value={activityType}
                onChange={(e) => setActivityType(e.target.value)}
              >
                <option value="manufacturing">Manufacturing</option>
                <option value="services">Services</option>
                <option value="trading">Trading Only (Excluded)</option>
              </Select>
            </Field>
            <Field label="RBI Bank Rate (% p.a.)" htmlFor="msme-rate" hint="NOT Repo Rate">
              <Input
                id="msme-rate"
                type="number"
                step="0.05"
                min="0"
                max="25"
                value={rbiBankRate}
                onChange={(e) => setRbiBankRate(e.target.value)}
              />
            </Field>
            <div className="flex flex-col justify-center gap-2 pt-3 text-xs">
              <label className="inline-flex items-center gap-2 font-medium text-[#0F172A]">
                <input
                  type="checkbox"
                  checked={hasUdyam}
                  onChange={(e) => setHasUdyam(e.target.checked)}
                  className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                />
                Valid Udyam Registration
              </label>
              <label className="inline-flex items-center gap-2 font-medium text-[#0F172A]">
                <input
                  type="checkbox"
                  checked={hasWrittenAgreement}
                  onChange={(e) => setHasWrittenAgreement(e.target.checked)}
                  className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                />
                Written Credit Agreement
              </label>
            </div>
            <div className="flex items-center">
              {data && (
                <div
                  className={`w-full rounded-md border px-3 py-2 text-xs ${
                    data.eligibility.eligible_for_review
                      ? "border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]"
                      : "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]"
                  }`}
                >
                  <p className="flex items-center gap-1.5 font-semibold">
                    {data.eligibility.eligible_for_review ? (
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    ) : (
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    )}
                    {data.eligibility.eligible_for_review
                      ? "Eligible (Preliminary)"
                      : "Ineligible / Unverified"}
                  </p>
                  <p className="mt-1 text-[11px]">{data.eligibility.note}</p>
                </div>
              )}
            </div>
          </div>
          {data && (
            <div className="flex flex-wrap gap-3 border-t border-[#E2E8F0] bg-[#F8FAFC] px-5 py-3 text-[11px]">
              {data.eligibility.checklist.map((chk) => (
                <span
                  key={chk.item}
                  className={`inline-flex items-center gap-1.5 font-medium ${
                    chk.passed ? "text-[#166534]" : "text-[#B45309]"
                  }`}
                >
                  {chk.passed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  ) : (
                    <ShieldAlert className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  )}
                  {chk.item}
                </span>
              ))}
            </div>
          )}
        </Card>

        {/* KPIs */}
        {data && (
          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label="Past Indicative Deadline"
              value={data.past_statutory_deadline_count}
              tone={data.past_statutory_deadline_count > 0 ? "danger" : "default"}
              meta="Requires acceptance-date verification"
            />
            <KpiCard
              label="Approaching (<=10 Days)"
              value={data.approaching_deadline_count}
              tone={data.approaching_deadline_count > 0 ? "warning" : "default"}
              meta={hasWrittenAgreement ? "Max 45d cap applied" : "15d default rule"}
            />
            <KpiCard
              label="Assumed Sec. 16 Rate"
              value={`${(Number(data.rbi_bank_rate_annual_pct_assumed) * 3).toFixed(2)}%`}
              tone="primary"
              meta={`3× ${data.rbi_bank_rate_annual_pct_assumed}% RBI Bank Rate`}
            />
            <KpiCard
              label="Open Invoices Reviewed"
              value={items.length}
              meta={`As of ${formatShortDate(data.as_of_date)}`}
            />
          </section>
        )}

        {/* Portfolio Table */}
        <section>
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-heading text-sm font-semibold text-[#0F172A]">
              Portfolio Statutory Deadline Screening
            </h2>
            <p className="text-[11px] text-[#64748B]">
              Uses invoice date strictly as an indicative proxy until delivery/acceptance proof is
              attached.
            </p>
          </div>
          {portfolioQuery.isLoading && <SkeletonTable rows={4} cols={6} />}
          {portfolioQuery.isError && (
            <ErrorBanner
              message="Failed to load MSME portfolio screening."
              onRetry={() => portfolioQuery.refetch()}
            />
          )}
          {!portfolioQuery.isLoading && !portfolioQuery.isError && items.length === 0 && (
            <EmptyState
              icon={<Scale className="h-5 w-5" aria-hidden="true" />}
              title="No open invoices to screen"
              description="Open receivables will appear here with indicative statutory deadlines and evidence readiness counts."
            />
          )}
          {items.length > 0 && (
            <TableShell>
              <table className="w-full min-w-[820px] text-left text-xs">
                <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                  <tr>
                    <th className="px-4 py-3">Invoice / Buyer</th>
                    <th className="px-4 py-3">Invoice Date</th>
                    <th className="px-4 py-3">Indicative Statutory Due</th>
                    <th className="px-4 py-3 text-right">Outstanding</th>
                    <th className="px-4 py-3 text-right">Indicative Sec. 16</th>
                    <th className="px-4 py-3">Evidence</th>
                    <th className="px-4 py-3">Indicator</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {items.map((it) => (
                    <tr key={it.invoice_id} className="hover:bg-[#F8FAFC]">
                      <td className="px-4 py-3">
                        <p className="font-semibold text-[#0F172A]">{it.invoice_number}</p>
                        <p className="text-[11px] text-[#64748B]">{it.customer_name}</p>
                      </td>
                      <td className="px-4 py-3 text-[#475569]">
                        <p>{formatShortDate(it.invoice_date)}</p>
                        <p className="text-[10px] text-[#94A3B8]">Proxy only</p>
                      </td>
                      <td className="px-4 py-3 text-[#475569]">
                        <p>{formatShortDate(it.indicative_statutory_due_date)}</p>
                        <p
                          className={`text-[10px] font-medium ${
                            it.days_to_statutory_due < 0 ? "text-[#DC2626]" : "text-[#64748B]"
                          }`}
                        >
                          {it.days_to_statutory_due < 0
                            ? `${Math.abs(it.days_to_statutory_due)}d past`
                            : `${it.days_to_statutory_due}d remaining`}
                        </p>
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                        {formatINR(it.outstanding_amount)}
                      </td>
                      <td className="tabular-nums px-4 py-3 text-right text-[#2563EB]">
                        {formatINR(it.indicative_interest)}
                      </td>
                      <td className="px-4 py-3 text-[11px] text-[#475569]">
                        <p>{it.evidence_summary.commitments_logged} promise(s)</p>
                        <p>{it.evidence_summary.customer_conversations} thread(s)</p>
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge
                          status={
                            it.indicator === "past_statutory_deadline"
                              ? "critical"
                              : it.indicator === "approaching_deadline"
                                ? "warning"
                                : it.indicator === "disputed_review_required"
                                  ? "disputed"
                                  : it.indicator === "within_window"
                                    ? "low"
                                    : "medium"
                          }
                          label={INDICATOR_LABEL[it.indicator] ?? it.indicator}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableShell>
          )}
        </section>

        {/* Interactive Section 16 Calculator + Official Portals */}
        <section className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <SectionHeader
              title="Indicative Section 16 Interest Calculator"
              description="Compound interest with monthly rests at 3× the user-supplied RBI Bank Rate."
            />
            <div className="space-y-4 p-5">
              {calcErr && <ErrorBanner message={calcErr} />}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="Principal (INR)" htmlFor="calc-principal">
                  <Input
                    id="calc-principal"
                    value={calcPrincipal}
                    onChange={(e) => setCalcPrincipal(e.target.value)}
                  />
                </Field>
                <Field label="Acceptance Date" htmlFor="calc-acc">
                  <Input
                    id="calc-acc"
                    type="date"
                    value={calcAcceptanceDate}
                    onChange={(e) => setCalcAcceptanceDate(e.target.value)}
                  />
                </Field>
                <Field label="Agreed Credit Days" htmlFor="calc-days">
                  <Input
                    id="calc-days"
                    type="number"
                    min="0"
                    max="365"
                    value={calcCreditDays}
                    onChange={(e) => setCalcCreditDays(e.target.value)}
                    disabled={!calcWritten}
                  />
                </Field>
                <Field label="As Of Date" htmlFor="calc-asof">
                  <Input
                    id="calc-asof"
                    type="date"
                    value={calcAsOf}
                    onChange={(e) => setCalcAsOf(e.target.value)}
                  />
                </Field>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <label className="inline-flex items-center gap-2 text-xs font-medium text-[#0F172A]">
                  <input
                    type="checkbox"
                    checked={calcWritten}
                    onChange={(e) => setCalcWritten(e.target.checked)}
                    className="h-4 w-4 rounded border-[#CBD5E1] text-[#2563EB]"
                  />
                  Written agreement exists (caps Sec. 15 at 45d; unchecked = 15d default)
                </label>
                <Button
                  variant="primary"
                  size="md"
                  disabled={calcMutation.isPending}
                  onClick={() => calcMutation.mutate()}
                >
                  <Calculator className="h-3.5 w-3.5" aria-hidden="true" />
                  {calcMutation.isPending ? "Calculating…" : "Calculate Indicative Interest"}
                </Button>
              </div>

              {calcMutation.data && (
                <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-xs">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div>
                      <p className="text-[11px] text-[#64748B]">Statutory Due Date</p>
                      <p className="mt-0.5 font-semibold text-[#0F172A]">
                        {formatShortDate(calcMutation.data.statutory_due_date)}
                      </p>
                      <p className="text-[10px] text-[#64748B]">
                        {calcMutation.data.statutory_days_applied}d rule
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[#64748B]">Days Delayed</p>
                      <p className="tabular-nums mt-0.5 font-semibold text-[#DC2626]">
                        {calcMutation.data.days_beyond_statutory_due}d
                      </p>
                      <p className="text-[10px] text-[#64748B]">
                        {calcMutation.data.completed_months_compounded}mo +{" "}
                        {calcMutation.data.remaining_days_prorata}d
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[#64748B]">Indicative Interest</p>
                      <p className="tabular-nums mt-0.5 font-bold text-[#2563EB]">
                        {formatINR(calcMutation.data.indicative_interest)}
                      </p>
                      <p className="text-[10px] text-[#64748B]">
                        @{calcMutation.data.effective_annual_interest_pct}% p.a.
                      </p>
                    </div>
                    <div>
                      <p className="text-[11px] text-[#64748B]">Indicative Total</p>
                      <p className="tabular-nums mt-0.5 font-bold text-[#0F172A]">
                        {formatINR(calcMutation.data.indicative_total_recoverable)}
                      </p>
                    </div>
                  </div>
                  <p className="mt-3 text-[11px] text-[#64748B]">
                    {calcMutation.data.rule_applied}. {calcMutation.data.legal_disclaimer}
                  </p>
                </div>
              )}
            </div>
          </Card>

          <Card>
            <SectionHeader
              title="Official Government Resources"
              description="Always verify statutory rules and rates on authoritative portals."
            />
            <div className="divide-y divide-[#E2E8F0]">
              {(data?.official_resources ?? []).map((res) => (
                <div key={res.url} className="p-4 text-xs">
                  <a
                    href={res.url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1.5 font-semibold text-[#2563EB] hover:underline"
                  >
                    {res.title}
                    <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                  </a>
                  <p className="mt-1 text-[11px] text-[#64748B]">{res.scope}</p>
                </div>
              ))}
            </div>
          </Card>
        </section>
      </div>
    </WorkspaceLayout>
  );
}
