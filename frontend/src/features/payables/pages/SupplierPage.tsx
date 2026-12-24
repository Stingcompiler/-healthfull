import { Link, useNavigate, useParams } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { Banknote, FilePlus2, Printer, Undo2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Can } from "@/components/Can";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DataTable, type DataTableRowAction } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { PAGE_SIZE, useReverseOpening, useSpendAdvance, useSupplierAccount, useSupplierEntries } from "../api";
import { OpeningDialog } from "../components/OpeningDialog";
import { AgingTiles } from "../components/VoucherBits";
import { VoucherDialog } from "../components/VoucherDialog";
import type { SupplierAccount, SupplierAccountEntry, SupplierOpenItem } from "../types";

/** One supplier: what is owed and since when, and every line of the account. */
export function SupplierPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const { supplierId } = useParams({ strict: false });
  const id = Number(supplierId);
  const data = useSupplierAccount(id);
  if (data.isPending)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  if (data.isError)
    return (
      <AlertCard variant="danger" title={t("errors:title")}>
        {translateError(data.error)}
      </AlertCard>
    );
  return <Account key={id} account={data.data} />;
}

function Account({ account: a }: { account: SupplierAccount }) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  const navigate = useNavigate();
  const spend = useSpendAdvance();
  const [paying, setPaying] = useState(false);
  const [opening, setOpening] = useState(false);
  const started = a.started_at !== null;
  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="supplier-account">
      <PageHeader
        eyebrow={
          <Link to="/payables" className="hover:underline">
            {t("title")}
          </Link>
        }
        title={names.name(a.supplier)}
        description={
          a.phone ? (
            <bdi dir="ltr" className="num">
              {a.phone}
            </bdi>
          ) : undefined
        }
        actions={
          <>
            <Button asChild variant="outline">
              <Link to="/payables/suppliers/$supplierId/print" params={{ supplierId: String(a.supplier.id) }}>
                <Printer aria-hidden="true" />
                {t("print.action")}
              </Link>
            </Button>
            {started ? (
              <Can permission="payables.record">
                <Button
                  variant="outline"
                  data-testid="add-opening"
                  onClick={() => {
                    setOpening(true);
                  }}
                >
                  <FilePlus2 aria-hidden="true" />
                  {t("opening.action")}
                </Button>
                <Button
                  data-testid="pay-supplier"
                  onClick={() => {
                    setPaying(true);
                  }}
                >
                  <Banknote aria-hidden="true" />
                  {t("supplier.pay")}
                </Button>
              </Can>
            ) : null}
          </>
        }
      />
      {started ? null : (
        <AlertCard variant="info" title={t("start.title")}>
          {t("start.hint")}
        </AlertCard>
      )}
      <AmountTiles
        testId="supplier-totals"
        tiles={[
          { key: "owed", label: t("suppliers.owed"), value: a.owed, strong: true },
          { key: "advance", label: t("suppliers.advance"), value: a.advance },
          { key: "promised", label: t("supplier.promised"), value: a.promised },
        ]}
      />
      <AgingTiles aging={a.aging} testId="supplier-aging" />
      {a.debts.length > 0 && a.advances.length > 0 ? (
        <AlertCard
          variant="info"
          title={t("supplier.advanceOpen")}
          action={
            <Can permission="payables.record">
              <ConfirmDialog
                trigger={
                  <Button size="sm" variant="outline" data-testid="use-advance">
                    {t("supplier.useAdvance")}
                  </Button>
                }
                title={t("supplier.useAdvance")}
                description={t("supplier.useAdvanceHint")}
                confirmLabel={t("supplier.useAdvance")}
                onConfirm={async () => {
                  await spend.mutateAsync(a.supplier.id);
                }}
              />
            </Can>
          }
        >
          {t("supplier.useAdvanceHint")}
        </AlertCard>
      ) : null}
      <OpenDebts debts={a.debts} />
      <Entries supplierId={a.supplier.id} />
      {opening ? (
        <OpeningDialog
          supplierId={a.supplier.id}
          onClose={() => {
            setOpening(false);
          }}
        />
      ) : null}
      <VoucherDialog
        subject={paying ? { kind: "supplier", account: a } : null}
        onClose={() => {
          setPaying(false);
        }}
        onCreated={(v) => void navigate({ to: "/payables/vouchers/$voucherId", params: { voucherId: String(v.id) } })}
      />
    </div>
  );
}

