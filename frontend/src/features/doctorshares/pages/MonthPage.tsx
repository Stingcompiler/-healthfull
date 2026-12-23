import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { FileStack, RefreshCw } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Can } from "@/components/Can";
import { DataTable, DataTableOpenButton } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { centerToday } from "@/features/patients/lib";
import { useTranslateError } from "@/lib/api/translate-error";

import { usePrepareStatements, useShareMonth } from "../api";
import { MonthStepper, MonthText } from "../components/MonthStepper";
import { SharesNav } from "../components/SharesNav";
import { StatementBadge } from "../components/Terms";
import { monthOf, shiftMonth, type MonthSearch } from "../lib/months";
import { useShareNames } from "../lib/names";
import type { ShareMonthRow } from "../types";

/** The month that is over: the one whose statements are being prepared now. */
const lastMonth = () => shiftMonth(monthOf(centerToday()), -1);

function RowState({ row }: { row: ShareMonthRow }) {
  const { t } = useTranslation("doctorshares");
  if (row.statement) return <StatementBadge status={row.statement.status} />;
  if (row.draft_month)
    return (
      <span className="text-sm whitespace-normal text-warning-fg">
        {t("month.draftElsewhere")} <MonthText month={row.draft_month} />
      </span>
    );
  return <span className="text-sm text-muted">{t("month.nothing")}</span>;
}

/** The doctors' statements of a month, and what is owed to each doctor (FEATURES 12.12). */
export function MonthPage() {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const navigate = useNavigate();
  const search: MonthSearch = useSearch({ strict: false });
  const month = search.month ?? lastMonth();
  const data = useShareMonth(month);
  const prepare = usePrepareStatements();
  const seen = data.data;

  const open = (row: ShareMonthRow) => {
    if (row.statement)
      void navigate({ to: "/doctor-shares/$statementId", params: { statementId: String(row.statement.id) } });
    else if (row.draft_month) void navigate({ to: "/doctor-shares", search: { month: row.draft_month } });
  };

  const columns = useMemo<ColumnDef<ShareMonthRow>[]>(
    () => [
      {
        id: "doctor",
        header: t("month.columns.doctor"),
        meta: { label: t("month.columns.doctor"), className: "whitespace-normal" },
        cell: ({ row }) => names.name(row.original.doctor),
      },
      {
        id: "status",
        header: t("month.columns.status"),
        meta: { label: t("month.columns.status") },
        cell: ({ row }) => <RowState row={row.original} />,
      },
      {
        id: "shares",
        header: t("month.columns.shares"),
        meta: { label: t("month.columns.shares"), align: "end" },
        cell: ({ row }) =>
          row.original.statement ? (
            <MoneyText value={row.original.statement.lines_total} currency={false} toneNegative />
          ) : null,
      },
      {
        id: "due",
        header: t("month.columns.due"),
        meta: { label: t("month.columns.due"), align: "end" },
        cell: ({ row }) =>
          row.original.statement ? (
            <MoneyText value={row.original.statement.amount_due} currency={false} className="font-semibold" />
          ) : null,
      },
      {
        id: "balance",
        header: t("month.columns.balance"),
        meta: { label: t("month.columns.balance"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.balance} currency={false} toneNegative />,
      },
    ],
    [t, names],
  );

  const error = prepare.error ?? data.error;
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <Can permission="doctor_shares.prepare">
            <Button
              loading={prepare.isPending}
              disabled={!seen?.has_rules}
              data-testid="prepare-statements"
              onClick={() => {
                prepare.mutate({ month });
              }}
            >
              <RefreshCw aria-hidden="true" />
              {t("month.prepare")}
            </Button>
          </Can>
        }
      />
      <SharesNav />
      <MonthStepper
        month={month}
        onChange={(next) => {
          prepare.reset();
          void navigate({ to: "/doctor-shares", search: { month: next } });
        }}
      />
      {error ? (
        <AlertCard variant="danger" title={t("errors:title")} live>
          {translateError(error)}
        </AlertCard>
      ) : null}
      {seen && seen.unassigned_count > 0 ? (
        <AlertCard
          variant="warning"
          title={t("month.unassigned", { count: seen.unassigned_count })}
          action={
            <Button asChild variant="outline" size="sm">
              <Link to="/doctor-shares/unassigned" search={{ month }} data-testid="open-unassigned">
                {t("month.openUnassigned")}
              </Link>
            </Button>
          }
        >
          {t("month.unassignedHint")}
        </AlertCard>
      ) : null}
      {seen && !seen.has_rules && seen.rows.length === 0 ? (
        <EmptyState
          title={t("month.noRules")}
          description={t("month.noRulesHint")}
          action={
            <Button asChild variant="outline">
              <Link to="/doctor-shares/rules">{t("month.openRules")}</Link>
            </Button>
          }
        />
      ) : data.isError ? null : (
        <>
          {seen && seen.rows.length > 0 ? (
            <AmountTiles
              testId="month-totals"
              tiles={[
                { key: "shares", label: t("month.columns.shares"), value: seen.shares_total },
                { key: "due", label: t("month.columns.due"), value: seen.due_total, strong: true },
              ]}
            />
          ) : null}
          <DataTable
            columns={columns}
            data={seen?.rows ?? []}
            loading={data.isPending}
            getRowId={(r) => String(r.doctor.id)}
            caption={t("title")}
            onRowClick={open}
            rowLabel={(r) => t("month.open", { doctor: names.name(r.doctor) })}
            minTableWidth={760}
            emptyState={
              <EmptyState
                bare
                size="compact"
                icon={<FileStack />}
                title={t("month.empty")}
                description={t("month.emptyHint")}
              />
            }
            renderCard={(r, ctx) => (
              <div className="card-surface relative flex flex-col gap-2 p-4" data-testid="share-row">
                <div className="flex items-start justify-between gap-2">
                  {ctx.open ? (
                    <DataTableOpenButton onOpen={ctx.open} label={ctx.openLabel}>
                      <span className="font-semibold">{names.name(r.doctor)}</span>
                    </DataTableOpenButton>
                  ) : (
                    <span className="font-semibold">{names.name(r.doctor)}</span>
                  )}
                  <RowState row={r} />
                </div>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
                  {r.statement ? (
                    <div className="flex flex-col">
                      <dt className="text-xs text-muted">{t("month.columns.due")}</dt>
                      <dd>
                        <MoneyText value={r.statement.amount_due} currency={false} className="font-semibold" />
                      </dd>
                    </div>
                  ) : null}
                  <div className="flex flex-col">
                    <dt className="text-xs text-muted">{t("month.columns.balance")}</dt>
                    <dd>
                      <MoneyText value={r.balance} currency={false} toneNegative />
                    </dd>
                  </div>
                </dl>
              </div>
            )}
          />
        </>
      )}
    </div>
  );
}
