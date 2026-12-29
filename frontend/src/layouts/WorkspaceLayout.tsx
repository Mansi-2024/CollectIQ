import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertOctagon,
  Bell,
  Bot,
  CheckSquare,
  ChevronDown,
  CreditCard,
  FileSpreadsheet,
  FileText,
  Handshake,
  History,
  LayoutDashboard,
  Landmark,
  Link2,
  ListChecks,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Scale,
  Search,
  Settings,
  ShieldCheck,
  TrendingUp,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { GlobalSearch } from "@/components/ui/GlobalSearch";
import { useAuth } from "@/features/auth/AuthContext";
import { apiRequest } from "@/services/api";

const NAV_GROUPS = [
  {
    heading: "Workspace",
    items: [
      { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
      { to: "/collections", label: "Action Centre", icon: ListChecks, end: false },
      { to: "/customers", label: "Customers", icon: Users, end: false },
      { to: "/invoices", label: "Invoices", icon: FileText, end: false },
      { to: "/payments", label: "Payments", icon: CreditCard, end: false },
    ],
  },
  {
    heading: "Intelligence",
    items: [
      { to: "/predictiq", label: "PredictIQ", icon: TrendingUp, end: false },
      { to: "/customeriq", label: "CustomerIQ", icon: Activity, end: false },
      { to: "/agentiq", label: "AgentIQ", icon: Bot, end: false },
      { to: "/recoveriq", label: "RecoverIQ", icon: Link2, end: false },
      { to: "/cashiq", label: "CashIQ", icon: Wallet, end: false },
    ],
  },
  {
    heading: "Operations",
    items: [
      { to: "/promises", label: "Promises", icon: Handshake, end: false },
      { to: "/disputes", label: "Disputes", icon: AlertOctagon, end: false },
      { to: "/approvals", label: "Approvals", icon: CheckSquare, end: false },
      { to: "/msme-protection", label: "MSME Protection", icon: Scale, end: false },
      { to: "/reconciliation", label: "Reconciliation", icon: Landmark, end: false },
      { to: "/imports", label: "Data Imports", icon: FileSpreadsheet, end: false },
    ],
  },
  {
    heading: "Administration",
    items: [
      { to: "/settings", label: "Settings", icon: Settings, end: false },
      { to: "/audit-logs", label: "Audit Logs", icon: History, end: false },
    ],
  },
] as const;

const COLLAPSED_KEY = "collectiq_sidebar_collapsed";

interface SummaryCounts {
  pending_approvals_count?: number;
  open_disputes_count?: number;
  overdue_invoices_count?: number;
}

export function WorkspaceLayout({
  title,
  subtitle,
  breadcrumbs,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  breadcrumbs?: Array<{ label: string; to?: string }>;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const { user, organization, role, logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(COLLAPSED_KEY) === "1";
    } catch {
      return false;
    }
  });

  const summaryQuery = useQuery({
    queryKey: ["collections-summary"],
    queryFn: () => apiRequest<SummaryCounts>("/api/v1/collections/summary"),
    staleTime: 30_000,
  });

  const pendingApprovals =
    typeof summaryQuery.data?.pending_approvals_count === "number"
      ? summaryQuery.data.pending_approvals_count
      : 0;

  useEffect(() => {
    try {
      localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0");
    } catch {
      // Ignore storage errors
    }
  }, [collapsed]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
      if (e.key === "Escape") {
        setProfileOpen(false);
        setMobileOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const userInitials = (user?.full_name ?? "U")
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");

  function renderSidebar(isMobile: boolean) {
    const isRail = !isMobile && collapsed;
    return (
      <div className="flex h-full flex-col bg-white">
        <div
          className={`flex items-center border-b border-[#E2E8F0] py-3.5 ${
            isRail ? "justify-center px-2" : "justify-between px-4"
          }`}
        >
          <Link to="/" className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[#2563EB] text-white">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            {!isRail && (
              <div className="min-w-0">
                <span className="block font-heading text-sm font-extrabold tracking-tight text-[#0F172A]">
                  CollectIQ
                </span>
                <span className="block truncate text-[11px] text-[#64748B]">
                  {organization?.name ?? "Workspace"}
                </span>
              </div>
            )}
          </Link>
          {isMobile && (
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="rounded-md p-1 text-[#64748B] hover:bg-[#F1F5F9]"
              aria-label="Close navigation menu"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>

        <nav
          aria-label="Workspace navigation"
          className={`flex-1 space-y-4 overflow-y-auto py-3 ${isRail ? "px-2" : "px-3"}`}
        >
          {NAV_GROUPS.map((group) => (
            <div key={group.heading}>
              {!isRail && (
                <p className="mb-1 px-2.5 text-[10px] font-semibold tracking-wider text-[#94A3B8] uppercase">
                  {group.heading}
                </p>
              )}
              <div className="space-y-0.5">
                {group.items.map(({ to, label, icon: Icon, end }) => (
                  <NavLink
                    key={to}
                    to={to}
                    end={end}
                    title={isRail ? label : undefined}
                    onClick={() => setMobileOpen(false)}
                    className={({ isActive }) =>
                      `flex items-center rounded-md text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                        isRail ? "justify-center p-2" : "justify-between gap-2 px-2.5 py-2"
                      } ${
                        isActive
                          ? "bg-[#EFF6FF] text-[#2563EB]"
                          : "text-[#475569] hover:bg-[#F8FAFC] hover:text-[#0F172A]"
                      }`
                    }
                  >
                    <span className="flex min-w-0 items-center gap-2.5">
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      {!isRail && <span className="truncate">{label}</span>}
                    </span>
                    {!isRail && to === "/approvals" && pendingApprovals > 0 && (
                      <span className="tabular-nums rounded bg-[#EFF6FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#2563EB]">
                        {pendingApprovals}
                      </span>
                    )}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-[#E2E8F0] p-2.5">
          {!isMobile && (
            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              className={`mb-2 flex w-full items-center rounded-md px-2 py-1.5 text-[11px] font-medium text-[#64748B] hover:bg-[#F1F5F9] hover:text-[#0F172A] ${
                isRail ? "justify-center" : "gap-2"
              }`}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4 shrink-0" aria-hidden="true" />
              ) : (
                <>
                  <PanelLeftClose className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>Collapse</span>
                </>
              )}
            </button>
          )}
          {!isRail && (
            <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-2.5 py-2 text-[11px]">
              <p className="truncate font-semibold text-[#0F172A]">{organization?.name}</p>
              <p className="truncate text-[#64748B] capitalize">
                {role ?? "member"} · {organization?.timezone ?? "Asia/Kolkata"}
              </p>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-[#F8FAFC] text-[#111827]">
      <aside
        className={`hidden shrink-0 border-r border-[#E2E8F0] transition-[width] duration-150 lg:sticky lg:top-0 lg:block lg:h-screen ${
          collapsed ? "w-16" : "w-60"
        }`}
      >
        {renderSidebar(false)}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 bg-[#0F172A]/45"
            aria-hidden="true"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-50 w-64 max-w-[82vw] border-r border-[#E2E8F0]">
            {renderSidebar(true)}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Global Top Bar */}
        <header className="sticky top-0 z-20 border-b border-[#E2E8F0] bg-white">
          <div className="flex h-14 items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                className="rounded-md border border-[#E2E8F0] p-1.5 text-[#0F172A] hover:bg-[#F8FAFC] lg:hidden"
                aria-label="Open navigation menu"
              >
                <Menu className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => setSearchOpen(true)}
                className="flex min-w-0 items-center gap-2 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs text-[#64748B] transition-colors hover:border-[#CBD5E1] hover:text-[#0F172A] sm:w-64"
                aria-label="Open quick search"
              >
                <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">Search invoices, buyers…</span>
                <kbd className="ml-auto hidden rounded border border-[#E2E8F0] bg-white px-1.5 py-0.5 font-mono text-[10px] text-[#64748B] sm:inline">
                  Ctrl K
                </kbd>
              </button>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <Link
                to="/approvals"
                className="relative inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1.5 text-xs font-medium text-[#475569] hover:border-[#CBD5E1] hover:text-[#0F172A] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
                aria-label={`Pending approvals: ${pendingApprovals}`}
              >
                <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Approvals</span>
                {pendingApprovals > 0 && (
                  <span className="tabular-nums rounded bg-[#2563EB] px-1.5 py-0.5 text-[10px] font-semibold text-white">
                    {pendingApprovals}
                  </span>
                )}
              </Link>

              <div className="relative">
                <button
                  type="button"
                  onClick={() => setProfileOpen((p) => !p)}
                  aria-expanded={profileOpen}
                  aria-haspopup="menu"
                  className="inline-flex items-center gap-2 rounded-md border border-[#E2E8F0] bg-white px-2 py-1 text-xs hover:bg-[#F8FAFC] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
                >
                  <span className="flex h-6 w-6 items-center justify-center rounded bg-[#0F172A] text-[10px] font-semibold text-white">
                    {userInitials || "U"}
                  </span>
                  <span className="hidden max-w-[120px] truncate font-medium text-[#0F172A] md:inline">
                    {user?.full_name}
                  </span>
                  <ChevronDown className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                </button>
                {profileOpen && (
                  <div
                    role="menu"
                    className="absolute right-0 mt-1.5 w-56 rounded-lg border border-[#E2E8F0] bg-white p-1.5 shadow-overlay"
                  >
                    <div className="border-b border-[#E2E8F0] px-2.5 py-2 text-xs">
                      <p className="truncate font-semibold text-[#0F172A]">{user?.full_name}</p>
                      <p className="truncate text-[11px] text-[#64748B]">{user?.email}</p>
                      <p className="mt-0.5 text-[10px] font-medium text-[#2563EB] capitalize">
                        {role ?? "member"} · {organization?.default_currency ?? "INR"}
                      </p>
                    </div>
                    <Link
                      role="menuitem"
                      to="/settings"
                      onClick={() => setProfileOpen(false)}
                      className="mt-1 flex items-center gap-2 rounded-md px-2.5 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F1F5F9]"
                    >
                      <Settings className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                      Settings & Integrations
                    </Link>
                    <button
                      role="menuitem"
                      type="button"
                      onClick={() => {
                        setProfileOpen(false);
                        logout();
                      }}
                      className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-xs font-medium text-[#DC2626] hover:bg-[#FEF2F2]"
                    >
                      <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
                      Sign out
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>

          {/* Page Title Band */}
          <div className="border-t border-[#F1F5F9] px-4 py-3.5 sm:px-6 lg:px-8">
            {breadcrumbs && breadcrumbs.length > 0 && (
              <nav
                aria-label="Breadcrumb"
                className="mb-1 flex items-center gap-1.5 text-[11px] text-[#64748B]"
              >
                {breadcrumbs.map((bc, idx) => (
                  <span key={`${bc.label}-${idx}`} className="inline-flex items-center gap-1.5">
                    {idx > 0 && <span aria-hidden="true">/</span>}
                    {bc.to ? (
                      <Link to={bc.to} className="hover:text-[#2563EB]">
                        {bc.label}
                      </Link>
                    ) : (
                      <span className="font-medium text-[#0F172A]">{bc.label}</span>
                    )}
                  </span>
                ))}
              </nav>
            )}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <h1 className="font-heading text-lg font-bold tracking-tight text-[#0F172A] sm:text-xl">
                  {title}
                </h1>
                {subtitle && <p className="mt-0.5 text-xs text-[#64748B]">{subtitle}</p>}
              </div>
              {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>

      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
    </div>
  );
}
