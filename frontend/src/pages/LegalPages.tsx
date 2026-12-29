import { ArrowLeft, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";

function LegalShell({
  title,
  updated,
  children,
}: {
  title: string;
  updated: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#111827]">
      <header className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-6 py-4">
          <Link to="/" className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[#2563EB] text-white">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            <span className="font-heading text-base font-extrabold text-[#0F172A]">CollectIQ</span>
          </Link>
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-[#2563EB] hover:text-[#1D4ED8]"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to home
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-6 py-12">
        <div className="rounded-lg border border-[#E2E8F0] bg-white p-8">
          <h1 className="font-heading text-2xl font-bold text-[#0F172A]">{title}</h1>
          <p className="mt-1 text-xs text-[#64748B]">Last updated: {updated}</p>
          <div className="mt-6 space-y-4 text-sm leading-relaxed text-[#334155]">{children}</div>
        </div>
      </main>
    </div>
  );
}

export function PrivacyPage() {
  return (
    <LegalShell title="Privacy Policy" updated="December 2026 (Early Access Draft)">
      <p>
        CollectIQ isolates every organization&apos;s customers, invoices, payments, imports, and
        communications strictly by organization tenant ID. Customer financial data is never shared
        across businesses.
      </p>
      <h2 className="font-heading text-base font-semibold text-[#0F172A]">Data Minimisation</h2>
      <p>
        When an external LLM provider is explicitly configured by an organization, only minimal
        business context required to analyse a message or query is transmitted. External AI keys and
        merchant payment secrets are stored exclusively on the backend and encrypted at rest.
      </p>
      <h2 className="font-heading text-base font-semibold text-[#0F172A]">
        Communications & Enquiries
      </h2>
      <p>
        Channel communication consent and opt-out records are maintained per customer, channel, and
        purpose. Early-access enquiries submitted on the public website are stored securely for
        product onboarding follow-up.
      </p>
    </LegalShell>
  );
}

export function TermsPage() {
  return (
    <LegalShell title="Terms of Service" updated="December 2026 (Early Access Draft)">
      <p>
        CollectIQ provides predictive receivables intelligence and collections workflow tooling for
        B2B businesses. Predictions and cash-flow forecasts are probabilistic decision-support
        estimates—never guaranteed payment outcomes.
      </p>
      <h2 className="font-heading text-base font-semibold text-[#0F172A]">
        Human Responsibility & Payments
      </h2>
      <p>
        All AI-proposed persistent actions require explicit review and approval inside the Approval
        Centre. Customer payments made through RecoverIQ payment links settle directly into the
        business&apos;s own connected merchant payment account; CollectIQ does not pool MSME funds.
      </p>
      <h2 className="font-heading text-base font-semibold text-[#0F172A]">No Warranty Claims</h2>
      <p>
        This build is prepared for early-access evaluation and hackathon demonstration. Commercial
        service-level terms and final pricing will be established prior to production rollout.
      </p>
    </LegalShell>
  );
}
