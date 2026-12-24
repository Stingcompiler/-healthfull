import { Link } from "@tanstack/react-router";
import { ChartColumn } from "lucide-react";
import { useTranslation } from "react-i18next";

import { visibleNav } from "@/app/nav";
import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { ChevronNext } from "@/components/icons";
import { DecisionList, DecisionRow } from "@/components/DecisionList";
import { KpiCard, KpiGroup } from "@/components/KpiCard";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { useCurrentUser, usePermission } from "@/lib/auth/hooks";
import { formatNumber } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";
import { pickName } from "@/lib/names";
import { cn } from "@/lib/utils";

import type { ReportAlert, ReportDashboard } from "@/features/reports/types";

import { useManagerDashboard } from "../api";
import { CollectionChart } from "../components/CollectionChart";
import { DepartmentChart } from "../components/DepartmentChart";

/** Alerts the dashboard knows how to name (the server sends the key). */
const ALERT_KEYS = [
  "awaiting_confirmation",
  "stale_transfers",
  "refunds_to_send",
  "unreviewed_variances",
  "paid_not_performed",
  "requested_not_invoiced",
  "performed_by_authorization",
  "expiring_stock",
  "low_stock",
  "prices_below_cost",
  "batches_on_hold",
  "temperature_excursions",
] as const;
type AlertKey = (typeof ALERT_KEYS)[number];

function isAlertKey(key: string): key is AlertKey {
  return (ALERT_KEYS as readonly string[]).includes(key);
}

/** Only warning and danger alerts are coloured (they need a decision); the rest read plain. */
const ALERT_TONE = {
  neutral: "neutral",
  primary: "neutral",
  info: "info",
  success: "success",
  warning: "warning",
  danger: "danger",
} as const;

/**
 * Home. Everyone is greeted by name; a manager (reports.view_dashboard) sees today at a
 * glance (FEATURES 12.10): confirmed collection, pending transfers kept apart, the queue,
 * what needs attention, and two charts. Everyone else gets the modules they work in.
 */
export function DashboardPage() {
  const { t } = useTranslation("dashboard");
  const language = useLanguage();
  const me = useCurrentUser();
  const isManager = usePermission("reports.view_dashboard");
  const name = me ? pickName({ ar: me.full_name_ar, en: me.full_name_en }, language) || me.username : "";

  return (
    <div className="flex min-w-0 flex-col gap-6">
      <PageHeader
        eyebrow={<DateText value={new Date()} format="long" />}
        title={t("greeting", { name })}
        description={isManager ? t("subtitle") : t("staff.subtitle")}
        actions={
          isManager ? (
            <Button asChild variant="outline">
              <Link to="/reports">
                <ChartColumn aria-hidden="true" />
                {t("allReports")}
              </Link>
            </Button>
          ) : undefined
        }
      />
      {isManager ? <ManagerDashboard /> : <StaffHome />}
    </div>
  );
}

function metricValue(data: ReportDashboard, key: string): string | number | null {
  const found = data.metrics.find((m) => m.key === key)?.value;
  return typeof found === "string" || typeof found === "number" ? found : null;
}

function ManagerDashboard() {
  const { t } = useTranslation(["dashboard", "errors"]);
  const translateError = useTranslateError();
  const language = useLanguage();
  const dashboard = useManagerDashboard(true);
  const data = dashboard.data;

  if (dashboard.isError) {
    return (
      <AlertCard variant="danger" title={t("errors:title")}>
        {translateError(dashboard.error)}
      </AlertCard>
    );
  }

  const money = (key: string) => String(data ? (metricValue(data, key) ?? "0.00") : "0.00");
  const count = (key: string) => formatNumber(Number(data ? (metricValue(data, key) ?? 0) : 0), language);
  const loading = !data;

  const hasPending = Number(data ? (metricValue(data, "pending_count") ?? 0) : 0) > 0;

  return (
    <div className="flex min-w-0 flex-col gap-6" data-testid="manager-dashboard">
      {/* One surface: the hero figure (confirmed collection) and the figures a step below it.
          Colour only on pending transfers when some are waiting (a decision), never to decorate. */}
      <KpiGroup
        aria-label={t("kpi.title")}
        /* ui-allow: hero-led track list (1.6fr then three), not equal columns */
        className="md:grid-cols-3 xl:grid-cols-[minmax(0,1.6fr)_repeat(3,minmax(0,1fr))]"
      >
        {/* ui-allow: one hero figure and three secondary figures inside ONE group surface */}
        <KpiCard
          bare
          hero
          className="col-span-2 md:col-span-3 xl:col-span-1"
          label={t("kpi.collectedToday")}
          value={<MoneyText value={money("collected_today")} currency={false} />}
          loading={loading}
          hint={
            data ? (
              <span className="inline-flex flex-wrap gap-x-3 gap-y-0.5">
                <span>
                  {t("kpi.cash")} <MoneyText value={money("cash_today")} currency={false} />
                </span>
                <span>
                  {t("kpi.transfers")} <MoneyText value={money("bank_today")} currency={false} />
                </span>
              </span>
            ) : undefined
          }
        />
        <KpiCard
          bare
          label={t("kpi.pendingTransfers")}
          value={<MoneyText value={money("pending_transfers")} currency={false} />}
          tone={hasPending ? "warning" : "primary"}
          loading={loading}
          hint={data ? t("kpi.pendingCount", { n: count("pending_count") }) : undefined}
        />
        <KpiCard
          bare
          label={t("kpi.queueWaiting")}
          value={count("queue_waiting")}
          loading={loading}
          hint={data ? t("kpi.withDoctor", { n: count("with_doctor") }) : undefined}
        />
        <KpiCard
          bare
          className="col-span-2 md:col-span-1"
          label={t("kpi.netRevenueToday")}
          value={<MoneyText value={money("net_revenue_today")} currency={false} />}
          loading={loading}
          hint={data ? t("kpi.visitsToday", { n: count("visits_today") }) : undefined}
        />
      </KpiGroup>

      <section aria-labelledby="dashboard-alerts" className="flex flex-col gap-3">
        <h2 id="dashboard-alerts" className="text-base font-semibold text-fg">
          {t("alerts.title")}
        </h2>
        {loading ? (
          <Skeleton className="h-40 w-full rounded-card" />
        ) : data.alerts.length === 0 ? (
          <DecisionList>
            <DecisionRow tone="success" title={t("alerts.allClear")} />
          </DecisionList>
        ) : (
          <DecisionList data-testid="dashboard-alerts">
            {data.alerts.map((alert) => (
              <AlertItem key={alert.key} alert={alert} />
            ))}
          </DecisionList>
        )}
      </section>

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
        {loading ? (
          <>
            <Skeleton className="h-72 w-full rounded-card" />
            <Skeleton className="h-72 w-full rounded-card" />
          </>
        ) : (
          <>
            <CollectionChart trend={data.trend} />
            <DepartmentChart departments={data.departments} />
          </>
        )}
      </div>
    </div>
  );
}

