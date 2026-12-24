/**
 * The report catalog as the screens show it: each report's key, area, icon and the one
 * permission its endpoints require. Mirrors backend/apps/reports/registry.py; catalog.test.ts
 * reads that file and fails on any difference, so a report cannot be listed under the wrong
 * code or forgotten here. Hiding by permission is presentation only: the server refuses.
 */
import {
  AlarmClock,
  Banknote,
  CalendarClock,
  ChartNoAxesCombined,
  ClipboardList,
  Coins,
  FlaskConical,
  HandCoins,
  Hourglass,
  Landmark,
  type LucideIcon,
  Package,
  PackageSearch,
  ReceiptText,
  Scale,
  ShieldCheck,
  Stethoscope,
  TrendingUp,
  Truck,
  Users,
  Wallet,
} from "lucide-react";

export const REPORT_AREAS = ["finance", "exceptions", "payers", "stock", "visits", "lab"] as const;
export type ReportAreaKey = (typeof REPORT_AREAS)[number];

export interface CatalogEntry {
  key: string;
  area: ReportAreaKey;
  permission: string;
  /** Further codes the report needs (the gross margin sets stock cost against finance). */
  also?: readonly string[];
  icon: LucideIcon;
}

export const REPORT_CATALOG = [
  { key: "revenue", area: "finance", permission: "reports.view_finance", icon: Banknote },
  {
    key: "gross_margin",
    area: "finance",
    permission: "reports.view_finance",
    also: ["reports.view_stock"],
    icon: TrendingUp,
  },
  { key: "shift_variances", area: "finance", permission: "reports.view_finance", icon: Scale },
  { key: "pending_transfers", area: "finance", permission: "reports.view_finance", icon: Hourglass },
  { key: "adjustments", area: "finance", permission: "reports.view_finance", icon: ReceiptText },
  {
    key: "doctor_statements",
    area: "finance",
    permission: "reports.view_finance",
    also: ["doctor_shares.view"],
    icon: Stethoscope,
  },
  {
    key: "operating_result",
    area: "finance",
    permission: "reports.view_finance",
    also: ["reports.view_stock", "payables.view", "doctor_shares.view"],
    icon: ChartNoAxesCombined,
  },
  {
    key: "expenses",
    area: "finance",
    permission: "reports.view_finance",
    also: ["payables.view"],
    icon: Coins,
  },
  {
    key: "supplier_debts",
    area: "finance",
    permission: "reports.view_finance",
    also: ["payables.view"],
    icon: Truck,
  },
  { key: "payer_receivables", area: "payers", permission: "reports.view_finance", icon: Landmark },
  { key: "requested_not_invoiced", area: "exceptions", permission: "reports.view_exceptions", icon: ClipboardList },
  { key: "paid_not_performed", area: "exceptions", permission: "reports.view_exceptions", icon: Wallet },
  {
    key: "performed_by_authorization",
    area: "exceptions",
    permission: "reports.view_exceptions",
    icon: ShieldCheck,
  },
  { key: "stock_valuation", area: "stock", permission: "reports.view_stock", icon: HandCoins },
  { key: "stock_movement", area: "stock", permission: "reports.view_stock", icon: Package },
  { key: "stock_variance", area: "stock", permission: "reports.view_stock", icon: PackageSearch },
  { key: "stock_expiry", area: "stock", permission: "reports.view_stock", icon: CalendarClock },
  { key: "visits", area: "visits", permission: "reports.view_visits", icon: Users },
  { key: "lab_turnaround", area: "lab", permission: "reports.view_lab", icon: FlaskConical },
] as const satisfies readonly CatalogEntry[];

/** Every code a report needs (its own and the further ones). */
export function reportPermissions(entry: CatalogEntry): string[] {
  return [entry.permission, ...(entry.also ?? [])];
}

export type ReportKey = (typeof REPORT_CATALOG)[number]["key"];

/** Every code that opens at least one report (the nav entry shows for any of them). */
export const REPORT_PERMISSIONS: readonly string[] = [...new Set(REPORT_CATALOG.map((r) => r.permission))];

export const DASHBOARD_PERMISSION = "reports.view_dashboard";

/** The icon of an area heading. */
export const AREA_ICONS: Record<ReportAreaKey, LucideIcon> = {
  finance: Banknote,
  exceptions: AlarmClock,
  payers: Landmark,
  stock: Package,
  visits: Users,
  lab: FlaskConical,
};

export function catalogEntry(key: string): (typeof REPORT_CATALOG)[number] | undefined {
  return REPORT_CATALOG.find((r) => r.key === key);
}

export function isReportKey(key: string): key is ReportKey {
  return catalogEntry(key) !== undefined;
}
