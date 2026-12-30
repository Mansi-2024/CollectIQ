import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Info,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";

// --- Buttons ---

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
type ButtonSize = "sm" | "md";

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary:
    "bg-[#2563EB] text-white border border-[#2563EB] hover:bg-[#1D4ED8] hover:border-[#1D4ED8] focus-visible:ring-[#2563EB]",
  secondary:
    "bg-white text-[#0F172A] border border-[#E2E8F0] hover:bg-[#F8FAFC] hover:border-[#CBD5E1] focus-visible:ring-[#2563EB]",
  ghost:
    "bg-transparent text-[#475569] border border-transparent hover:bg-[#F1F5F9] hover:text-[#0F172A] focus-visible:ring-[#2563EB]",
  danger:
    "bg-[#DC2626] text-white border border-[#DC2626] hover:bg-[#B91C1C] hover:border-[#B91C1C] focus-visible:ring-[#DC2626]",
};

const BUTTON_SIZES: Record<ButtonSize, string> = {
  sm: "px-3 py-1.5 text-xs gap-1.5",
  md: "px-4 py-2 text-xs font-semibold gap-1.5",
};

export function Button({
  variant = "secondary",
  size = "sm",
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
}) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center rounded-md font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-offset-1 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-55 ${BUTTON_VARIANTS[variant]} ${BUTTON_SIZES[size]} ${className}`}
      {...props}
    />
  );
}

// --- Form Fields ---

const controlBase =
  "w-full rounded-md border border-[#E2E8F0] bg-white px-3 py-2 text-sm text-[#0F172A] placeholder-[#94A3B8] transition-colors focus:border-[#2563EB] focus:ring-2 focus:ring-[#2563EB]/15 focus:outline-none disabled:bg-[#F8FAFC] disabled:text-[#64748B]";

export function Input({ className = "", ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`${controlBase} ${className}`} {...props} />;
}

export function Select({ className = "", ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={`${controlBase} ${className}`} {...props} />;
}

export function Textarea({
  className = "",
  ...props
}: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={`${controlBase} ${className}`} {...props} />;
}

export function Field({
  label,
  htmlFor,
  hint,
  error,
  required,
  children,
}: {
  label: string;
  htmlFor?: string;
  hint?: string;
  error?: string;
  required?: boolean;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1 block text-xs font-medium text-[#0F172A]">
        {label}
        {required && <span className="ml-0.5 text-[#DC2626]">*</span>}
      </label>
      {children}
      {error ? (
        <p className="mt-1 text-[11px] font-medium text-[#DC2626]" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="mt-1 text-[11px] text-[#64748B]">{hint}</p>
      ) : null}
    </div>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder = "Search…",
  className = "",
  ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  ariaLabel?: string;
}) {
  return (
    <div
      className={`flex items-center gap-2 rounded-md border border-[#E2E8F0] bg-white px-3 py-1.5 transition-colors focus-within:border-[#2563EB] focus-within:ring-2 focus-within:ring-[#2563EB]/15 ${className}`}
    >
      <Search className="h-3.5 w-3.5 shrink-0 text-[#64748B]" aria-hidden="true" />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={ariaLabel ?? placeholder}
        className="w-full min-w-0 bg-transparent text-xs text-[#0F172A] placeholder-[#94A3B8] focus:outline-none"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          aria-label="Clear search"
          className="text-[#94A3B8] hover:text-[#475569]"
        >
          <X className="h-3 w-3" />
        </button>
      )}
    </div>
  );
}

// --- Surfaces, KPI Cards, Sections ---

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-lg border border-[#E2E8F0] bg-white shadow-subtle ${className}`}>
      {children}
    </div>
  );
}

export function KpiCard({
  label,
  value,
  meta,
  tone = "default",
  action,
}: {
  label: string;
  value: ReactNode;
  meta?: ReactNode;
  tone?: "default" | "primary" | "success" | "warning" | "danger";
  action?: ReactNode;
}) {
  const valueTone = {
    default: "text-[#0F172A]",
    primary: "text-[#2563EB]",
    success: "text-[#16A34A]",
    warning: "text-[#D97706]",
    danger: "text-[#DC2626]",
  }[tone];

  return (
    <div className="rounded-lg border border-[#E2E8F0] bg-white px-4 py-4 shadow-subtle">
      <div className="flex items-start justify-between gap-2">
        <p className="text-[11px] font-medium tracking-wide text-[#64748B] uppercase">{label}</p>
        {action}
      </div>
      <p
        className={`tabular-nums mt-2 font-heading text-2xl font-bold tracking-tight ${valueTone}`}
      >
        {value}
      </p>
      {meta && <div className="mt-1.5 text-xs text-[#64748B]">{meta}</div>}
    </div>
  );
}