function AlertItem({ alert }: { alert: ReportAlert }) {
  const { t } = useTranslation("dashboard");
  const language = useLanguage();
  // No report resolves it: the screen where the prices are corrected does.
  const canFixPrices = usePermission(["pharmacy.view", "catalog.view_prices"]);
  const canSeeStock = usePermission("pharmacy.view");
  const canSeeTemperature = usePermission("pharmacy.view_temperature");
  return (
    <DecisionRow
      tone={ALERT_TONE[alert.tone]}
      count={formatNumber(alert.count, language)}
      title={isAlertKey(alert.key) ? t(`alerts.${alert.key}`) : alert.key}
      detail={alert.amount !== null ? <MoneyText value={alert.amount} /> : undefined}
      action={
        alert.report ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/reports/$reportKey" params={{ reportKey: alert.report }}>
              {t("alerts.open")}
              <ChevronNext aria-hidden="true" />
            </Link>
          </Button>
        ) : alert.key === "prices_below_cost" && canFixPrices ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/pharmacy/margins" search={{ status: "below_cost" }}>
              {t("alerts.open")}
              <ChevronNext aria-hidden="true" />
            </Link>
          </Button>
        ) : alert.key === "batches_on_hold" && canSeeStock ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/pharmacy/holds">
              {t("alerts.open")}
              <ChevronNext aria-hidden="true" />
            </Link>
          </Button>
        ) : alert.key === "temperature_excursions" && canSeeTemperature ? (
          <Button asChild variant="outline" size="sm">
            <Link to="/pharmacy/temperature">
              {t("alerts.open")}
              <ChevronNext aria-hidden="true" />
            </Link>
          </Button>
        ) : undefined
      }
    />
  );
}

/** For everyone else: the modules this user works in, as large links. */
function StaffHome() {
  const { t } = useTranslation(["dashboard", "nav"]);
  const me = useCurrentUser();
  const items = visibleNav(me).filter((item) => item.id !== "dashboard" && !item.hidden);
  return (
    <section aria-labelledby="staff-modules" className="flex flex-col gap-3">
      <h2 id="staff-modules" className="text-base font-semibold text-fg">
        {t("staff.modules")}
      </h2>
      <ul
        /* ui-allow: a list of module links in one surface, not stat cards */
        className="grid grid-cols-1 gap-px overflow-hidden rounded-card border border-border bg-border sm:grid-cols-2 xl:grid-cols-3"
        data-testid="staff-modules"
      >
        {items.map((item) => {
          const Icon = item.icon;
          return (
            <li key={item.id} className="min-w-0 bg-surface">
              <Link
                to={item.to}
                className="flex min-h-14 items-center gap-3 px-4 py-3 focus-ring transition-colors hover:bg-subtle"
              >
                <Icon
                  aria-hidden="true"
                  className={cn("size-5 shrink-0 text-muted", item.flipInRtl && "rtl:-scale-x-100")}
                />
                <span className="min-w-0 flex-1 font-semibold text-fg">{t(`nav:items.${item.labelKey}`)}</span>
                <ChevronNext className="size-4 shrink-0 text-muted" aria-hidden="true" />
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
