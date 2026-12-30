import { AlertCircle, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";

export function SkeletonTable({ rows = 5, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div
      className="overflow-hidden rounded-lg border border-[#E2E8F0] bg-white shadow-subtle"
      aria-busy="true"
      aria-label="Loading records"
    >
      <div className="border-b border-[#E2E8F0] bg-[#F8FAFC] px-4 py-3">
        <div className="h-3 w-36 animate-pulse rounded bg-[#E2E8F0]" />
      </div>
      <div className="divide-y divide-[#E2E8F0]">
        {Array.from({ length: rows }).map((_, rIdx) => (
          <div
            key={rIdx}
            className="grid gap-4 px-4 py-3.5"
            style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}
          >
            {Array.from({ length: cols }).map((__, cIdx) => (
              <div key={cIdx} className="h-3 animate-pulse rounded bg-[#F1F5F9]" />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="rounded-lg border border-[#E2E8F0] bg-white px-6 py-10 text-center shadow-subtle">
      {icon && (
        <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B]">
          {icon}
        </div>
      )}
      <h3 className="font-heading text-sm font-semibold text-[#0F172A]">{title}</h3>
      <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-[#64748B]">
        {description}
      </p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-xs text-[#991B1B]"
    >
      <div className="flex items-center gap-2">
        <AlertCircle className="h-4 w-4 shrink-0 text-[#DC2626]" aria-hidden="true" />
        <span>{message}</span>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#FECACA] bg-white px-3 py-1 text-xs font-medium text-[#991B1B] hover:bg-[#FEF2F2] focus-visible:ring-2 focus-visible:ring-[#DC2626] focus-visible:outline-none"
        >
          <RefreshCw className="h-3 w-3" aria-hidden="true" />
          Retry
        </button>
      )}
    </div>
  );
}

const BADGE_MAP: Record<string, { label: string; classes: string }> = {
  // Financial / Invoice / Payment statuses
  paid: { label: "Paid", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  recorded: { label: "Recorded", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  reconciled: { label: "Matched", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  committed: { label: "Imported", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  fulfilled: { label: "Paid", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  resolved: { label: "Resolved", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  completed: { label: "Done", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  achieved: { label: "Fully funded", classes: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]" },
  fully_funded: { label: "Fully funded", classes: "bg-[#ECFDF5] text-[#047857] border-[#A7F3D0]" },
  projected_covered: {
    label: "Projected to be covered",
    classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  on_track: {
    label: "Promised (unverified)",
    classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  partially_funded: {
    label: "Partially funded",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  plan_required: {
    label: "Collection plan required",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  needs_attention: {
    label: "Collection plan required",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  connected: { label: "Connected", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  active: { label: "Active", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  low: { label: "Low risk", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },
  improving: { label: "Paying faster", classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]" },

  // Info / In-progress
  issued: { label: "Open", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  created: { label: "Created", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  confirmed: { label: "Confirmed", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  configured: { label: "Ready", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  preview_ready: {
    label: "Ready to import",
    classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  open: { label: "Open", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  processed: { label: "Processed", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  analyzed: { label: "Reviewed", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },
  stable: { label: "Consistent", classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]" },

  // Warning / Review
  partially_paid: { label: "Part paid", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  partially_fulfilled: {
    label: "Part paid",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  needs_ocr: { label: "Needs clear copy", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  pending: { label: "Pending", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  awaiting_review: {
    label: "Needs review",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  manual_review: {
    label: "Needs your review",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  paused: { label: "Paused", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  ambiguous: { label: "Unclear", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  medium: { label: "Medium risk", classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]" },
  deteriorating: {
    label: "Paying slower",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  insufficient_history: {
    label: "Needs more history",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  not_configured: {
    label: "Connect account",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  under_investigation: {
    label: "Checking",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  waiting_for_customer: {
    label: "Waiting for customer",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },

  // Danger / Critical
  disputed: { label: "Payment issue", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  overdue: { label: "Overdue", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  broken: { label: "Missed", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  failed: { label: "Failed", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  rejected: { label: "Declined", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },
  rejected_invalid_signature: {
    label: "Verification failed",
    classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
  },
  high: { label: "High risk", classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]" },

  // Neutral
  reversed: { label: "Reversed", classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]" },
  cancelled: { label: "Cancelled", classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]" },
  expired: { label: "Expired", classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]" },
  draft: { label: "Draft", classes: "bg-[#F8FAFC] text-[#475569] border-[#E2E8F0]" },
  closed: { label: "Closed", classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]" },
  not_analyzed: { label: "Not reviewed", classes: "bg-[#F8FAFC] text-[#64748B] border-[#E2E8F0]" },
  duplicate_ignored: {
    label: "Duplicate skipped",
    classes: "bg-[#F8FAFC] text-[#64748B] border-[#E2E8F0]",
  },
  ignored_event_type: { label: "Ignored", classes: "bg-[#F8FAFC] text-[#64748B] border-[#E2E8F0]" },
  configured_unverified: {
    label: "Configured (unverified)",
    classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  unverified: {
    label: "Unverified",
    classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]",
  },
  disabled_in_demo: {
    label: "Disabled in demo",
    classes: "bg-[#F8FAFC] text-[#475569] border-[#CBD5E1]",
  },
  historical_fallback: {
    label: "Historical estimates",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
  ready_to_register: {
    label: "Ready to activate",
    classes: "bg-[#EFF6FF] text-[#1D4ED8] border-[#BFDBFE]",
  },
  available: {
    label: "Available",
    classes: "bg-[#F0FDF4] text-[#15803D] border-[#BBF7D0]",
  },
  temporarily_unavailable: {
    label: "Unavailable",
    classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
  },
  invalid_credentials: {
    label: "Invalid credentials",
    classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
  },
  model_unavailable: {
    label: "Model unavailable",
    classes: "bg-[#FEF2F2] text-[#B91C1C] border-[#FECACA]",
  },
  rate_limited: {
    label: "Rate limited",
    classes: "bg-[#FFFBEB] text-[#B45309] border-[#FDE68A]",
  },
};

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const key = status.toLowerCase();
  const entry = BADGE_MAP[key] ?? {
    label: status.replace(/_/g, " "),
    classes: "bg-[#F8FAFC] text-[#475569] border-[#E2E8F0]",
  };
  return (
    <span
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap capitalize ${entry.classes}`}
    >
      {label ?? entry.label}
    </span>
  );
}
