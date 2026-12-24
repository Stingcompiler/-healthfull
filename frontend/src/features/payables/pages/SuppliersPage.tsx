import { useNavigate } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { Truck } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Can } from "@/components/Can";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DataTable, DataTableOpenButton } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { useTranslateError } from "@/lib/api/translate-error";

import { useStartAccounts, useSupplierAccounts } from "../api";
import { PayablesNav } from "../components/PayablesNav";
import { AgingTiles, MoneyFact } from "../components/VoucherBits";
import type { SupplierRow } from "../types";

/** The accounts have not started: receipts owe nobody until a manager says so. */
function StartCard() {
  const { t } = useTranslation("payables");
  const start = useStartAccounts();
  return (
    <AlertCard
      variant="info"
      title={t("start.title")}
      action={
        <Can permission="payables.manage">
          <ConfirmDialog
            trigger={
              <Button size="sm" data-testid="start-accounts">
                {t("start.action")}
              </Button>
            }
            title={t("start.confirmTitle")}
            description={t("start.confirmHint")}
            confirmLabel={t("start.action")}
            onConfirm={async () => {
              await start.mutateAsync();
            }}
          />
        </Can>
      }
    >
      {t("start.hint")}
    </AlertCard>
  );
}

/** What the center owes each supplier, by age (FEATURES 8.16). */
export function SuppliersPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const navigate = useNavigate();
  const data = useSupplierAccounts();
  const seen = data.data;

  const columns = useMemo<ColumnDef<SupplierRow>[]>(() => {
    const amount = (id: string, value: (row: SupplierRow) => string, strong = false): ColumnDef<SupplierRow> => {
      const label = t(`suppliers.columns.${id as "owed"}`);
      return {
        id,
        header: label,
        meta: { label, align: "end" },
        cell: ({ row }) => (
          <MoneyText value={value(row.original)} currency={false} className={strong ? "font-semibold" : undefined} />
        ),
      };
    };
    return [
      {
        id: "supplier",
        header: t("suppliers.columns.supplier"),
        meta: { label: t("suppliers.columns.supplier"), className: "min-w-48 whitespace-normal" },
        cell: ({ row }) => names.name(row.original.supplier),
      },
      amount("owed", (r) => r.owed, true),
      amount("over60", (r) => r.aging.days_61_90),
      amount("over90", (r) => r.aging.days_over_90),
      amount("advance", (r) => r.advance),
      {
        id: "oldest",
        header: t("suppliers.columns.oldest"),
        meta: { label: t("suppliers.columns.oldest"), align: "end" },
        cell: ({ row }) =>
          row.original.oldest_days === null ? null : (
            <span className="num">{t("suppliers.days", { count: row.original.oldest_days })}</span>
          ),
      },
    ];
  }, [t, names]);

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("title")} description={t("description")} />
      <PayablesNav />
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <>
          {seen?.started_at === null ? <StartCard /> : null}
          {seen?.started_at ? (
            <>
              <AmountTiles
                testId="suppliers-totals"
                tiles={[
                  { key: "owed", label: t("suppliers.owed"), value: seen.owed, strong: true },
                  { key: "advance", label: t("suppliers.advance"), value: seen.advance },
                ]}
              />
              <section className="flex min-w-0 flex-col gap-2">
                <h2 className="text-base font-semibold">{t("aging.title")}</h2>
                <AgingTiles aging={seen.aging} testId="suppliers-aging" />
                <p className="text-sm text-muted">
                  {t("suppliers.since")} <DateText value={seen.started_at} />. {t("suppliers.sinceHint")}
                </p>
              </section>
            </>
          ) : null}
          <DataTable
            columns={columns}
            data={seen?.suppliers ?? []}
            loading={data.isPending}
            getRowId={(r) => String(r.supplier.id)}
            caption={t("title")}
            onRowClick={(r) =>
              void navigate({
                to: "/payables/suppliers/$supplierId",
                params: { supplierId: String(r.supplier.id) },
              })
            }
            rowLabel={(r) => t("suppliers.open", { name: names.name(r.supplier) })}
            minTableWidth={820}
            emptyState={<EmptyState bare size="compact" icon={<Truck />} title={t("suppliers.empty")} />}
            renderCard={(r, ctx) => (
              <div className="card-surface relative flex flex-col gap-2 p-4" data-testid="supplier-row">
                <div className="flex items-start justify-between gap-3">
                  {ctx.open ? (
                    <DataTableOpenButton onOpen={ctx.open} label={ctx.openLabel}>
                      <span className="font-semibold">{names.name(r.supplier)}</span>
                    </DataTableOpenButton>
                  ) : null}
                  <MoneyText value={r.owed} currency={false} className="shrink-0 font-semibold" />
                </div>
                {r.owed === "0.00" && r.advance === "0.00" ? null : (
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
                    <MoneyFact label={t("suppliers.columns.over60")} value={r.aging.days_61_90} />
                    <MoneyFact label={t("suppliers.columns.over90")} value={r.aging.days_over_90} />
                    {r.advance === "0.00" ? null : (
                      <MoneyFact label={t("suppliers.columns.advance")} value={r.advance} />
                    )}
                  </dl>
                )}
              </div>
            )}
          />
        </>
      )}
    </div>
  );
}
