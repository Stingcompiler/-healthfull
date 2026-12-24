import { useId } from "react";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { MoneyText } from "@/components/MoneyText";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { subtractAmounts } from "@/features/cashier/lib/money";

import type { SupplierOpenItem } from "../types";

/** The amount to pay of each chosen debt, by its id. */
export type ChosenDebts = Readonly<Record<number, string>>;

/** Chooses which receipts a payment settles, and how much of each. */
export function DebtPicker({
  debts,
  chosen,
  onChange,
  total,
}: {
  debts: readonly SupplierOpenItem[];
  chosen: ChosenDebts;
  onChange: (next: ChosenDebts) => void;
  total: string;
}) {
  const { t } = useTranslation("payables");
  const id = useId();
  return (
    <fieldset className="grid min-w-0 gap-2" data-testid="debt-picker">
      <legend className="mb-1 text-sm font-medium">{t("voucher.debts")}</legend>
      {debts.map((debt) => {
        const free = subtractAmounts(debt.open, debt.promised) ?? "0.00";
        const amount = chosen[debt.id];
        const taken = free === "0.00";
        const label = debt.document || t(`entry.${debt.kind}`);
        return (
          <div key={debt.id} className="grid gap-2 rounded-control border border-border p-3" data-testid="debt-option">
            <div className="flex min-w-0 items-start gap-3">
              <Checkbox
                id={`${id}-${String(debt.id)}`}
                className="mt-1"
                checked={amount !== undefined}
                disabled={taken}
                onCheckedChange={(on) => {
                  const next = { ...chosen };
                  if (on === true) next[debt.id] = free;
                  // eslint-disable-next-line @typescript-eslint/no-dynamic-delete -- a copy keyed by id
                  else delete next[debt.id];
                  onChange(next);
                }}
              />
              <label htmlFor={`${id}-${String(debt.id)}`} className="flex min-w-0 flex-1 flex-col text-sm">
                <bdi className="self-start num font-medium">{label}</bdi>
                <DateText value={debt.dated} className="text-muted" />
                {debt.supplier_invoice_no ? (
                  <bdi className="self-start num break-all text-muted">{debt.supplier_invoice_no}</bdi>
                ) : null}
                {taken ? <span className="text-warning-fg">{t("voucher.debtTaken")}</span> : null}
              </label>
              <MoneyText value={free} currency={false} className="shrink-0 font-semibold" />
            </div>
            {amount === undefined ? null : (
              <Input
                value={amount}
                inputMode="decimal"
                dir="ltr"
                aria-label={t("voucher.payOf", { document: label })}
                data-testid="debt-amount"
                onChange={(e) => {
                  onChange({ ...chosen, [debt.id]: e.target.value });
                }}
              />
            )}
          </div>
        );
      })}
      <p className="flex items-baseline justify-between gap-2 text-sm font-semibold">
        <span>{t("voucher.total")}</span>
        <MoneyText value={total} />
      </p>
    </fieldset>
  );
}
