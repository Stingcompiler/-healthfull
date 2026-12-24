import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { SelectField, TextareaField, TextField } from "@/components/form";
import { SecondApproverFields } from "@/components/SecondApproverFields";
import { FormDialog } from "@/features/admin/components/FormDialog";
import { isPositiveAmount, normalizeAmountInput } from "@/features/cashier/lib/money";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { requiredString, vmsg } from "@/lib/validation";

import { useDrawerExpense } from "../api";
import type { Drawer } from "../types";

const schema = z
  .object({
    category: z.string().min(1, vmsg("validation.selectOption")),
    amount: z.string().trim().refine(isPositiveAmount, vmsg("payables:validation.amount")),
    payee: requiredString.max(200),
    description: requiredString.max(500),
    documentNo: z.string().trim().max(60),
    approveNow: z.boolean(),
    username: z.string().trim(),
    password: z.string(),
  })
  .superRefine((v, ctx) => {
    if (!v.approveNow) return;
    for (const path of ["username", "password"] as const)
      if (!v[path]) ctx.addIssue({ code: "custom", path: [path], message: vmsg("validation.required") });
  });
type Values = z.infer<typeof schema>;

/**
 * A cashier's expense. A manager at the desk approves it with their own login and the money
 * leaves the drawer at once; without one the request waits for them.
 */
export function DrawerExpenseDialog({ drawer, onClose }: { drawer: Drawer; onClose: () => void }) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  const save = useDrawerExpense();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      category: "",
      amount: "",
      payee: "",
      description: "",
      documentNo: "",
      approveNow: false,
      username: "",
      password: "",
    },
  });
  const approveNow = useWatch({ control: form.control, name: "approveNow" });
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("drawer.newTitle")}
      description={t("drawer.newHint")}
      form={form}
      error={error}
      submitLabel={t(approveNow ? "drawer.payNow" : "voucher.save")}
      onSubmit={async (v) => {
        setError(null);
        try {
          await save.mutateAsync({
            category_id: Number(v.category),
            amount: normalizeAmountInput(v.amount),
            payee: v.payee,
            description: v.description,
            document_no: v.documentNo,
            approver: v.approveNow ? { username: v.username, password: v.password } : null,
          });
          onClose();
        } catch (e) {
          setError(e);
        }
      }}
    >
      <SelectField
        control={form.control}
        name="category"
        label={t("voucher.category")}
        placeholder={t("voucher.categoryPlaceholder")}
        options={drawer.categories.map((c) => ({ value: String(c.id), label: names.name(c) }))}
        required
      />
      <TextField
        control={form.control}
        name="amount"
        label={t("voucher.amount")}
        inputMode="decimal"
        dir="ltr"
        required
      />
      <TextField control={form.control} name="payee" label={t("voucher.payee")} maxLength={200} required />
      <TextareaField
        control={form.control}
        name="description"
        label={t("voucher.description")}
        rows={2}
        maxLength={500}
        required
      />
      <TextField
        control={form.control}
        name="documentNo"
        label={t("voucher.documentNo")}
        description={t("voucher.documentNoHint")}
        dir="ltr"
        maxLength={60}
      />
      <SecondApproverFields
        control={form.control}
        enabledName="approveNow"
        enabled={approveNow}
        usernameName="username"
        passwordName="password"
        hint={t("drawer.approverHint")}
      />
    </FormDialog>
  );
}
