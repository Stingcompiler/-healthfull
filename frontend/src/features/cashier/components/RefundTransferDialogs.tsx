import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { SelectField, TextField } from "@/components/form";
import { MoneyText } from "@/components/MoneyText";
import { DateField } from "@/features/admin/components/DateField";
import { FormDialog } from "@/features/admin/components/FormDialog";
import { vmsg } from "@/lib/validation";

import { useBanks, useChangeRefundMethod, useCompleteRefundTransfer } from "../api";
import { EMPTY_RECIPIENT, needsExplanation, recipientSchema } from "../lib/refunds";
import { useNames } from "../lib/use-names";
import type { Refund } from "../types";
import { RecipientFields } from "./RecipientFields";
import { RecipientText } from "./RefundWay";

/** The amount and the account it goes to, to copy into the bank's app. */
export function SendingFacts({ refund }: { refund: Refund }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 rounded-control bg-subtle px-3 py-2 text-sm">
      <div className="min-w-0 grow basis-56">
        <RecipientText refund={refund} />
      </div>
      <MoneyText value={refund.amount} className="text-base font-semibold" />
    </div>
  );
}

const sentSchema = z.object({
  bank: z.string().min(1, vmsg("validation.selectOption")),
  reference: z.string().trim().min(1, vmsg("validation.required")).max(100),
  transfer_date: z.string(),
});

/** The transfer was made: which bank, its reference and its day. Mounted only while open. */
export function CompleteTransferDialog({ refund, onClose }: { refund: Refund; onClose: () => void }) {
  const { t } = useTranslation("cashier");
  const names = useNames();
  const banks = useBanks();
  const complete = useCompleteRefundTransfer();
  const form = useForm<z.infer<typeof sentSchema>>({
    resolver: zodResolver(sentSchema),
    defaultValues: { bank: "", reference: "", transfer_date: "" },
  });
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("refunds.completeTitle", { number: refund.number })}
      description={t("refunds.completeDescription")}
      form={form}
      error={complete.error}
      submitLabel={t("refunds.complete")}
      onSubmit={async (v) => {
        try {
          await complete.mutateAsync({
            refundId: refund.id,
            body: { bank: v.bank, reference: v.reference, transfer_date: v.transfer_date || null },
          });
          onClose();
        } catch {
          // Shown by the dialog.
        }
      }}
    >
      <SendingFacts refund={refund} />
      <div className="grid gap-4 sm:grid-cols-2">
        <SelectField
          control={form.control}
          name="bank"
          label={t("refunds.sentFrom")}
          placeholder={t("refunds.sentFromPlaceholder")}
          options={(banks.data ?? []).map((b) => ({ value: b.code, label: names.name(b) }))}
          required
        />
        <TextField
          control={form.control}
          name="reference"
          label={t("refunds.reference")}
          dir="ltr"
          maxLength={100}
          required
        />
        <DateField
          control={form.control}
          name="transfer_date"
          label={t("refunds.transferDate")}
          description={t("refunds.transferDateHint")}
        />
      </div>
    </FormDialog>
  );
}

const methodSchema = z.object({ recipient: recipientSchema });

/** Replaces a cash refund by one sent to an account. Mounted only while open. */
export function ToTransferDialog({ refund, onClose }: { refund: Refund; onClose: () => void }) {
  const { t } = useTranslation("cashier");
  const change = useChangeRefundMethod();
  const [explain, setExplain] = useState(false);
  const form = useForm<z.infer<typeof methodSchema>>({
    resolver: zodResolver(methodSchema),
    defaultValues: { recipient: EMPTY_RECIPIENT },
  });
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("refunds.toTransferTitle", { number: refund.number })}
      description={t("refunds.changeDescription")}
      form={form}
      error={change.error}
      submitLabel={t("refunds.request")}
      onSubmit={async ({ recipient }) => {
        try {
          await change.mutateAsync({ refundId: refund.id, recipient });
          onClose();
        } catch (e) {
          if (needsExplanation(e)) setExplain(true);
        }
      }}
    >
      <p className="text-lg font-semibold">
        <MoneyText value={refund.amount} />
      </p>
      <RecipientFields control={form.control} name="recipient" explain={explain} />
    </FormDialog>
  );
}
