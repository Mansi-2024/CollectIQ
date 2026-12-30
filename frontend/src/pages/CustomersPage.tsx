import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Users } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { z } from "zod";
import { Drawer, Modal } from "@/components/ui/Overlay";
import {
  Button,
  Field,
  Input,
  Pagination,
  SearchInput,
  TableShell,
  Tabs,
  ToastBanner,
} from "@/components/ui/Primitives";
import { SectionSubNav } from "@/components/ui/SectionSubNav";
import { CUSTOMERS_SUBNAV } from "@/components/ui/sectionSubNavConfig";
import { EmptyState, ErrorBanner, SkeletonTable, StatusBadge } from "@/components/ui/States";
import { useAuth } from "@/features/auth/AuthContext";
import { WorkspaceLayout } from "@/layouts/WorkspaceLayout";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR, formatShortDate } from "@/utils/format";

const customerSchema = z.object({
  display_name: z.string().min(2, "Customer name is required."),
  gstin: z
    .string()
    .trim()
    .optional()
    .refine(
      (val) => !val || /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$/i.test(val),
      "Enter a valid 15-character GSTIN.",
    ),
  email: z.string().email("Invalid email").optional().or(z.literal("")),
  phone_e164: z.string().optional(),
  credit_terms_days: z.number().int().min(0).max(365),
  credit_limit: z.string().optional(),
});

type CustomerFormValues = z.infer<typeof customerSchema>;

interface CustomerProfile {
  customer_id: string;
  customer_name: string;
  credit_terms_days: number;
  outstanding_balance: string;
  total_invoices: number;
  settled_invoices: number;
  avg_days_to_pay: number | null;
  median_days_to_pay: number | null;
  avg_delay_days: number | null;
  on_time_rate: number | null;
  partial_payment_rate: number | null;
  trend_status: string;
  drift_explanation: string | null;
  settled_history: Array<{
    invoice_number: string;
    delay_days: number;
    days_to_pay: number;
    settlement_date: string;
  }>;
}

interface PromiseListItem {
  id: string;
  customer_id: string;
  invoice_number: string | null;
  promised_amount: string | null;
  expected_payment_date: string | null;
  status: string;
}

interface DisputeListItem {
  id: string;
  customer_id: string;
  invoice_number: string | null;
  category: string;
  disputed_amount: string | null;
  status: string;
}

interface ConvThread {
  id: string;
  title: string;
  channel: string;
  customer_id: string | null;
  created_at: string;
  messages: Array<{ id: string; raw_text: string; ai_analysis_status: string }>;
}

const PAGE_SIZE = 25;