export function SectionHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] px-5 py-3.5">
      <div className="min-w-0">
        <h2 className="font-heading text-sm font-semibold text-[#0F172A]">{title}</h2>
        {description && <p className="mt-0.5 text-xs text-[#64748B]">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function InsightPanel({
  tone = "info",
  title,
  children,
  action,
}: {
  tone?: "info" | "warning" | "danger" | "success";
  title?: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  const styles = {
    info: {
      box: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]",
      icon: <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#2563EB]" aria-hidden="true" />,
    },
    warning: {
      box: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
      icon: <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#D97706]" aria-hidden="true" />,
    },
    danger: {
      box: "border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]",
      icon: <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#DC2626]" aria-hidden="true" />,
    },
    success: {
      box: "border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]",
      icon: <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#16A34A]" aria-hidden="true" />,
    },
  }[tone];

  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={`flex flex-col gap-3 rounded-lg border px-4 py-3 text-xs sm:flex-row sm:items-start sm:justify-between ${styles.box}`}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        {styles.icon}
        <div className="min-w-0">
          {title && <p className="font-semibold">{title}</p>}
          <div className={title ? "mt-0.5 leading-relaxed" : "leading-relaxed"}>{children}</div>
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

// --- Tabs ---

export interface TabOption<T extends string> {
  id: T;
  label: string;
  count?: number;
}

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  ariaLabel = "View tabs",
}: {
  tabs: Array<TabOption<T>>;
  value: T;
  onChange: (next: T) => void;
  ariaLabel?: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className="flex flex-wrap items-center gap-1 border-b border-[#E2E8F0]"
    >
      {tabs.map((tab) => {
        const active = tab.id === value;
        return (
          <button
            key={tab.id}
            role="tab"
            type="button"
            aria-selected={active}
            onClick={() => onChange(tab.id)}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2563EB] ${
              active
                ? "border-[#2563EB] text-[#2563EB]"
                : "border-transparent text-[#64748B] hover:border-[#CBD5E1] hover:text-[#0F172A]"
            }`}
          >
            <span>{tab.label}</span>
            {tab.count !== undefined && (
              <span
                className={`tabular-nums rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                  active ? "bg-[#EFF6FF] text-[#2563EB]" : "bg-[#F1F5F9] text-[#64748B]"
                }`}
              >
                {tab.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

// --- Pagination ---

export function Pagination({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (nextOffset: number) => void;
}) {
  if (total <= limit) return null;
  const start = offset + 1;
  const end = Math.min(total, offset + limit);
  const canPrev = offset > 0;
  const canNext = offset + limit < total;

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E2E8F0] bg-[#F8FAFC] px-4 py-2.5 text-xs text-[#64748B]">
      <span className="tabular-nums">
        Showing <strong className="text-[#0F172A]">{start}</strong>–
        <strong className="text-[#0F172A]">{end}</strong> of{" "}
        <strong className="text-[#0F172A]">{total}</strong>
      </span>
      <div className="flex items-center gap-1.5">
        <Button
          variant="secondary"
          size="sm"
          disabled={!canPrev}
          onClick={() => onChange(Math.max(0, offset - limit))}
          aria-label="Previous page"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Prev
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={!canNext}
          onClick={() => onChange(offset + limit)}
          aria-label="Next page"
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Button>
      </div>
    </div>
  );
}

// --- Table Shell ---

export function TableShell({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-lg border border-[#E2E8F0] bg-white shadow-subtle">
      <div className="overflow-x-auto">{children}</div>
      {footer}
    </div>
  );
}

// --- Dismissible Success / Notice Banner ---

export function ToastBanner({
  tone = "success",
  message,
  onDismiss,
}: {
  tone?: "success" | "info" | "warning" | "danger";
  message: string;
  onDismiss: () => void;
}) {
  const styles = {
    success: "border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]",
    info: "border-[#BFDBFE] bg-[#EFF6FF] text-[#1E3A8A]",
    warning: "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]",
    danger: "border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]",
  }[tone];

  return (
    <div
      role="status"
      className={`flex items-center justify-between gap-3 rounded-md border px-4 py-2.5 text-xs font-medium ${styles}`}
    >
      <span>{message}</span>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Dismiss notification"
        className="rounded p-0.5 opacity-75 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:outline-none"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  );
}

// --- Retry Link Utility ---

export function RetryButton({ onRetry, label = "Retry" }: { onRetry: () => void; label?: string }) {
  return (
    <Button variant="secondary" size="sm" onClick={onRetry}>
      <RefreshCw className="h-3 w-3" aria-hidden="true" />
      {label}
    </Button>
  );
}
