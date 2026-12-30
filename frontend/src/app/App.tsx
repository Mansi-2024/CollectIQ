import { Loader2 } from "lucide-react";
import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "@/features/auth/AuthContext";
import { AuthPage } from "@/features/auth/AuthPage";
import { PrivacyPage, TermsPage } from "@/pages/LegalPages";
import { PublicHomePage } from "@/pages/PublicHomePage";

// Route-level code splitting to keep initial landing/auth bundle fast and lean
const OverviewPage = lazy(() =>
  import("@/pages/OverviewPage").then((m) => ({ default: m.OverviewPage })),
);
const CustomersPage = lazy(() =>
  import("@/pages/CustomersPage").then((m) => ({ default: m.CustomersPage })),
);
const CheckBeforeSellingPage = lazy(() =>
  import("@/pages/CheckBeforeSellingPage").then((m) => ({ default: m.CheckBeforeSellingPage })),
);
const InvoicesPage = lazy(() =>
  import("@/pages/InvoicesPage").then((m) => ({ default: m.InvoicesPage })),
);
const PaymentsPage = lazy(() =>
  import("@/pages/PaymentsPage").then((m) => ({ default: m.PaymentsPage })),
);
const CollectionsPage = lazy(() =>
  import("@/pages/CollectionsPage").then((m) => ({ default: m.CollectionsPage })),
);
const AgentIQPage = lazy(() =>
  import("@/pages/AgentIQPage").then((m) => ({ default: m.AgentIQPage })),
);
const PromisesPage = lazy(() =>
  import("@/pages/PromisesPage").then((m) => ({ default: m.PromisesPage })),
);
const DisputesPage = lazy(() =>
  import("@/pages/DisputesPage").then((m) => ({ default: m.DisputesPage })),
);
const ApprovalsPage = lazy(() =>
  import("@/pages/ApprovalsPage").then((m) => ({ default: m.ApprovalsPage })),
);
const RecoverIQPage = lazy(() =>
  import("@/pages/RecoverIQPage").then((m) => ({ default: m.RecoverIQPage })),
);
const ImportsPage = lazy(() =>
  import("@/pages/ImportsPage").then((m) => ({ default: m.ImportsPage })),
);
const PredictIQPage = lazy(() =>
  import("@/pages/PredictIQPage").then((m) => ({ default: m.PredictIQPage })),
);
const CustomerIQPage = lazy(() =>
  import("@/pages/CustomerIQPage").then((m) => ({ default: m.CustomerIQPage })),
);
const CashIQPage = lazy(() =>
  import("@/pages/CashIQPage").then((m) => ({ default: m.CashIQPage })),
);
const AuditLogsPage = lazy(() =>
  import("@/pages/AuditLogsPage").then((m) => ({ default: m.AuditLogsPage })),
);
const MsmeProtectionPage = lazy(() =>
  import("@/pages/MsmeProtectionPage").then((m) => ({ default: m.MsmeProtectionPage })),
);
const PortalPage = lazy(() =>
  import("@/pages/PortalPage").then((m) => ({ default: m.PortalPage })),
);
const CheckoutPage = lazy(() =>
  import("@/pages/CheckoutPage").then((m) => ({ default: m.CheckoutPage })),
);
const ReconciliationPage = lazy(() =>
  import("@/pages/ReconciliationPage").then((m) => ({ default: m.ReconciliationPage })),
);
const SettingsPage = lazy(() =>
  import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const ReportsPage = lazy(() =>
  import("@/pages/ReportsPage").then((m) => ({ default: m.ReportsPage })),
);
const HelpPage = lazy(() => import("@/pages/HelpPage").then((m) => ({ default: m.HelpPage })));

function RouteFallback() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#F8FAFC]">
      <div className="flex items-center gap-2 text-sm text-[#64748B]">
        <Loader2 className="h-4 w-4 animate-spin text-[#2563EB]" aria-hidden="true" />
        <span>Loading workspace…</span>
      </div>
    </main>
  );
}

function AppRoutes() {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) {
    return <RouteFallback />;
  }

  if (!isAuthenticated) {
    return (
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/" element={<PublicHomePage />} />
          <Route path="/platform" element={<PublicHomePage />} />
          <Route path="/pricing" element={<PublicHomePage />} />
          <Route path="/contact" element={<PublicHomePage />} />
          <Route path="/privacy" element={<PrivacyPage />} />
          <Route path="/terms" element={<TermsPage />} />
          <Route path="/portal/:token" element={<PortalPage />} />
          <Route path="/pay/:token" element={<CheckoutPage />} />
          <Route path="/login" element={<AuthPage />} />
          <Route path="/register" element={<AuthPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    );
  }

  return (
    <Suspense fallback={<RouteFallback />}>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/customers" element={<CustomersPage />} />
        <Route path="/check-before-selling" element={<CheckBeforeSellingPage />} />
        <Route path="/invoices" element={<InvoicesPage />} />
        <Route path="/payments" element={<PaymentsPage />} />
        <Route path="/collections" element={<CollectionsPage />} />
        <Route path="/agentiq" element={<AgentIQPage />} />
        <Route path="/promises" element={<PromisesPage />} />
        <Route path="/disputes" element={<DisputesPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/recoveriq" element={<RecoverIQPage />} />
        <Route path="/imports" element={<ImportsPage />} />
        <Route path="/predictiq" element={<PredictIQPage />} />
        <Route path="/customeriq" element={<CustomerIQPage />} />
        <Route path="/cashiq" element={<CashIQPage />} />
        <Route path="/msme-protection" element={<MsmeProtectionPage />} />
        <Route path="/reconciliation" element={<ReconciliationPage />} />
        <Route path="/portal/:token" element={<PortalPage />} />
        <Route path="/pay/:token" element={<CheckoutPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/help" element={<HelpPage />} />
        <Route path="/audit-logs" element={<AuditLogsPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}

export function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}
