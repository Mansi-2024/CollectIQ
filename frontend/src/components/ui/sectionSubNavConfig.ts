export interface SectionSubNavItem {
  to: string;
  label: string;
  end?: boolean;
}

export const INVOICES_SUBNAV: SectionSubNavItem[] = [
  { to: "/invoices", label: "All invoices", end: true },
  { to: "/invoices?overdue=true", label: "Overdue invoices" },
  { to: "/predictiq", label: "Payment risk" },
  { to: "/imports", label: "Import data" },
];

export const CUSTOMERS_SUBNAV: SectionSubNavItem[] = [
  { to: "/customers", label: "Customer list", end: true },
  { to: "/customeriq", label: "Payment behaviour" },
  { to: "/check-before-selling", label: "Check before selling" },
];

export const FOLLOWUPS_SUBNAV: SectionSubNavItem[] = [
  { to: "/collections", label: "Today's tasks", end: true },
  { to: "/agentiq", label: "Customer messages" },
  { to: "/promises", label: "Payment promises" },
  { to: "/disputes", label: "Payment issues" },
  { to: "/approvals", label: "Needs approval" },
];

export const PAYMENTS_SUBNAV: SectionSubNavItem[] = [
  { to: "/payments", label: "Received payments", end: true },
  { to: "/recoveriq", label: "Payment links" },
  { to: "/reconciliation", label: "Match bank payments" },
];

export const REPORTS_SUBNAV: SectionSubNavItem[] = [
  { to: "/reports", label: "Ageing & collections", end: true },
  { to: "/msme-protection", label: "Payment rights" },
  { to: "/audit-logs", label: "Activity log" },
];
