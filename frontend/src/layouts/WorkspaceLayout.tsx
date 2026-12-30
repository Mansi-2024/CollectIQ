import { useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  Bell,
  ChevronDown,
  CreditCard,
  FileText,
  HelpCircle,
  Home,
  LogOut,
  Menu,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings,
  ShieldCheck,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { GlobalSearch } from "@/components/ui/GlobalSearch";
import { useAuth } from "@/features/auth/AuthContext";
import { AskCollectIQWidget } from "@/features/assistant/AskCollectIQWidget";
import { DemoWorkspaceBanner } from "@/features/demo/DemoWorkspaceControls";
import { apiRequest } from "@/services/api";

const PRIMARY_NAV = [
  { to: "/", label: "Home", icon: Home, match: ["/"] },
  {
    to: "/invoices",
    label: "Invoices",
    icon: FileText,
    match: ["/invoices", "/predictiq", "/imports"],
  },
  {
    to: "/customers",
    label: "Customers",
    icon: Users,
    match: ["/customers", "/customeriq", "/check-before-selling"],
  },
  {
    to: "/collections",
    label: "Follow-ups",
    icon: MessageSquare,
    match: ["/collections", "/agentiq", "/promises", "/disputes", "/approvals"],
  },
  {
    to: "/payments",
    label: "Payments",
    icon: CreditCard,
    match: ["/payments", "/recoveriq", "/reconciliation"],
  },
  {
    to: "/cashiq",
    label: "Cash Flow",
    icon: Wallet,
    match: ["/cashiq"],
  },
  {
    to: "/reports",
    label: "Reports",
    icon: BarChart3,
    match: ["/reports", "/msme-protection", "/audit-logs"],
  },
] as const;

const BOTTOM_NAV = [
  { to: "/settings", label: "Settings", icon: Settings, match: ["/settings"] },
  { to: "/help", label: "Help", icon: HelpCircle, match: ["/help"] },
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
  const { user, organization, memberships, role, switchOrganization, logout } = useAuth();
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [switchingOrgId, setSwitchingOrgId] = useState<string | null>(null);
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

  function isRouteActive(matches: readonly string[]): boolean {
    if (matches.length === 1 && matches[0] === "/") {
      return location.pathname === "/";
    }
    return matches.some((m) => location.pathname === m || location.pathname.startsWith(`${m}/`));
  }

  function renderNavItems(
    items: ReadonlyArray<{
      to: string;
      label: string;
      icon: typeof Home;
      match: readonly string[];
    }>,
    isRail: boolean,
  ) {
    return items.map(({ to, label, icon: Icon, match }) => {
      const active = isRouteActive(match);
      return (
        <NavLink
          key={to}
          to={to}
          title={isRail ? label : undefined}
          onClick={() => setMobileOpen(false)}
          aria-current={active ? "page" : undefined}
          className={`flex items-center rounded-md border-l-[3px] text-[15px] transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none [@media(min-height:800px)]:text-[16px] ${
            isRail
              ? "h-[44px] justify-center border-l-transparent p-0 [@media(min-height:800px)]:h-[48px]"
              : "h-[44px] justify-between gap-2 px-[16px] [@media(min-height:800px)]:h-[52px]"
          } ${
            active
              ? isRail
                ? "bg-[#EFF6FF] font-semibold text-[#2563EB]"
                : "border-l-[#2563EB] bg-[#EFF6FF] font-semibold text-[#2563EB]"
              : "border-l-transparent font-medium text-[#475569] hover:bg-[#F1F5F9] hover:text-[#0F172A]"
          }`}
        >
          <span className="flex min-w-0 items-center gap-[14px]">
            <Icon
              className="h-[20px] w-[20px] shrink-0 [@media(min-height:800px)]:h-[22px] [@media(min-height:800px)]:w-[22px]"
              aria-hidden="true"
            />
            {!isRail && <span className="truncate leading-none">{label}</span>}
          </span>
          {!isRail && to === "/collections" && pendingApprovals > 0 && (
            <span className="tabular-nums shrink-0 rounded bg-[#DBEAFE] px-1.5 py-0.5 text-[11px] font-semibold text-[#1D4ED8]">
              {pendingApprovals}
            </span>
          )}
        </NavLink>
      );
    });
  }

  function renderSidebar(isMobile: boolean) {
    const isRail = !isMobile && collapsed;
    return (
      <div className="flex h-full flex-col bg-white">
        <div
          className={`flex items-center border-b border-[#E2E8F0] py-3 [@media(min-height:800px)]:py-3.5 ${
            isRail ? "justify-center px-2" : "justify-between px-4"
          }`}
        >
          <Link to="/" className="flex min-w-0 items-center gap-3">
            <div className="flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg bg-[#2563EB] text-white [@media(min-height:800px)]:h-[44px] [@media(min-height:800px)]:w-[44px]">
              <ShieldCheck className="h-[22px] w-[22px]" aria-hidden="true" />
            </div>
            {!isRail && (
              <div className="min-w-0">
                <span className="block font-heading text-[20px] leading-tight font-bold tracking-tight text-[#0F172A]">
                  CollectIQ
                </span>
                <span className="block text-[11px] font-medium text-[#64748B]">
                  Receivables &amp; Cash Flow
                </span>
              </div>
            )}
          </Link>
          {isMobile && (
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="rounded-md p-1.5 text-[#64748B] transition-colors duration-150 hover:bg-[#F1F5F9]"
              aria-label="Close navigation menu"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          )}
        </div>

        <nav
          aria-label="Primary navigation"
          className={`flex flex-1 flex-col gap-[4px] overflow-y-auto py-3 [@media(min-height:800px)]:gap-[6px] [@media(min-height:800px)]:py-4 ${
            isRail ? "px-2" : "px-2.5"
          }`}
        >
          {renderNavItems(PRIMARY_NAV, isRail)}
        </nav>

        <div
          className={`flex flex-col gap-[4px] border-t border-[#E2E8F0] py-2.5 [@media(min-height:800px)]:gap-[6px] [@media(min-height:800px)]:py-3 ${
            isRail ? "px-2" : "px-2.5"
          }`}
        >
          <nav
            aria-label="Account navigation"
            className="flex flex-col gap-[4px] [@media(min-height:800px)]:gap-[6px]"
          >
            {renderNavItems(BOTTOM_NAV, isRail)}
          </nav>

          {!isMobile && (
            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              className={`mt-1 flex h-[40px] w-full items-center rounded-md text-[14px] font-medium text-[#64748B] transition-colors duration-150 hover:bg-[#F1F5F9] hover:text-[#0F172A] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none ${
                isRail ? "justify-center px-2" : "gap-[14px] px-[16px]"
              }`}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-[20px] w-[20px] shrink-0" aria-hidden="true" />
              ) : (
                <>
                  <PanelLeftClose className="h-[20px] w-[20px] shrink-0" aria-hidden="true" />
                  <span>Collapse menu</span>
                </>
              )}
            </button>
          )}

          {!isRail && (
            <div className="mt-1 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-xs">
              <p title={organization?.name} className="truncate font-semibold text-[#0F172A]">
                {organization?.name}
              </p>
              <p className="truncate text-[11px] text-[#64748B] capitalize">
                {organization?.is_demo ? "Demo workspace" : (role ?? "member")} · INR
              </p>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      <aside
        className={`hidden shrink-0 border-r border-[#E2E8F0] transition-[width] duration-150 lg:sticky lg:top-0 lg:block lg:h-screen ${
          collapsed ? "w-[72px]" : "w-[248px]"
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
        <DemoWorkspaceBanner />
        <header className="sticky top-0 z-20 border-b border-[#E2E8F0] bg-white">
          <div className="flex h-14 items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
            <div className="flex min-w-0 items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                className="rounded-md border border-[#E2E8F0] p-1.5 text-[#0F172A] hover:bg-[#F8FAFC] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none lg:hidden"
                aria-label="Open navigation menu"
              >
                <Menu className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => setSearchOpen(true)}
                className="flex min-w-0 items-center gap-2 rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-1.5 text-xs text-[#64748B] transition-colors hover:border-[#CBD5E1] hover:text-[#0F172A] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none sm:w-72 md:w-80"
                aria-label="Search customers and invoices"
              >
                <Search className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">Search customers, invoices…</span>
                <kbd className="ml-auto hidden shrink-0 rounded border border-[#E2E8F0] bg-white px-1.5 py-0.5 font-mono text-[10px] whitespace-nowrap text-[#64748B] sm:inline">
                  Ctrl K
                </kbd>
              </button>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <Link
                to="/approvals"
                className="relative inline-flex items-center gap-1.5 rounded-md border border-[#E2E8F0] bg-white px-2.5 py-1.5 text-xs font-medium text-[#475569] hover:border-[#CBD5E1] hover:text-[#0F172A] focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
                aria-label={`Needs approval: ${pendingApprovals}`}
              >
                <Bell className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="hidden sm:inline">Needs approval</span>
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
                    className="absolute right-0 mt-1.5 w-60 rounded-lg border border-[#E2E8F0] bg-white p-1.5 shadow-overlay"
                  >
                    <div className="border-b border-[#E2E8F0] px-2.5 py-2 text-xs">
                      <p className="truncate font-semibold text-[#0F172A]">{user?.full_name}</p>
                      <p className="truncate text-[11px] text-[#64748B]">{user?.email}</p>
                      <p className="mt-0.5 text-[10px] font-medium text-[#2563EB] capitalize">
                        {role ?? "member"} · {organization?.default_currency ?? "INR"}
                      </p>
                    </div>
                    {memberships.length > 1 && (
                      <div className="border-b border-[#E2E8F0] px-1 py-1.5">
                        <p className="px-1.5 pb-1 text-[10px] font-semibold tracking-wider text-[#94A3B8] uppercase">
                          Switch Workspace
                        </p>
                        {memberships.map((m) => {
                          const active = m.organization.id === organization?.id;
                          return (
                            <button
                              key={m.organization.id}
                              role="menuitem"
                              type="button"
                              disabled={active || switchingOrgId !== null}
                              onClick={async () => {
                                setSwitchingOrgId(m.organization.id);
                                try {
                                  await switchOrganization(m.organization.id);
                                  setProfileOpen(false);
                                } finally {
                                  setSwitchingOrgId(null);
                                }
                              }}
                              className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-[11px] font-medium transition-colors ${
                                active
                                  ? "bg-[#EFF6FF] text-[#1E40AF]"
                                  : "text-[#0F172A] hover:bg-[#F1F5F9]"
                              }`}
                            >
                              <span className="truncate">{m.organization.name}</span>
                              {m.organization.is_demo && (
                                <span className="shrink-0 rounded border border-[#BFDBFE] bg-[#EFF6FF] px-1 py-0.5 text-[9px] font-semibold text-[#1E40AF]">
                                  Sample
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    )}
                    <Link
                      role="menuitem"
                      to="/settings"
                      onClick={() => setProfileOpen(false)}
                      className="mt-1 flex items-center gap-2 rounded-md px-2.5 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F1F5F9]"
                    >
                      <Settings className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                      Settings &amp; connected apps
                    </Link>
                    <Link
                      role="menuitem"
                      to="/help"
                      onClick={() => setProfileOpen(false)}
                      className="flex items-center gap-2 rounded-md px-2.5 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F1F5F9]"
                    >
                      <HelpCircle className="h-3.5 w-3.5 text-[#64748B]" aria-hidden="true" />
                      Help &amp; guides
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
                <h1 className="font-heading text-[22px] font-semibold tracking-tight text-[#0F172A] sm:text-[24px]">
                  {title}
                </h1>
                {subtitle && <p className="mt-0.5 text-[13px] text-[#64748B]">{subtitle}</p>}
              </div>
              {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-5 pb-24 sm:px-6 sm:pb-20 lg:pl-8 lg:pr-[78px]">
          {children}
        </main>
      </div>

      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
      <AskCollectIQWidget />
    </div>
  );
}
