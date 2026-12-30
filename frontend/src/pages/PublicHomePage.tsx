import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, CheckCircle2, Lock, Menu, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";
import { ErrorBanner } from "@/components/ui/States";
import { apiRequest } from "@/services/api";

const contactSchema = z.object({
  name: z.string().min(2, "Enter your full name."),
  business_name: z.string().min(2, "Enter your business name."),
  work_email: z.string().email("Enter a valid work email."),
  phone: z.string().optional(),
  business_category: z.string().min(2),
  message: z.string().min(5, "Tell us briefly about your receivables workflow."),
  consent_given: z.literal(true, {
    error: "Please confirm consent to store your enquiry.",
  }),
});

type ContactValues = z.infer<typeof contactSchema>;

const ENGINES = [
  {
    name: "Import existing invoices",
    tag: "Step 1",
    desc: "Upload TallyPrime, Zoho Books, Excel, CSV, or PDF invoices in minutes without double entry.",
  },
  {
    name: "Identify payment delays",
    tag: "Step 2",
    desc: "See which upcoming bills may arrive late using historical customer payment patterns and clear delay ranges.",
  },
  {
    name: "Understand customer replies",
    tag: "Step 3",
    desc: "Read English, Hindi, Marathi, and Hinglish messages to spot payment promises and invoice issues—always reviewed before action.",
  },
  {
    name: "Plan collections",
    tag: "Step 4",
    desc: "Set a cash target by a deadline and get a clear list of customers to follow up with first.",
  },
  {
    name: "Track received payments",
    tag: "Step 5",
    desc: "Match bank receipts and partial payments against open bills with a complete audit trail.",
  },
  {
    name: "Protect upcoming expenses",
    tag: "Step 6",
    desc: "Compare expected collections against salaries, rent, suppliers, and loan payments before a shortage hits.",
  },
];

