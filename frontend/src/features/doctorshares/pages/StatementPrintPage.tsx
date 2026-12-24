import "@/features/cashier/components/print.css";

import { Link, useParams } from "@tanstack/react-router";
import { Printer } from "lucide-react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { ArrowBack } from "@/components/icons";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";

import { useStatement, type Scope } from "../api";
import { MonthText } from "../components/MonthStepper";
import { StatementBadge } from "../components/Terms";
import { useShareNames } from "../lib/names";
import type { ShareStatementDetail } from "../types";

const PAGE_RULE = "@page { size: A4; margin: 15mm; }";
const SIGNATURES = ["accountant", "approver", "doctor"] as const;

/** The month's statement on paper: one row per service, the balance and the signatures. */
function StatementDocument({ s }: { s: ShareStatementDetail }) {
  const { t } = useTranslation("doctorshares");
  const names = useShareNames();
  const totals = [
    { key: "shares", label: t("statement.shares"), value: s.lines_total },
    { key: "carried", label: t("statement.carriedIn"), value: s.carried_in },
  ];
  return (
    <div className="flex flex-col gap-4" data-testid="statement-print">
      <header className="flex flex-col gap-0.5 border-b border-border pb-3">
        <p className="text-lg font-semibold">{names.text(s.center.name_ar, s.center.name_en)}</p>
        {s.center.address ? <p>{s.center.address}</p> : null}
        {s.center.phone ? (
          <p>
            <bdi dir="ltr" className="num">
              {s.center.phone}
            </bdi>
          </p>
        ) : null}
        {s.center.registration_no ? (
          <p className="text-xs text-muted">
            {t("print.registration")}: <bdi>{s.center.registration_no}</bdi>
          </p>
        ) : null}
        <p className="mt-2 text-base font-semibold">{t("print.title")}</p>
      </header>
      <dl className="grid gap-1 sm:grid-cols-2">
        <div className="flex gap-2">
          <dt className="text-muted">{t("month.columns.doctor")}:</dt>
          <dd className="font-medium">{names.name(s.doctor)}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-muted">{t("month.label")}:</dt>
          <dd>
            <MonthText month={s.period_start} />
          </dd>
        </div>
        <div className="flex gap-2">
          <dt className="text-muted">{t("statement.number")}:</dt>
          {/* Paper outlives the screen: a draft says that it is one. */}
          <dd>{s.number ? <bdi className="num font-medium">{s.number}</bdi> : <StatementBadge status={s.status} />}</dd>
        </div>
        {s.approved_at ? (
          <div className="flex gap-2">
            <dt className="text-muted">{t("print.approved")}:</dt>
            <dd>
              <DateText value={s.approved_at} />
            </dd>
          </div>
        ) : null}
      </dl>
      <div className="min-w-0 overflow-x-auto">
        <table className="w-full border-collapse text-start text-xs">
          <thead>
            <tr className="border-b border-border text-muted">
              <th className="py-1 pe-2 text-start font-medium">{t("statement.columns.service")}</th>
              <th className="py-1 pe-2 text-end font-medium">{t("statement.columns.units")}</th>
              <th className="py-1 pe-2 text-end font-medium">{t("statement.columns.base")}</th>
              <th className="py-1 text-end font-medium">{t("statement.columns.share")}</th>
            </tr>
          </thead>
          <tbody>
            {s.by_service.map((r) => (
              <tr key={r.service.id} className="border-b border-border align-top">
                <td className="py-1 pe-2">{names.name(r.service)}</td>
                <td className="py-1 pe-2 text-end tabular">{r.units}</td>
                <td className="py-1 pe-2 text-end">
                  <MoneyText value={r.base_amount} currency={false} />
                </td>
                <td className="py-1 text-end">
                  <MoneyText value={r.share} currency={false} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="ms-auto grid w-full max-w-80 gap-0.5 border-t border-border pt-2">
        {totals.map((row) => (
          <div key={row.key} className="flex items-baseline justify-between gap-2">
            <dt className="text-muted">{row.label}</dt>
            <dd>
              <MoneyText value={row.value} />
            </dd>
          </div>
        ))}
        <div className="flex items-baseline justify-between gap-2 font-semibold">
          <dt>{t("statement.due")}</dt>
          <dd>
            <MoneyText value={s.amount_due} />
          </dd>
        </div>
        {s.carried_out !== "0.00" ? (
          <div className="flex items-baseline justify-between gap-2">
            <dt className="text-muted">{t("statement.carriedOut")}</dt>
            <dd>
              <MoneyText value={s.carried_out} />
            </dd>
          </div>
        ) : null}
      </dl>
      <div className="mt-6 grid gap-6 sm:grid-cols-3">
        {SIGNATURES.map((key) => (
          <p key={key} className="border-t border-border pt-1 text-xs text-muted">
            {t(`print.${key}`)}
          </p>
        ))}
      </div>
    </div>
  );
}

export function StatementPrintPage({ scope }: { scope: Scope }) {
  const { t } = useTranslation(["doctorshares", "common", "errors"]);
  const translateError = useTranslateError();
  const { statementId } = useParams({ strict: false });
  const params = { statementId: String(statementId) };
  const data = useStatement(scope, Number(statementId));
  const back = (
    <>
      <ArrowBack aria-hidden="true" />
      {t("print.back")}
    </>
  );
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <style>{PAGE_RULE}</style>
      <PageHeader
        title={t("print.title")}
        className="print:hidden"
        actions={
          <>
            <Button asChild variant="outline">
              {scope === "mine" ? (
                <Link to="/my-statements/$statementId" params={params}>
                  {back}
                </Link>
              ) : (
                <Link to="/doctor-shares/$statementId" params={params}>
                  {back}
                </Link>
              )}
            </Button>
            <Button
              onClick={() => {
                window.print();
              }}
            >
              <Printer aria-hidden="true" />
              {t("common:actions.print")}
            </Button>
          </>
        }
      />
      {data.isPending ? (
        <Skeleton className="mx-auto h-96 w-full max-w-[210mm]" />
      ) : data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <div className="flex min-w-0 justify-center">
          <article
            data-print-root
            data-print-format="a4"
            data-theme="light"
            className="w-full max-w-[210mm] min-w-0 bg-surface p-4 text-sm text-fg shadow-card md:p-10"
          >
            <StatementDocument s={data.data} />
          </article>
        </div>
      )}
    </div>
  );
}
