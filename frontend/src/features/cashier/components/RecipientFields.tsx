import type { Control, FieldPath, FieldValues } from "react-hook-form";
import { useTranslation } from "react-i18next";

import { TextareaField, TextField } from "@/components/form";

import type { RefundRecipientIn } from "../types";

/** Whose account a refund by bank transfer goes to (FEATURES 6.14). */
export function RecipientFields<T extends FieldValues>({
  control,
  name,
  explain,
}: {
  control: Control<T>;
  /** The form field holding the recipient. */
  name: "recipient";
  /** The name is not the payer's: ask whose account it is. */
  explain: boolean;
}) {
  const { t } = useTranslation("cashier");
  const at = (field: keyof RefundRecipientIn) => `${name}.${field}` as FieldPath<T>;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <TextField
        control={control}
        name={at("name")}
        label={t("refunds.recipient.name")}
        maxLength={200}
        autoComplete="off"
        className="sm:col-span-2"
        required
      />
      <TextField
        control={control}
        name={at("bank_name")}
        label={t("refunds.recipient.bank")}
        maxLength={100}
        autoComplete="off"
        required
      />
      <TextField
        control={control}
        name={at("account")}
        label={t("refunds.recipient.account")}
        dir="ltr"
        maxLength={60}
        autoComplete="off"
        required
      />
      {explain ? (
        <TextareaField
          control={control}
          name={at("explanation")}
          label={t("refunds.recipient.explanation")}
          rows={2}
          maxLength={300}
          className="sm:col-span-2"
          required
        />
      ) : null}
    </div>
  );
}