function PublicHeader() {
  const [open, setOpen] = useState(false);
  return (
    <header className="sticky top-0 z-30 border-b border-[#E2E8F0] bg-white">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-3.5">
        <Link to="/" className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[#2563EB] text-white">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          </div>
          <span className="font-heading text-lg font-extrabold tracking-tight text-[#0F172A]">
            CollectIQ
          </span>
        </Link>
        <nav
          aria-label="Primary navigation"
          className="hidden items-center gap-6 text-sm font-medium text-[#475569] md:flex"
        >
          <a href="#platform" className="hover:text-[#2563EB]">
            Platform
          </a>
          <a href="#how-it-works" className="hover:text-[#2563EB]">
            How It Works
          </a>
          <a href="#pricing" className="hover:text-[#2563EB]">
            Pricing
          </a>
          <a href="#security" className="hover:text-[#2563EB]">
            Security
          </a>
          <a href="#contact" className="hover:text-[#2563EB]">
            Contact
          </a>
        </nav>
        <div className="hidden items-center gap-3 md:flex">
          <Link to="/login" className="text-sm font-medium text-[#0F172A] hover:text-[#2563EB]">
            Sign in
          </Link>
          <Link
            to="/register"
            className="rounded-md bg-[#2563EB] px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#1D4ED8]"
          >
            Get Started
          </Link>
        </div>
        <button
          type="button"
          onClick={() => setOpen(!open)}
          className="rounded-md border border-[#E2E8F0] p-1.5 text-[#0F172A] md:hidden"
          aria-label="Toggle menu"
          aria-expanded={open}
        >
          {open ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
        </button>
      </div>
      {open && (
        <div className="space-y-3 border-t border-[#E2E8F0] bg-white px-6 py-4 text-sm md:hidden">
          <a href="#platform" className="block text-[#475569]" onClick={() => setOpen(false)}>
            Platform
          </a>
          <a href="#how-it-works" className="block text-[#475569]" onClick={() => setOpen(false)}>
            How It Works
          </a>
          <a href="#pricing" className="block text-[#475569]" onClick={() => setOpen(false)}>
            Pricing
          </a>
          <a href="#contact" className="block text-[#475569]" onClick={() => setOpen(false)}>
            Contact
          </a>
          <div className="flex gap-3 pt-2">
            <Link to="/login" className="font-medium text-[#0F172A]">
              Sign in
            </Link>
            <Link
              to="/register"
              className="rounded-md bg-[#2563EB] px-3 py-1.5 text-xs font-semibold text-white"
            >
              Get Started
            </Link>
          </div>
        </div>
      )}
    </header>
  );
}

export function PublicHomePage() {
  const [submitMsg, setSubmitMsg] = useState<string | null>(null);
  const [submitErr, setSubmitErr] = useState<string | null>(null);

  const form = useForm<ContactValues>({
    resolver: zodResolver(contactSchema),
    defaultValues: {
      name: "",
      business_name: "",
      work_email: "",
      phone: "",
      business_category: "manufacturer",
      message: "",
      consent_given: true,
    },
  });

  async function onSubmit(values: ContactValues) {
    setSubmitErr(null);
    setSubmitMsg(null);
    try {
      const res = await apiRequest<{ message: string }>("/api/v1/public/contact", {
        method: "POST",
        body: JSON.stringify(values),
      });
      setSubmitMsg(res.message);
      form.reset();
    } catch (err) {
      setSubmitErr(err instanceof Error ? err.message : "Could not submit enquiry.");
    }
  }

  return (
    <div className="min-h-screen bg-white text-[#111827]">
      <PublicHeader />

      {/* Hero Section */}
      <section className="border-b border-[#E2E8F0] bg-[#F8FAFC]">
        <div className="mx-auto grid max-w-6xl grid-cols-1 items-center gap-10 px-6 py-16 lg:grid-cols-12 lg:py-20">
          <div className="lg:col-span-7">
            <span className="inline-flex rounded border border-[#BFDBFE] bg-[#EFF6FF] px-3 py-1 text-xs font-semibold text-[#2563EB]">
              Receivables &amp; Cash Flow for Indian MSMEs
            </span>
            <h1 className="mt-5 font-heading text-4xl font-extrabold tracking-tight text-[#0F172A] sm:text-5xl">
              Know who will pay late before it affects your business.
            </h1>
            <p className="mt-5 max-w-2xl text-base leading-relaxed text-[#475569]">
              Import your existing invoices, understand customer payment commitments and plan
              collections before salaries and supplier bills are due.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                to="/login"
                className="inline-flex items-center gap-2 rounded-md bg-[#2563EB] px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-[#1D4ED8]"
              >
                Explore the demo
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/register"
                className="inline-flex items-center rounded-md border border-[#CBD5E1] bg-white px-5 py-3 text-sm font-semibold text-[#0F172A] hover:bg-[#F8FAFC]"
              >
                Create a workspace
              </Link>
            </div>
            <p className="mt-3 text-xs text-[#64748B]">
              Demo access is available inside authenticated, authorized workspaces using sample
              data.
            </p>
          </div>

          {/* Illustrative Product Preview (explicitly labelled sample) */}
          <div className="lg:col-span-5">
            <div className="rounded-lg border border-[#E2E8F0] bg-white p-5 shadow-subtle">
              <div className="flex items-center justify-between border-b border-[#E2E8F0] pb-3">
                <p className="text-xs font-semibold text-[#0F172A]">Sample workspace preview</p>
                <span className="rounded border border-[#BFDBFE] bg-[#EFF6FF] px-2 py-0.5 text-[10px] font-semibold text-[#1D4ED8]">
                  Illustrative data
                </span>
              </div>
              <div className="mt-3 grid grid-cols-2 gap-2.5 text-xs">
                <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                  <p className="text-[11px] text-[#64748B]">Outstanding invoices</p>
                  <p className="tabular-nums mt-0.5 font-heading text-base font-bold text-[#0F172A]">
                    ₹18,50,000
                  </p>
                </div>
                <div className="rounded-md border border-[#FECACA] bg-[#FEF2F2] p-3">
                  <p className="text-[11px] text-[#991B1B]">Upcoming expense gap</p>
                  <p className="tabular-nums mt-0.5 font-heading text-base font-bold text-[#B91C1C]">
                    ₹2,20,000
                  </p>
                </div>
              </div>
              <ul className="mt-3 divide-y divide-[#F1F5F9] text-xs">
                {[
                  ["Apex Auto Components", "18d overdue · Issue logged", "₹1,50,000"],
                  ["Bharat Precision Works", "Payment promised Friday", "₹85,000"],
                  ["Kaveri Industrial Supply", "Recommended follow-up", "₹70,000"],
                ].map(([cust, statusText, amt]) => (
                  <li key={cust} className="flex items-center justify-between py-2.5">
                    <div>
                      <p className="font-semibold text-[#0F172A]">{cust}</p>
                      <p className="text-[11px] text-[#64748B]">{statusText}</p>
                    </div>
                    <span className="tabular-nums font-semibold text-[#0F172A]">{amt}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Five Engines */}
      <section id="platform" className="mx-auto max-w-6xl px-6 py-16">
        <div className="max-w-2xl">
          <h2 className="font-heading text-2xl font-bold tracking-tight text-[#0F172A] sm:text-3xl">
            Built around the everyday cash cycle of your business
          </h2>
          <p className="mt-2 text-sm text-[#64748B]">
            Import your existing TallyPrime, Zoho Books, CSV, Excel, or digital PDF records—no
            double entry required.
          </p>
        </div>
        <div className="mt-10 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {ENGINES.map((engine) => (
            <div
              key={engine.name}
              className="rounded-lg border border-[#E2E8F0] bg-white p-6 shadow-subtle transition-colors hover:border-[#2563EB]"
            >
              <span className="inline-flex rounded border border-[#E2E8F0] bg-[#F8FAFC] px-2 py-0.5 text-[10px] font-semibold text-[#475569] uppercase">
                {engine.tag}
              </span>
              <h3 className="mt-3 font-heading text-base font-bold text-[#0F172A]">
                {engine.name}
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-[#64748B]">{engine.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="bg-[#0F172A] text-white">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <h2 className="font-heading text-2xl font-bold tracking-tight sm:text-3xl">
            From accounting export to verified reconciliation
          </h2>
          <div className="mt-10 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[
              [
                "01",
                "Import existing invoices",
                "Upload TallyPrime, Zoho Books, CSV/XLSX, or digital PDF invoices.",
              ],
              [
                "02",
                "Identify payment delays",
                "See which upcoming bills may arrive late based on customer history.",
              ],
              [
                "03",
                "Understand customer replies",
                "Review Hinglish, Hindi, Marathi, and English promises and invoice issues.",
              ],
              [
                "04",
                "Plan collections & approve",
                "Build a collection goal plan and approve every follow-up before anything goes out.",
              ],
              [
                "05",
                "Share payment options",
                "Create payment links in test or activated account mode.",
              ],
              [
                "06",
                "Match receipts & update cash flow",
                "Verified payments update open balances and upcoming cash outlook automatically.",
              ],
            ].map(([num, title, desc]) => (
              <div key={num} className="rounded-lg border border-[#1E293B] bg-[#1E293B]/45 p-5">
                <span className="font-mono text-xs font-semibold text-[#60A5FA]">{num}</span>
                <h3 className="mt-2 font-heading text-sm font-bold text-white">{title}</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-[#CBD5E1]">{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Pricing (Honest Early-Access Scope) */}
      <section id="pricing" className="border-b border-[#E2E8F0] bg-white">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <div className="grid grid-cols-1 items-center gap-8 lg:grid-cols-12">
            <div className="lg:col-span-7">
              <span className="text-xs font-semibold text-[#2563EB] uppercase">Pricing</span>
              <h2 className="mt-2 font-heading text-2xl font-bold text-[#0F172A] sm:text-3xl">
                Early-Access Evaluation Program
              </h2>
              <p className="mt-3 text-sm leading-relaxed text-[#64748B]">
                CollectIQ is currently in early-access evaluation. Final commercial pricing tiers
                will be published after pilot validation—we do not display placeholder prices or
                unverified SLA guarantees.
              </p>
            </div>
            <div className="lg:col-span-5">
              <div className="rounded-lg border border-[#BFDBFE] bg-[#EFF6FF] p-6">
                <p className="font-heading text-base font-bold text-[#0F172A]">
                  What&apos;s included in early access
                </p>
                <ul className="mt-3 space-y-2 text-xs text-[#1E3A8A]">
                  <li>• Private workspace for your business team</li>
                  <li>• Tally, Zoho, CSV, Excel, and digital PDF imports</li>
                  <li>• Human-reviewed customer replies and follow-ups</li>
                  <li>• Goal-based collection planning &amp; cash flow outlook</li>
                </ul>
                <a
                  href="#contact"
                  className="mt-5 inline-flex items-center gap-1.5 rounded-md bg-[#2563EB] px-4 py-2 text-xs font-semibold text-white hover:bg-[#1D4ED8]"
                >
                  Request Early Access <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Trust & Security */}
      <section id="security" className="border-b border-[#E2E8F0] bg-[#F8FAFC]">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <div className="flex items-center gap-2 text-[#2563EB]">
            <Lock className="h-4 w-4" aria-hidden="true" />
            <span className="text-xs font-semibold tracking-wider uppercase">
              Built-in Controls
            </span>
          </div>
          <h2 className="mt-2 font-heading text-2xl font-bold text-[#0F172A]">
            Security & Financial Integrity First
          </h2>
          <ul className="mt-6 grid grid-cols-1 gap-4 text-sm text-[#334155] sm:grid-cols-2 lg:grid-cols-3">
            {[
              "Strict separation between business workspaces",
              "Exact rupee-and-paisa accounting calculations",
              "Mandatory human approval before any follow-up action",
              "Complete activity log for invoices, payments, and reviews",
              "Sensitive account credentials stay protected on the server",
              "Verified payment updates prevent duplicate entries",
            ].map((item) => (
              <li
                key={item}
                className="flex items-start gap-2 rounded-md border border-[#E2E8F0] bg-white p-4 text-xs font-medium"
              >
                <CheckCircle2
                  className="mt-0.5 h-4 w-4 shrink-0 text-[#16A34A]"
                  aria-hidden="true"
                />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Early Access / Contact Form */}
      <section id="contact" className="mx-auto max-w-6xl px-6 py-16">
        <div className="grid grid-cols-1 gap-10 lg:grid-cols-2">
          <div>
            <span className="text-xs font-semibold text-[#2563EB] uppercase">Early Access</span>
            <h2 className="mt-2 font-heading text-2xl font-bold text-[#0F172A] sm:text-3xl">
              Request a walkthrough for your finance team
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-[#64748B]">
              Share your current accounting software and monthly invoice volume. Enquiries are
              stored securely inside our backend database for onboarding review.
            </p>
          </div>
          <div className="rounded-lg border border-[#E2E8F0] bg-white p-6 shadow-subtle">
            {submitErr && (
              <div className="mb-4">
                <ErrorBanner message={submitErr} />
              </div>
            )}
            {submitMsg && (
              <div className="mb-4 rounded-md border border-[#BBF7D0] bg-[#F0FDF4] px-4 py-3 text-xs font-medium text-[#166534]">
                {submitMsg}
              </div>
            )}
            <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-3" noValidate>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-name" className="block text-xs font-medium text-[#0F172A]">
                    Name *
                  </label>
                  <input
                    id="c-name"
                    {...form.register("name")}
                    className="mt-1 w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm focus:border-[#2563EB] focus:outline-none"
                  />
                  {form.formState.errors.name && (
                    <p className="mt-1 text-[11px] text-[#DC2626]">
                      {form.formState.errors.name.message}
                    </p>
                  )}
                </div>
                <div>
                  <label htmlFor="c-biz" className="block text-xs font-medium text-[#0F172A]">
                    Business Name *
                  </label>
                  <input
                    id="c-biz"
                    {...form.register("business_name")}
                    className="mt-1 w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm focus:border-[#2563EB] focus:outline-none"
                  />
                  {form.formState.errors.business_name && (
                    <p className="mt-1 text-[11px] text-[#DC2626]">
                      {form.formState.errors.business_name.message}
                    </p>
                  )}
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="c-email" className="block text-xs font-medium text-[#0F172A]">
                    Work Email *
                  </label>
                  <input
                    id="c-email"
                    type="email"
                    {...form.register("work_email")}
                    className="mt-1 w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm focus:border-[#2563EB] focus:outline-none"
                  />
                  {form.formState.errors.work_email && (
                    <p className="mt-1 text-[11px] text-[#DC2626]">
                      {form.formState.errors.work_email.message}
                    </p>
                  )}
                </div>
                <div>
                  <label htmlFor="c-phone" className="block text-xs font-medium text-[#0F172A]">
                    Phone
                  </label>
                  <input
                    id="c-phone"
                    {...form.register("phone")}
                    className="mt-1 w-full rounded-md border border-[#E2E8F0] px-3 py-2 text-sm focus:border-[#2563EB] focus:outline-none"
                  />
                </div>
              </div>
              <div>
                <label htmlFor="c-msg" className="block text-xs font-medium text-[#0F172A]">
                  Message *
                </label>
                <textarea
                  id="c-msg"
                  rows={3}
                  {...form.register("message")}
                  className="mt-1 w-full rounded-md border border-[#E2E8F0] p-2.5 text-sm focus:border-[#2563EB] focus:outline-none"
                />
                {form.formState.errors.message && (
                  <p className="mt-1 text-[11px] text-[#DC2626]">
                    {form.formState.errors.message.message}
                  </p>
                )}
              </div>
              <label className="flex items-start gap-2 text-[11px] text-[#475569]">
                <input
                  type="checkbox"
                  {...form.register("consent_given")}
                  className="mt-0.5 rounded border-[#CBD5E1] text-[#2563EB]"
                />
                <span>I consent to CollectIQ storing this enquiry for product follow-up.</span>
              </label>
              {form.formState.errors.consent_given && (
                <p className="text-[11px] text-[#DC2626]">
                  {form.formState.errors.consent_given.message}
                </p>
              )}
              <button
                type="submit"
                disabled={form.formState.isSubmitting}
                className="w-full rounded-md bg-[#2563EB] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-60"
              >
                {form.formState.isSubmitting ? "Submitting…" : "Request Early Access"}
              </button>
            </form>
          </div>
        </div>
      </section>

      <footer className="border-t border-[#E2E8F0] bg-[#F8FAFC] py-8 text-xs text-[#64748B]">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6">
          <p>© {new Date().getFullYear()} CollectIQ — Don&apos;t Chase Payments. Predict Them.</p>
          <nav aria-label="Footer navigation" className="flex items-center gap-5">
            <Link to="/privacy" className="hover:text-[#2563EB]">
              Privacy
            </Link>
            <Link to="/terms" className="hover:text-[#2563EB]">
              Terms
            </Link>
            <Link to="/login" className="hover:text-[#2563EB]">
              Sign in
            </Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
