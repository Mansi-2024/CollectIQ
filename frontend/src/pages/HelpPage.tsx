import {
  ArrowRight,
  FileSpreadsheet,
  HelpCircle,
  Landmark,
  MessageSquare,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Card, SectionHeader } from "@/components/ui/Primitives";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";

const GUIDES = [
  {
    icon: FileSpreadsheet,
    title: "Import your invoices",
    body: "Upload TallyPrime, Zoho Books, Excel, CSV, or digital PDF invoices. CollectIQ checks for duplicates and lets you confirm columns before saving anything.",
    to: "/imports",
    cta: "Import data",
  },
  {
    icon: MessageSquare,
    title: "Understand customer messages",
    body: "Paste WhatsApp, SMS, or email replies in English, Hindi, Marathi, or Hinglish. Review extracted payment promises and payment issues before approving any action.",
    to: "/agentiq",
    cta: "Open customer messages",
  },
  {
    icon: Landmark,
    title: "Match bank payments",
    body: "Upload a CSV or Excel bank statement to match incoming credits against open invoices. No bank password or net-banking login is ever required.",
    to: "/reconciliation",
    cta: "Match bank payments",
  },
  {
    icon: Wallet,
    title: "Plan for upcoming expenses",
    body: "Add salaries, rent, electricity, taxes, and supplier bills in Cash Flow to spot upcoming cash gaps early and test what-if scenarios safely.",
    to: "/cashiq",
    cta: "Open cash flow",
  },
];

const TERMS = [
  {
    term: "Overdue payment",
    meaning: "An unpaid invoice whose due date has already passed.",
  },
  {
    term: "Payment promise",
    meaning:
      "A date and amount a customer says they will pay. It never reduces your invoice balance until the money actually arrives.",
  },
  {
    term: "Payment issue",
    meaning:
      "A reason a customer is holding payment (such as damaged goods, short quantity, or GST mismatch). Reminders pause automatically on that invoice until resolved.",
  },
  {
    term: "Expected payment date",
    meaning:
      "An estimate based on past payment patterns and credit terms. Actual payment timing can differ.",
  },
  {
    term: "Available cash",
    meaning:
      "The cash balance you enter for your business. CollectIQ uses it only to warn you if upcoming expenses exceed expected collections.",
  },
];

export function HelpPage() {
  return (
    <WorkspaceLayout
      title="Help"
      subtitle="Simple guides for running daily collections and cash flow in CollectIQ"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Help" }]}
    >
      <div className="space-y-5">
        <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {GUIDES.map(({ icon: Icon, title, body, to, cta }) => (
            <Card key={title} className="p-5">
              <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[#EFF6FF] text-[#2563EB]">
                <Icon className="h-4 w-4" aria-hidden="true" />
              </div>
              <h2 className="mt-3 font-heading text-sm font-semibold text-[#0F172A]">{title}</h2>
              <p className="mt-1.5 text-xs leading-relaxed text-[#64748B]">{body}</p>
              <Link
                to={to}
                className="mt-3 inline-flex items-center gap-1 text-xs font-semibold text-[#2563EB] hover:text-[#1D4ED8]"
              >
                {cta} <ArrowRight className="h-3 w-3" aria-hidden="true" />
              </Link>
            </Card>
          ))}
        </section>

        <Card>
          <SectionHeader
            title="Plain-language glossary"
            description="Key terms used across CollectIQ"
          />
          <dl className="divide-y divide-[#E2E8F0] px-5 py-1 text-xs">
            {TERMS.map(({ term, meaning }) => (
              <div key={term} className="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
                <dt className="font-semibold text-[#0F172A]">{term}</dt>
                <dd className="text-[#64748B] sm:col-span-2">{meaning}</dd>
              </div>
            ))}
          </dl>
        </Card>

        <Card className="p-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex items-start gap-3">
              <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-[#2563EB]" aria-hidden="true" />
              <div>
                <h2 className="font-heading text-sm font-semibold text-[#0F172A]">
                  Safety controls always stay on
                </h2>
                <p className="mt-1 max-w-2xl text-xs leading-relaxed text-[#64748B]">
                  CollectIQ never sends messages to customers, changes invoices from chat messages,
                  or marks payments received without your review or a matched payment record.
                </p>
              </div>
            </div>
            <Link
              to="/settings"
              className="inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC]"
            >
              <HelpCircle className="h-3.5 w-3.5 text-[#2563EB]" aria-hidden="true" />
              Review reminder rules
            </Link>
          </div>
        </Card>
      </div>
    </WorkspaceLayout>
  );
}