export function CustomersPage() {
  const { canWrite } = useAuth();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const [search, setSearch] = useState("");
  const [filterMode, setFilterMode] = useState<"all" | "overdue" | "outstanding">("all");
  const [offset, setOffset] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(() => searchParams.get("customer"));
  const [drawerTab, setDrawerTab] = useState<"overview" | "invoices" | "ops" | "interactions">(
    "overview",
  );
  const [feedback, setFeedback] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    const paramId = searchParams.get("customer");
    if (paramId) setSelectedId(paramId);
  }, [searchParams]);

  const customersQuery = useQuery({
    queryKey: ["customers", search, offset],
    queryFn: () => {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
      if (search.trim()) params.set("search", search.trim());
      return apiRequest<PaginatedResponse<CustomerItem>>(`/api/v1/customers?${params.toString()}`);
    },
  });

  const selectedCustomerQuery = useQuery({
    queryKey: ["customer-detail", selectedId],
    queryFn: () => apiRequest<CustomerItem>(`/api/v1/customers/${selectedId}`),
    enabled: Boolean(selectedId),
  });

  const profileQuery = useQuery({
    queryKey: ["customer-profile", selectedId],
    queryFn: () => apiRequest<CustomerProfile>(`/api/v1/customers/${selectedId}/profile`),
    enabled: Boolean(selectedId),
  });

  const custInvoicesQuery = useQuery({
    queryKey: ["customer-invoices", selectedId],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?customer_id=${selectedId}&limit=50`,
      ),
    enabled: Boolean(selectedId) && drawerTab === "invoices",
  });

  const promisesQuery = useQuery({
    queryKey: ["promises"],
    queryFn: () => apiRequest<{ items: PromiseListItem[] }>("/api/v1/promises"),
    enabled: Boolean(selectedId) && drawerTab === "ops",
  });

  const disputesQuery = useQuery({
    queryKey: ["disputes"],
    queryFn: () => apiRequest<{ items: DisputeListItem[] }>("/api/v1/disputes?limit=100"),
    enabled: Boolean(selectedId) && drawerTab === "ops",
  });

  const convsQuery = useQuery({
    queryKey: ["agentiq-conversations"],
    queryFn: () => apiRequest<ConvThread[]>("/api/v1/agentiq/conversations"),
    enabled: Boolean(selectedId) && drawerTab === "interactions",
  });

  const form = useForm<CustomerFormValues>({
    resolver: zodResolver(customerSchema),
    defaultValues: {
      display_name: "",
      gstin: "",
      email: "",
      phone_e164: "",
      credit_terms_days: 30,
      credit_limit: "",
    },
  });

  const createMutation = useMutation({
    mutationFn: (values: CustomerFormValues) =>
      apiRequest<CustomerItem>("/api/v1/customers", {
        method: "POST",
        body: JSON.stringify({
          display_name: values.display_name,
          gstin: values.gstin?.trim() ? values.gstin.trim().toUpperCase() : undefined,
          email: values.email?.trim() ? values.email.trim() : undefined,
          phone_e164: values.phone_e164?.trim() ? values.phone_e164.trim() : undefined,
          credit_terms_days: values.credit_terms_days,
          credit_limit: values.credit_limit?.trim() ? values.credit_limit.trim() : undefined,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["customers"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setShowCreate(false);
      setFormError(null);
      form.reset();
      setFeedback("Customer created successfully.");
    },
    onError: (err) => {
      setFormError(err instanceof Error ? err.message : "Failed to create customer.");
    },
  });

  const allItems = customersQuery.data?.items ?? [];
  const total = customersQuery.data?.pagination?.total ?? allItems.length;
  const items = allItems.filter((c) => {
    if (filterMode === "overdue") return Number(c.overdue_balance) > 0;
    if (filterMode === "outstanding") return Number(c.outstanding_balance) > 0;
    return true;
  });

  const selectedCustomer =
    selectedCustomerQuery.data ?? allItems.find((c) => c.id === selectedId) ?? null;

  function openCustomer(id: string) {
    setSelectedId(id);
    setDrawerTab("overview");
  }

  function closeDrawer() {
    setSelectedId(null);
    if (searchParams.has("customer")) {
      const next = new URLSearchParams(searchParams);
      next.delete("customer");
      setSearchParams(next, { replace: true });
    }
  }

  return (
    <WorkspaceLayout
      title="Customers"
      subtitle="Customer directory, payment terms, balances due, and payment history"
      breadcrumbs={[{ label: "Home", to: "/" }, { label: "Customers" }]}
      actions={
        canWrite && (
          <Button
            variant="primary"
            size="md"
            onClick={() => {
              setShowCreate(true);
              setFormError(null);
            }}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Add Customer
          </Button>
        )
      }
    >
      <div className="space-y-4">
        <SectionSubNav ariaLabel="Customers sections" items={CUSTOMERS_SUBNAV} />
        {feedback && <ToastBanner message={feedback} onDismiss={() => setFeedback(null)} />}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <SearchInput
              value={search}
              onChange={(val) => {
                setSearch(val);
                setOffset(0);
              }}
              placeholder="Search by name, GSTIN, or email"
              className="w-full sm:w-72"
            />
            <div className="inline-flex rounded-md border border-[#E2E8F0] bg-white p-0.5 text-xs">
              {(
                [
                  ["all", "All"],
                  ["outstanding", "With Balance"],
                  ["overdue", "Overdue"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setFilterMode(id)}
                  className={`rounded px-2.5 py-1 font-medium transition-colors ${
                    filterMode === id
                      ? "bg-[#EFF6FF] text-[#2563EB]"
                      : "text-[#64748B] hover:text-[#0F172A]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <span className="tabular-nums text-xs text-[#64748B]">{total} total buyers</span>
        </div>

        {customersQuery.isLoading && <SkeletonTable rows={6} cols={6} />}
        {customersQuery.isError && (
          <ErrorBanner
            message={
              customersQuery.error instanceof Error
                ? customersQuery.error.message
                : "Could not load customers."
            }
            onRetry={() => customersQuery.refetch()}
          />
        )}

        {!customersQuery.isLoading && !customersQuery.isError && items.length === 0 && (
          <EmptyState
            icon={<Users className="h-5 w-5" aria-hidden="true" />}
            title="No customers match"
            description="Add a B2B buyer manually or import a Tally/Zoho invoice export to auto-create customer records."
          />
        )}

        {items.length > 0 && (
          <TableShell
            footer={
              <Pagination total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />
            }
          >
            <table className="w-full min-w-[740px] text-left text-xs">
              <thead className="bg-[#F8FAFC] font-medium text-[#64748B]">
                <tr>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">GSTIN</th>
                  <th className="px-4 py-3 text-right">Terms</th>
                  <th className="px-4 py-3 text-right">Open Bills</th>
                  <th className="px-4 py-3 text-right">Outstanding</th>
                  <th className="px-4 py-3 text-right">Overdue</th>
                  <th className="px-4 py-3 text-right">Profile</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {items.map((c) => (
                  <tr key={c.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => openCustomer(c.id)}
                        className="text-left font-semibold text-[#0F172A] hover:text-[#2563EB] focus-visible:underline focus-visible:outline-none"
                      >
                        {c.display_name}
                      </button>
                      {c.email && <p className="text-[11px] text-[#64748B]">{c.email}</p>}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-[#64748B]">
                      {c.gstin ?? "—"}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#475569]">
                      {c.credit_terms_days}d
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right text-[#0F172A]">
                      {c.open_invoices_count}
                    </td>
                    <td className="tabular-nums px-4 py-3 text-right font-semibold text-[#0F172A]">
                      {formatINR(c.outstanding_balance)}
                    </td>
                    <td
                      className={`tabular-nums px-4 py-3 text-right font-semibold ${
                        Number(c.overdue_balance) > 0 ? "text-[#DC2626]" : "text-[#94A3B8]"
                      }`}
                    >
                      {formatINR(c.overdue_balance)}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Button variant="ghost" size="sm" onClick={() => openCustomer(c.id)}>
                        View 360°
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableShell>
        )}
      </div>

      {/* Customer 360° Drawer */}
      <Drawer
        open={Boolean(selectedId)}
        onClose={closeDrawer}
        title={selectedCustomer?.display_name ?? "Customer Profile"}
        subtitle={
          selectedCustomer
            ? `${selectedCustomer.gstin ?? "No GSTIN"} · ${selectedCustomer.email ?? "No email"} · Net ${selectedCustomer.credit_terms_days} days`
            : "Loading customer details…"
        }
        actions={
          selectedCustomer && (
            <div className="flex items-center gap-2">
              <Link
                to={`/check-before-selling?customer=${selectedCustomer.id}`}
                className="rounded-md bg-[#2563EB] px-2.5 py-1.5 text-xs font-medium text-white hover:bg-[#1D4ED8]"
              >
                Check order
              </Link>
              <Link
                to={`/invoices?customer=${selectedCustomer.id}`}
                className="rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F8FAFC]"
              >
                Open Invoices
              </Link>
            </div>
          )
        }
      >
        {selectedCustomer && (
          <div className="space-y-5">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Outstanding</p>
                <p className="tabular-nums mt-1 text-sm font-bold text-[#0F172A]">
                  {formatINR(selectedCustomer.outstanding_balance)}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Overdue</p>
                <p
                  className={`tabular-nums mt-1 text-sm font-bold ${
                    Number(selectedCustomer.overdue_balance) > 0
                      ? "text-[#DC2626]"
                      : "text-[#0F172A]"
                  }`}
                >
                  {formatINR(selectedCustomer.overdue_balance)}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Open Bills</p>
                <p className="tabular-nums mt-1 text-sm font-bold text-[#0F172A]">
                  {selectedCustomer.open_invoices_count}
                </p>
              </div>
              <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3">
                <p className="text-[11px] text-[#64748B]">Credit Limit</p>
                <p className="tabular-nums mt-1 text-sm font-bold text-[#0F172A]">
                  {selectedCustomer.credit_limit ? formatINR(selectedCustomer.credit_limit) : "—"}
                </p>
              </div>
            </div>

            <Tabs
              ariaLabel="Customer detail views"
              value={drawerTab}
              onChange={setDrawerTab}
              tabs={[
                { id: "overview", label: "Behaviour" },
                { id: "invoices", label: "Invoices" },
                { id: "ops", label: "Promises & Disputes" },
                { id: "interactions", label: "Interactions" },
              ]}
            />

            {drawerTab === "overview" && (
              <div className="space-y-4">
                {profileQuery.isLoading && (
                  <div className="h-32 animate-pulse rounded-md bg-[#F8FAFC]" />
                )}
                {profileQuery.isError && (
                  <ErrorBanner message="Could not load payment behaviour profile." />
                )}
                {profileQuery.data && (
                  <>
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="text-[#64748B]">
                        Settled invoices:{" "}
                        <strong className="tabular-nums text-[#0F172A]">
                          {profileQuery.data.settled_invoices} / {profileQuery.data.total_invoices}
                        </strong>
                      </span>
                      <StatusBadge status={profileQuery.data.trend_status} />
                    </div>
                    <dl className="grid grid-cols-3 gap-3 text-xs">
                      <div className="rounded border border-[#E2E8F0] p-3">
                        <dt className="text-[#64748B]">Avg Days to Pay</dt>
                        <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                          {profileQuery.data.avg_days_to_pay !== null
                            ? `${profileQuery.data.avg_days_to_pay}d`
                            : "—"}
                        </dd>
                      </div>
                      <div className="rounded border border-[#E2E8F0] p-3">
                        <dt className="text-[#64748B]">On-Time Rate</dt>
                        <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                          {profileQuery.data.on_time_rate !== null
                            ? `${Math.round(profileQuery.data.on_time_rate * 100)}%`
                            : "—"}
                        </dd>
                      </div>
                      <div className="rounded border border-[#E2E8F0] p-3">
                        <dt className="text-[#64748B]">Avg Delay</dt>
                        <dd className="tabular-nums mt-1 font-semibold text-[#0F172A]">
                          {profileQuery.data.avg_delay_days !== null
                            ? `${profileQuery.data.avg_delay_days}d`
                            : "—"}
                        </dd>
                      </div>
                    </dl>
                    {profileQuery.data.drift_explanation && (
                      <p className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3.5 py-2.5 text-xs text-[#475569]">
                        {profileQuery.data.drift_explanation}
                      </p>
                    )}
                    {profileQuery.data.settled_history.length > 0 && (
                      <div className="h-48 w-full">
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={profileQuery.data.settled_history}>
                            <CartesianGrid
                              strokeDasharray="3 3"
                              stroke="#E2E8F0"
                              vertical={false}
                            />
                            <XAxis
                              dataKey="invoice_number"
                              tick={{ fontSize: 10, fill: "#64748B" }}
                            />
                            <YAxis tick={{ fontSize: 10, fill: "#64748B" }} />
                            <Tooltip />
                            <Bar
                              dataKey="delay_days"
                              name="Delay vs Due (days)"
                              fill="#2563EB"
                              radius={[3, 3, 0, 0]}
                            />
                          </BarChart>
                        </ResponsiveContainer>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {drawerTab === "invoices" && (
              <div className="space-y-2">
                {custInvoicesQuery.isLoading && <SkeletonTable rows={3} cols={4} />}
                {!custInvoicesQuery.isLoading &&
                  (custInvoicesQuery.data?.items ?? []).length === 0 && (
                    <p className="py-6 text-center text-xs text-[#64748B]">
                      No invoices recorded for this customer.
                    </p>
                  )}
                {(custInvoicesQuery.data?.items ?? []).map((inv) => (
                  <div
                    key={inv.id}
                    className="flex items-center justify-between gap-3 rounded-md border border-[#E2E8F0] px-3.5 py-2.5 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-[#0F172A]">{inv.invoice_number}</p>
                      <p className="text-[11px] text-[#64748B]">
                        Due {formatShortDate(inv.due_date)}
                      </p>
                    </div>
                    <div className="flex items-center gap-3">
                      <StatusBadge status={inv.effective_status || inv.status} />
                      <span className="tabular-nums font-semibold text-[#0F172A]">
                        {formatINR(inv.outstanding_amount)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {drawerTab === "ops" && (
              <div className="space-y-4 text-xs">
                <div>
                  <h3 className="mb-2 font-semibold text-[#0F172A]">Promises</h3>
                  {(promisesQuery.data?.items ?? []).filter((p) => p.customer_id === selectedId)
                    .length === 0 ? (
                    <p className="text-[#64748B]">No promises logged for this buyer.</p>
                  ) : (
                    <div className="space-y-2">
                      {(promisesQuery.data?.items ?? [])
                        .filter((p) => p.customer_id === selectedId)
                        .map((p) => (
                          <div
                            key={p.id}
                            className="flex items-center justify-between rounded-md border border-[#E2E8F0] px-3 py-2"
                          >
                            <span>
                              {p.invoice_number ?? "General"} ·{" "}
                              {p.promised_amount ? formatINR(p.promised_amount) : "Amount unclear"}
                            </span>
                            <StatusBadge status={p.status} />
                          </div>
                        ))}
                    </div>
                  )}
                </div>
                <div>
                  <h3 className="mb-2 font-semibold text-[#0F172A]">Disputes</h3>
                  {(disputesQuery.data?.items ?? []).filter((d) => d.customer_id === selectedId)
                    .length === 0 ? (
                    <p className="text-[#64748B]">No disputes logged for this buyer.</p>
                  ) : (
                    <div className="space-y-2">
                      {(disputesQuery.data?.items ?? [])
                        .filter((d) => d.customer_id === selectedId)
                        .map((d) => (
                          <div
                            key={d.id}
                            className="flex items-center justify-between rounded-md border border-[#E2E8F0] px-3 py-2"
                          >
                            <span className="capitalize">
                              {d.category.replace(/_/g, " ")} ({d.invoice_number ?? "Unlinked"})
                            </span>
                            <StatusBadge status={d.status} />
                          </div>
                        ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {drawerTab === "interactions" && (
              <div className="space-y-2 text-xs">
                {(convsQuery.data ?? []).filter((c) => c.customer_id === selectedId).length ===
                0 ? (
                  <p className="py-6 text-center text-[#64748B]">
                    No conversations linked to this buyer yet.
                  </p>
                ) : (
                  (convsQuery.data ?? [])
                    .filter((c) => c.customer_id === selectedId)
                    .map((c) => (
                      <div key={c.id} className="rounded-md border border-[#E2E8F0] p-3">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-[#0F172A]">{c.title}</span>
                          <span className="text-[10px] text-[#64748B] uppercase">{c.channel}</span>
                        </div>
                        <p className="mt-1 text-[#475569]">{c.messages[0]?.raw_text ?? "—"}</p>
                      </div>
                    ))
                )}
                <div className="pt-2">
                  <Link to="/agentiq" className="font-medium text-[#2563EB] hover:underline">
                    Open customer messages →
                  </Link>
                </div>
              </div>
            )}
          </div>
        )}
      </Drawer>

      {/* Add Customer Modal */}
      <Modal
        open={showCreate}
        onClose={() => setShowCreate(false)}
        title="Add Customer"
        subtitle="Create a B2B buyer record scoped to your organization."
        maxWidth="max-w-md"
      >
        {formError && (
          <div className="mb-4">
            <ErrorBanner message={formError} />
          </div>
        )}
        <form
          onSubmit={form.handleSubmit((v) => createMutation.mutate(v))}
          className="space-y-3"
          noValidate
        >
          <Field
            label="Display Name"
            htmlFor="cust-name"
            required
            error={form.formState.errors.display_name?.message}
          >
            <Input
              id="cust-name"
              {...form.register("display_name")}
              placeholder="Mehta Precision"
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="GSTIN" htmlFor="cust-gstin" error={form.formState.errors.gstin?.message}>
              <Input
                id="cust-gstin"
                {...form.register("gstin")}
                maxLength={15}
                className="uppercase"
                placeholder="27AABCU9603R1ZM"
              />
            </Field>
            <Field label="Credit Terms (Days)" htmlFor="cust-terms">
              <Input
                id="cust-terms"
                type="number"
                {...form.register("credit_terms_days", { valueAsNumber: true })}
              />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Email" htmlFor="cust-email" error={form.formState.errors.email?.message}>
              <Input id="cust-email" type="email" {...form.register("email")} />
            </Field>
            <Field label="Credit Limit (INR)" htmlFor="cust-limit">
              <Input
                id="cust-limit"
                type="text"
                {...form.register("credit_limit")}
                placeholder="500000.00"
              />
            </Field>
          </div>
          <div className="flex justify-end gap-2 pt-3">
            <Button variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button variant="primary" size="md" type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Saving…" : "Save Customer"}
            </Button>
          </div>
        </form>
      </Modal>
    </WorkspaceLayout>
  );
}
