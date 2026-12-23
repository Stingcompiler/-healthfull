import { useNavigate } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DataTable, DataTableOpenButton } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { useTranslateError } from "@/lib/api/translate-error";
import { formatDate } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";

import { PAGE_SIZE, useMyStatements } from "../api";
import { MonthText } from "../components/MonthStepper";
import type { ShareStatement } from "../types";

/** A doctor's own approved statements, and nobody else's (`doctor_shares.view_own`). */
export function MyStatementsPage() {
  const { t } = useTranslation(["doctorshares", "errors"]);
  const language = useLanguage();
  const translateError = useTranslateError();
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const data = useMyStatements(page);
  const columns = useMemo<ColumnDef<ShareStatement>[]>(
    () => [
      {
        id: "month",
        header: t("month.label"),
        meta: { label: t("month.label") },
        cell: ({ row }) => <MonthText month={row.original.period_start} />,
      },
      {
        id: "number",
        header: t("statement.number"),
        meta: { label: t("statement.number") },
        cell: ({ row }) => <bdi className="num">{row.original.number}</bdi>,
      },
      {
        id: "shares",
        header: t("statement.shares"),
        meta: { label: t("statement.shares"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.lines_total} currency={false} toneNegative />,
      },
      {
        id: "due",
        header: t("statement.due"),
        meta: { label: t("statement.due"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.amount_due} currency={false} className="font-semibold" />,
      },
    ],
    [t],
  );
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("mine.title")} description={t("mine.description")} />
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={data.data?.items ?? []}
          loading={data.isPending}
          getRowId={(r) => String(r.id)}
          caption={t("mine.title")}
          onRowClick={(r) => {
            void navigate({ to: "/my-statements/$statementId", params: { statementId: String(r.id) } });
          }}
          rowLabel={(r) => t("mine.open", { month: formatDate(r.period_start, language, "month") })}
          serverPagination={{ page, pageSize: PAGE_SIZE, count: data.data?.count ?? 0, onPageChange: setPage }}
          minTableWidth={560}
          emptyState={<EmptyState bare size="compact" title={t("mine.empty")} description={t("mine.emptyHint")} />}
          renderCard={(r, ctx) => (
            <div
              className="card-surface relative flex items-start justify-between gap-3 p-4"
              data-testid="my-statement"
            >
              <span className="flex flex-col">
                {ctx.open ? (
                  <DataTableOpenButton onOpen={ctx.open} label={ctx.openLabel}>
                    <MonthText month={r.period_start} />
                  </DataTableOpenButton>
                ) : (
                  <MonthText month={r.period_start} />
                )}
                <bdi className="num text-sm text-muted">{r.number}</bdi>
              </span>
              <MoneyText value={r.amount_due} currency={false} className="font-semibold" />
            </div>
          )}
        />
      )}
    </div>
  );
}
