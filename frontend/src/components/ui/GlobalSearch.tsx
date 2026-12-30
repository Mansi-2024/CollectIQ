import { useQuery } from "@tanstack/react-query";
import { ArrowRight, FileText, Search, Users, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiRequest } from "@/services/api";
import type { CustomerItem, InvoiceItem, PaginatedResponse } from "@/types/api";
import { formatINR } from "@/utils/format";

const QUICK_ROUTES = [
  { to: "/", label: "Home", group: "Overview" },
  { to: "/invoices", label: "All invoices", group: "Invoices" },
  { to: "/predictiq", label: "Payment risk", group: "Invoices" },
  { to: "/imports", label: "Import data", group: "Invoices" },
  { to: "/customers", label: "Customer list", group: "Customers" },
  { to: "/customeriq", label: "Payment behaviour", group: "Customers" },
  { to: "/collections", label: "Today's tasks", group: "Follow-ups" },
  { to: "/agentiq", label: "Customer messages", group: "Follow-ups" },
  { to: "/promises", label: "Payment promises", group: "Follow-ups" },
  { to: "/disputes", label: "Payment issues", group: "Follow-ups" },
  { to: "/approvals", label: "Needs approval", group: "Follow-ups" },
  { to: "/payments", label: "Received payments", group: "Payments" },
  { to: "/recoveriq", label: "Payment links", group: "Payments" },
  { to: "/reconciliation", label: "Match bank payments", group: "Payments" },
  { to: "/cashiq", label: "Cash flow", group: "Cash Flow" },
  { to: "/reports", label: "Ageing & reports", group: "Reports" },
  { to: "/msme-protection", label: "Payment rights", group: "Reports" },
  { to: "/audit-logs", label: "Activity log", group: "Reports" },
  { to: "/settings", label: "Settings", group: "Account" },
  { to: "/help", label: "Help & guides", group: "Account" },
];

export function GlobalSearch({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const trimmed = query.trim();

  useEffect(() => {
    if (!open) {
      setQuery("");
      return;
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const customersQuery = useQuery({
    queryKey: ["global-search-customers", trimmed],
    queryFn: () =>
      apiRequest<PaginatedResponse<CustomerItem>>(
        `/api/v1/customers?limit=5&search=${encodeURIComponent(trimmed)}`,
      ),
    enabled: open && trimmed.length >= 2,
  });

  const invoicesQuery = useQuery({
    queryKey: ["global-search-invoices", trimmed],
    queryFn: () =>
      apiRequest<PaginatedResponse<InvoiceItem>>(
        `/api/v1/invoices?limit=5&search=${encodeURIComponent(trimmed)}`,
      ),
    enabled: open && trimmed.length >= 2,
  });

  if (!open) return null;

  const matchedRoutes = trimmed
    ? QUICK_ROUTES.filter(
        (r) =>
          r.label.toLowerCase().includes(trimmed.toLowerCase()) ||
          r.group.toLowerCase().includes(trimmed.toLowerCase()),
      )
    : QUICK_ROUTES.slice(0, 8);

  const customers = Array.isArray(customersQuery.data?.items) ? customersQuery.data.items : [];
  const invoices = Array.isArray(invoicesQuery.data?.items) ? invoicesQuery.data.items : [];

  function go(path: string) {
    navigate(path);
    onClose();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-[#0F172A]/45 px-4 pt-20"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Quick search"
        className="w-full max-w-xl overflow-hidden rounded-lg border border-[#E2E8F0] bg-white shadow-overlay"
      >
        <div className="flex items-center gap-2.5 border-b border-[#E2E8F0] px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-[#64748B]" aria-hidden="true" />
          <input
            autoFocus
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search customers, invoices, or jump to a page…"
            className="w-full text-sm text-[#0F172A] placeholder-[#94A3B8] focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search"
            className="rounded p-1 text-[#64748B] hover:bg-[#F1F5F9]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2 text-xs">
          {trimmed.length >= 2 && customers.length > 0 && (
            <div className="mb-2">
              <p className="px-2.5 py-1.5 text-[10px] font-semibold tracking-wider text-[#94A3B8] uppercase">
                Customers
              </p>
              {customers.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => go(`/customers?customer=${encodeURIComponent(c.id)}`)}
                  className="flex w-full items-center justify-between gap-3 rounded-md px-2.5 py-2 text-left hover:bg-[#EFF6FF]"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Users className="h-3.5 w-3.5 shrink-0 text-[#2563EB]" aria-hidden="true" />
                    <span className="truncate font-medium text-[#0F172A]">{c.display_name}</span>
                  </span>
                  <span className="tabular-nums shrink-0 text-[#64748B]">
                    {formatINR(c.outstanding_balance)}
                  </span>
                </button>
              ))}
            </div>
          )}

          {trimmed.length >= 2 && invoices.length > 0 && (
            <div className="mb-2">
              <p className="px-2.5 py-1.5 text-[10px] font-semibold tracking-wider text-[#94A3B8] uppercase">
                Invoices
              </p>
              {invoices.map((inv) => (
                <button
                  key={inv.id}
                  type="button"
                  onClick={() => go(`/invoices?invoice=${encodeURIComponent(inv.id)}`)}
                  className="flex w-full items-center justify-between gap-3 rounded-md px-2.5 py-2 text-left hover:bg-[#EFF6FF]"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-[#2563EB]" aria-hidden="true" />
                    <span className="truncate font-medium text-[#0F172A]">
                      {inv.invoice_number}
                    </span>
                    <span className="truncate text-[#64748B]">{inv.customer_name}</span>
                  </span>
                  <span className="tabular-nums shrink-0 text-[#0F172A]">
                    {formatINR(inv.outstanding_amount)}
                  </span>
                </button>
              ))}
            </div>
          )}

          {matchedRoutes.length > 0 && (
            <div>
              <p className="px-2.5 py-1.5 text-[10px] font-semibold tracking-wider text-[#94A3B8] uppercase">
                Navigation
              </p>
              {matchedRoutes.map((route) => (
                <button
                  key={route.to}
                  type="button"
                  onClick={() => go(route.to)}
                  className="flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left hover:bg-[#EFF6FF]"
                >
                  <span className="font-medium text-[#0F172A]">{route.label}</span>
                  <span className="inline-flex items-center gap-1 text-[11px] text-[#64748B]">
                    {route.group}
                    <ArrowRight className="h-3 w-3" aria-hidden="true" />
                  </span>
                </button>
              ))}
            </div>
          )}

          {trimmed.length >= 2 &&
            !customersQuery.isFetching &&
            !invoicesQuery.isFetching &&
            customers.length === 0 &&
            invoices.length === 0 &&
            matchedRoutes.length === 0 && (
              <p className="px-3 py-6 text-center text-[#64748B]">
                No matching customers, invoices, or pages for &ldquo;{trimmed}&rdquo;.
              </p>
            )}
        </div>
      </div>
    </div>
  );
}
