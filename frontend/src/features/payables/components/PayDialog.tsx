import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { FormDialog } from "@/features/admin/components/FormDialog";
import { centerToday } from "@/features/patients/lib";
import { vmsg } from "@/lib/validation";

import { usePayableOptions, usePayVoucher } from "../api";
import type { VoucherDetail } from "../types";
import { TransferFields } from "./TransferFields";

const schema = z.object({
  bank: z.string().min(1, vmsg("validation.selectOption")),
  reference: z.string().trim().min(1, vmsg("validation.required")).max(100),
  date: z.string(),
});
type Values = z.infer<typeof schema>;

/** Records the bank transfer that pays an approved voucher. */
export function PayByBankDialog({ voucher, onClose }: { voucher: VoucherDetail; onClose: () => void }) {
  const { t } = useTranslation("payables");
  const options = usePayableOptions();
  const pay = usePayVoucher();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { bank: "", reference: "", date: centerToday() },
  });
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("detail.payTitle", { number: voucher.number })}
      description={t("detail.payBankHint")}
      form={form}
      error={error}
      submitLabel={t("detail.payBank")}
      onSubmit={async (v) => {
        setError(null);
        try {
          await pay.mutateAsync({
            voucherId: voucher.id,
            transfer: { bank: v.bank, reference: v.reference, transfer_date: v.date || null },
          });
          onClose();
        } catch (e) {
          setError(e);
        }
      }}
    >
      <TransferFields
        control={form.control}
        bank="bank"
        reference="reference"
        date="date"
        banks={options.data?.banks ?? []}
      />
    </FormDialog>
  );
}
