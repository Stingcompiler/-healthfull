import type { Control, FieldPath, FieldValues } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { SelectField, TextField } from "@/components/form";
import { DateField } from "@/features/admin/components/DateField";
import { useShareNames } from "@/features/doctorshares/lib/names";

import type { PayableOptions } from "../types";

/** The bank, the reference of the transfer and its day: what a payment by the bank records. */
export function TransferFields<T extends FieldValues>({
  control,
  bank,
  reference,
  date,
  banks,
}: {
  control: Control<T>;
  bank: FieldPath<T>;
  reference: FieldPath<T>;
  date: FieldPath<T>;
  banks: PayableOptions["banks"];
}) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <SelectField
        control={control}
        name={bank}
        label={t("transfer.bank")}
        placeholder={t("transfer.bankPlaceholder")}
        options={banks.map((b) => ({ value: b.code, label: names.name(b) }))}
        required
      />
      <TextField
        control={control}
        name={reference}
        label={t("transfer.reference")}
        dir="ltr"
        maxLength={100}
        required
      />
      <DateField control={control} name={date} label={t("transfer.date")} />
    </div>
  );
}