/** The document behind a line; an opening balance has only its kind. */
function DocumentText({
  kind,
  number,
  invoiceNo,
}: {
  kind: SupplierOpenItem["kind"];
  number: string;
  invoiceNo: string;
}) {
  const { t } = useTranslation("payables");
  return (
    <span className="flex min-w-0 flex-col">
      <span className="font-medium">
        {t(`entry.${kind}`)} {number ? <bdi className="num">{number}</bdi> : null}
      </span>
      {invoiceNo ? (
        <span className="text-xs text-muted">
          {t("supplier.invoiceNo")} <bdi className="num break-all">{invoiceNo}</bdi>
        </span>
      ) : null}
    </span>
  );
}

function OpenDebts({ debts }: { debts: readonly SupplierOpenItem[] }) {
  const { t } = useTranslation("payables");
  const columns = useMemo<ColumnDef<SupplierOpenItem>[]>(
    () => [
      {
        id: "document",
        header: t("supplier.columns.document"),
        meta: { label: t("supplier.columns.document"), className: "min-w-48 whitespace-normal" },
        cell: ({ row: { original: r } }) => (
          <DocumentText kind={r.kind} number={r.document} invoiceNo={r.supplier_invoice_no} />
        ),
      },
      {
        id: "dated",
        header: t("supplier.columns.dated"),
        meta: { label: t("supplier.columns.dated") },
        cell: ({ row }) => <DateText value={row.original.dated} />,
      },
      {
        id: "days",
        header: t("supplier.columns.age"),
        meta: { label: t("supplier.columns.age"), align: "end" },
        cell: ({ row }) => t("suppliers.days", { count: row.original.days }),
      },
      {
        id: "amount",
        header: t("supplier.columns.amount"),
        meta: { label: t("supplier.columns.amount"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.amount} currency={false} />,
      },
      {
        id: "open",
        header: t("supplier.columns.open"),
        meta: { label: t("supplier.columns.open"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.open} currency={false} className="font-semibold" />,
      },
      {
        id: "promised",
        header: t("supplier.promised"),
        meta: { label: t("supplier.promised"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.promised} currency={false} />,
      },
    ],
    [t],
  );
  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">{t("supplier.debts")}</h2>
      <DataTable
        columns={columns}
        data={debts}
        getRowId={(r) => String(r.id)}
        caption={t("supplier.debts")}
        minTableWidth={760}
        emptyState={<EmptyState bare size="compact" title={t("supplier.noDebts")} />}
        renderCard={(r) => (
          <div className="card-surface flex flex-col gap-1 p-4 text-sm" data-testid="debt-row">
            <div className="flex items-start justify-between gap-3">
              <DocumentText kind={r.kind} number={r.document} invoiceNo={r.supplier_invoice_no} />
              <MoneyText value={r.open} currency={false} className="shrink-0 font-semibold" />
            </div>
            <span className="text-muted">
              <DateText value={r.dated} /> · {t("suppliers.days", { count: r.days })}
            </span>
            {r.open === r.amount ? null : (
              <span className="text-muted">
                {t("supplier.columns.amount")} <MoneyText value={r.amount} currency={false} />
              </span>
            )}
            {r.promised === "0.00" ? null : (
              <span className="text-warning-fg">
                {t("supplier.promised")} <MoneyText value={r.promised} currency={false} />
              </span>
            )}
          </div>
        )}
      />
    </section>
  );
}

function Entries({ supplierId }: { supplierId: number }) {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const navigate = useNavigate();
  const canApprove = usePermission("payables.approve");
  const [page, setPage] = useState(1);
  const entries = useSupplierEntries(supplierId, page);
  const reverse = useReverseOpening();
  const [reversing, setReversing] = useState<SupplierAccountEntry | null>(null);

  const actions = (e: SupplierAccountEntry): DataTableRowAction[] => {
    const out: DataTableRowAction[] = [];
    const voucherId = e.voucher_id;
    if (voucherId !== null)
      out.push({
        label: t("supplier.openVoucher"),
        onSelect: () =>
          void navigate({ to: "/payables/vouchers/$voucherId", params: { voucherId: String(voucherId) } }),
      });
    if (canApprove && e.reversible)
      out.push({
        label: t("opening.reverse"),
        icon: <Undo2 className="rtl:-scale-x-100" />,
        destructive: true,
        onSelect: () => {
          setReversing(e);
        },
      });
    return out;
  };

  const columns = useMemo<ColumnDef<SupplierAccountEntry>[]>(
    () => [
      {
        id: "recorded",
        header: t("supplier.columns.recorded"),
        meta: { label: t("supplier.columns.recorded") },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <DateText value={row.original.recorded_at} format="datetime" />
            <span className="text-xs text-muted">{names.person(row.original.recorded_by)}</span>
          </span>
        ),
      },
      {
        id: "document",
        header: t("supplier.columns.document"),
        meta: { label: t("supplier.columns.document"), className: "min-w-56 whitespace-normal" },
        cell: ({ row: { original: r } }) => (
          <span className="flex flex-col">
            <DocumentText kind={r.kind} number={r.document} invoiceNo={r.supplier_invoice_no} />
            {r.note ? <span className="text-xs break-words text-muted">{r.note}</span> : null}
            {r.reversed ? <span className="text-xs text-danger-fg">{t("status.reversed")}</span> : null}
          </span>
        ),
      },
      {
        id: "amount",
        header: t("supplier.columns.change"),
        meta: { label: t("supplier.columns.change"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.amount} currency={false} signed />,
      },
      {
        id: "balance",
        header: t("supplier.columns.balance"),
        meta: { label: t("supplier.columns.balance"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.balance} currency={false} className="font-semibold" />,
      },
    ],
    [t, names],
  );

  return (
    <section className="flex min-w-0 flex-col gap-2">
      <h2 className="text-base font-semibold">{t("supplier.account")}</h2>
      {entries.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(entries.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={entries.data?.items ?? []}
          loading={entries.isPending}
          getRowId={(r) => String(r.id)}
          caption={t("supplier.account")}
          rowActions={actions}
          serverPagination={{ page, pageSize: PAGE_SIZE, count: entries.data?.count ?? 0, onPageChange: setPage }}
          minTableWidth={760}
          emptyState={<EmptyState bare size="compact" title={t("supplier.noEntries")} />}
          renderCard={(r, ctx) => (
            <div className="card-surface flex flex-col gap-1 p-4 text-sm" data-testid="entry-row">
              <div className="flex items-start justify-between gap-2">
                <DocumentText kind={r.kind} number={r.document} invoiceNo={r.supplier_invoice_no} />
                {ctx.actions}
              </div>
              {r.note ? <span className="break-words text-muted">{r.note}</span> : null}
              {r.reversed ? <span className="text-danger-fg">{t("status.reversed")}</span> : null}
              <span className="text-muted">
                <DateText value={r.recorded_at} format="datetime" /> · {names.person(r.recorded_by)}
              </span>
              <span className="flex flex-wrap items-baseline justify-between gap-2">
                <MoneyText value={r.amount} currency={false} signed className="font-semibold" />
                <span className="text-muted">
                  {t("supplier.columns.balance")} <MoneyText value={r.balance} currency={false} />
                </span>
              </span>
            </div>
          )}
        />
      )}
      <ReasonDialog
        open={reversing !== null}
        onOpenChange={(open) => {
          if (!open) setReversing(null);
        }}
        title={t("opening.reverseTitle")}
        description={t("opening.reverseHint")}
        reasons={[]}
        destructive
        confirmLabel={t("opening.reverse")}
        onSubmit={async ({ note }) => {
          if (reversing) await reverse.mutateAsync({ entryId: reversing.id, reason: note });
        }}
      />
    </section>
  );
}
