const inrFormatter = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatINR(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") {
    return "₹0.00";
  }
  const num = typeof value === "string" ? Number(value) : value;
  if (Number.isNaN(num)) {
    return "₹0.00";
  }
  return inrFormatter.format(num);
}

export function formatINRCompact(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "₹0";
  const num = typeof value === "string" ? Number(value) : value;
  if (Number.isNaN(num)) return "₹0";
  const neg = num < 0 ? "-" : "";
  const abs = Math.abs(num);
  if (abs >= 1_00_00_000) return `${neg}₹${(abs / 1_00_00_000).toFixed(2)}Cr`;
  if (abs >= 1_00_000) return `${neg}₹${(abs / 1_00_000).toFixed(2)}L`;
  if (abs >= 1_000) return `${neg}₹${(abs / 1_000).toFixed(1)}k`;
  return `${neg}₹${Math.round(abs).toLocaleString("en-IN")}`;
}

export function formatShortDate(isoDate: string | null | undefined): string {
  if (!isoDate) return "—";
  const parsed = new Date(isoDate.length === 10 ? `${isoDate}T00:00:00` : isoDate);
  if (Number.isNaN(parsed.getTime())) return isoDate;
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(parsed);
}

export function todayIsoDate(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset();
  const local = new Date(now.getTime() - offset * 60_000);
  return local.toISOString().slice(0, 10);
}
