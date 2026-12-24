import type { ColumnDef } from "@tanstack/react-table";
import { ReceiptText } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import { DataTable, DataTableOpenButton, type DataTableProps, type DataTableRowAction } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { useShareNames } from "@/features/doctorshares/lib/names";

import type { Voucher } from "../types";
import { VoucherBadge, VoucherSubject } from "./VoucherBits";

/** Vouchers as a table, or as cards on a phone. */
export function VoucherList({
  vouchers,
  caption,
  empty,
  loading,
  onOpen,
  actions,
  serverPagination,
}: {
  vouchers: readonly Voucher[];
  caption: string;
  empty: string;
  loading?: boolean;
  onOpen?: (voucher: Voucher) => void;
  actions?: (voucher: Voucher) => DataTableRowAction[];
  serverPagination?: DataTableProps<Voucher>["serverPagination"];
}) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  const columns = useMemo<ColumnDef<Voucher>[]>(
    () => [
      {
        id: "number",
        header: t("vouchers.columns.number"),
        meta: { label: t("vouchers.columns.number") },
        cell: ({ row }) => (
          <span className="flex flex-col items-start gap-1">
            <bdi className="num font-medium">{row.original.number}</bdi>
            <VoucherBadge voucher={row.original} />
          </span>
        ),
      },
      {
        id: "for",
        header: t("vouchers.columns.for"),
        meta: { label: t("vouchers.columns.for"), className: "min-w-64 whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex min-w-0 flex-col">
            <span className="font-medium break-words">{row.original.payee}</span>
            <span className="text-xs break-words text-muted">
              <VoucherSubject voucher={row.original} /> · {row.original.description}
            </span>
          </span>
        ),
      },
      {
        id: "requested",
        header: t("vouchers.columns.requested"),
        meta: { label: t("vouchers.columns.requested") },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{names.person(row.original.requested_by)}</span>
            <DateText value={row.original.requested_at} format="datetime" className="text-xs text-muted" />
          </span>
        ),
      },
      {
        id: "route",
        header: t("vouchers.columns.route"),
        meta: { label: t("vouchers.columns.route") },
        cell: ({ row }) => t(`route.${row.original.route}`),
      },
      {
        id: "amount",
        header: t("vouchers.columns.amount"),
        meta: { label: t("vouchers.columns.amount"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.amount} currency={false} className="font-semibold" />,
      },
    ],
    [t, names],
  );
  return (
    <DataTable
      columns={columns}
      data={vouchers}
      loading={loading}
      getRowId={(v) => String(v.id)}
      caption={caption}
      onRowClick={onOpen}
      rowLabel={(v) => t("vouchers.open", { number: v.number })}
      rowActions={actions}
      serverPagination={serverPagination}
      minTableWidth={860}
      emptyState={<EmptyState bare size="compact" icon={<ReceiptText />} title={empty} />}
      renderCard={(v, ctx) => (
        <div className="card-surface relative flex flex-col gap-2 p-4" data-testid="voucher-row">
          <div className="flex items-start justify-between gap-2">
            <span className="flex min-w-0 flex-col items-start gap-1">
              {ctx.open ? (
                <DataTableOpenButton onOpen={ctx.open} label={ctx.openLabel} className="font-semibold">
                  <bdi className="num">{v.number}</bdi>
                </DataTableOpenButton>
              ) : (
                <bdi className="num font-semibold">{v.number}</bdi>
              )}
              <VoucherBadge voucher={v} />
            </span>
            {ctx.actions}
          </div>
          <span className="font-medium break-words">{v.payee}</span>
          <span className="text-sm break-words text-muted">
            <VoucherSubject voucher={v} /> · {v.description}
          </span>
          <span className="flex flex-wrap items-baseline justify-between gap-2">
            <MoneyText value={v.amount} className="text-base font-semibold" />
            <span className="text-sm text-muted">{t(`route.${v.route}`)}</span>
          </span>
          <span className="text-xs text-muted">
            {names.person(v.requested_by)} · <DateText value={v.requested_at} format="datetime" />
          </span>
        </div>
      )}
    />
  );
}
