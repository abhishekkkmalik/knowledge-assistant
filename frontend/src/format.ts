import type { Column } from "./api/types";

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** "2026-12-09" -> "9 Dec 2026" (date only, no timezone shift). */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Cell value as the spreadsheet showed it: currency and percent columns keep their look. */
export function formatCell(value: unknown, col: Column): string {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "number") {
    if (col.format === "percent") return `${(value * 100).toFixed(1)}%`;
    if (col.format === "currency")
      return value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
    return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (col.type === "date" && typeof value === "string") return formatDate(value);
  return String(value);
}
