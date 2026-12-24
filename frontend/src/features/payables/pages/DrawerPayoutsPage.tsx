import { Banknote, Plus, XCircle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import type { DataTableRowAction } from "@/components/DataTable";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/button";
import { CashierNav } from "@/features/cashier/components/CashierNav";
import { useTranslateError } from "@/lib/api/translate-error";
import { useCurrentUser } from "@/lib/auth/hooks";

import { useDrawer, usePayFromDrawer, useWithdrawVoucher } from "../api";
import { DrawerExpenseDialog } from "../components/DrawerExpenseDialog";
import { VoucherList } from "../components/VoucherList";
import type { Voucher } from "../types";

/** Money a cashier pays out of the drawer: approved vouchers, and the cashier's own requests. */
export function DrawerPayoutsPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const me = useCurrentUser();
  const data = useDrawer();
  const pay = usePayFromDrawer();
  const withdraw = useWithdrawVoucher();
  const [adding, setAdding] = useState(false);
  const [paying, setPaying] = useState<Voucher | null>(null);
  const [withdrawing, setWithdrawing] = useState<Voucher | null>(null);
  const d = data.data;
  const hasShift = d?.shift_number != null;

  const payable = (v: Voucher): DataTableRowAction[] =>
    hasShift
      ? [
          {
            label: t("drawer.pay"),
            icon: <Banknote />,
            onSelect: () => {
              setPaying(v);
            },
          },
        ]
      : [];
  const mine = (v: Voucher): DataTableRowAction[] =>
    v.requested_by.id === me?.id && (v.status === "requested" || v.status === "approved")
      ? [
          {
            label: t("detail.withdraw"),
            icon: <XCircle />,
            destructive: true,
            onSelect: () => {
              setWithdrawing(v);
            },
          },
        ]
      : [];

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("drawer.title")}
        description={t("drawer.description")}
        actions={
          <Button
            data-testid="new-drawer-expense"
            disabled={!d}
            onClick={() => {
              setAdding(true);
            }}
          >
            <Plus aria-hidden="true" />
            {t("vouchers.newExpense")}
          </Button>
        }
      />
      <CashierNav />
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <>
          {d && !hasShift ? (
            <AlertCard variant="warning" title={t("drawer.noShift")}>
              {t("drawer.noShiftHint")}
            </AlertCard>
          ) : null}
          {d?.expected_cash != null ? (
            <p
              className="card-surface flex flex-wrap items-baseline justify-between gap-2 p-4"
              data-testid="drawer-cash"
            >
              <span className="text-sm text-muted">
                {t("drawer.expected")} <bdi className="num">{d.shift_number}</bdi>
              </span>
              <MoneyText value={d.expected_cash} className="text-lg font-bold" />
            </p>
          ) : null}
          <section className="flex min-w-0 flex-col gap-2" data-testid="drawer-to-pay">
            <h2 className="text-base font-semibold">{t("drawer.toPay")}</h2>
            <VoucherList
              vouchers={d?.to_pay ?? []}
              loading={data.isPending}
              caption={t("drawer.toPay")}
              empty={t("drawer.nothingToPay")}
              actions={payable}
            />
          </section>
          <section className="flex min-w-0 flex-col gap-2" data-testid="drawer-mine">
            <h2 className="text-base font-semibold">{t("drawer.mine")}</h2>
            <VoucherList
              vouchers={d?.mine ?? []}
              loading={data.isPending}
              caption={t("drawer.mine")}
              empty={t("drawer.noMine")}
              actions={mine}
            />
          </section>
        </>
      )}
      {adding && d ? (
        <DrawerExpenseDialog
          drawer={d}
          onClose={() => {
            setAdding(false);
          }}
        />
      ) : null}
      <ConfirmDialog
        open={paying !== null}
        onOpenChange={(open) => {
          if (!open) setPaying(null);
        }}
        title={t("detail.payTitle", { number: paying?.number ?? "" })}
        description={t("drawer.payHint")}
        confirmLabel={t("drawer.pay")}
        onConfirm={async () => {
          if (paying) await pay.mutateAsync(paying.id);
        }}
      >
        {paying ? (
          <p className="flex items-baseline justify-between gap-2 rounded-control border border-border p-3">
            <span className="min-w-0 text-sm break-words text-muted">{paying.payee}</span>
            <MoneyText value={paying.amount} className="shrink-0 font-bold" />
          </p>
        ) : null}
      </ConfirmDialog>
      <ReasonDialog
        open={withdrawing !== null}
        onOpenChange={(open) => {
          if (!open) setWithdrawing(null);
        }}
        title={t("detail.withdrawTitle", { number: withdrawing?.number ?? "" })}
        description={t("detail.rejectHint")}
        reasons={[]}
        destructive
        confirmLabel={t("detail.withdraw")}
        onSubmit={async ({ note }) => {
          if (withdrawing) await withdraw.mutateAsync({ voucherId: withdrawing.id, note });
        }}
      />
    </div>
  );
}
