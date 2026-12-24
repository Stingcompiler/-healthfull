import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { Form, RadioGroupField, SelectField, SwitchField, TextareaField, TextField } from "@/components/form";
import { MoneyText } from "@/components/MoneyText";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  compareAmounts,
  isPositiveAmount,
  normalizeAmountInput,
  subtractAmounts,
  sumAmounts,
} from "@/features/cashier/lib/money";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { centerToday } from "@/features/patients/lib";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";
import { vmsg } from "@/lib/validation";

import { useCreateVoucher, usePayableOptions } from "../api";
import type { DoctorPayable, SupplierAccount, VoucherDetail } from "../types";
import { DebtPicker, type ChosenDebts } from "./DebtPicker";
import { TransferFields } from "./TransferFields";

export type VoucherSubjectIn =
  { kind: "expense" } | { kind: "supplier"; account: SupplierAccount } | { kind: "doctor"; statement: DoctorPayable };

const ROUTES = ["safe", "bank", "drawer"] as const;

function schemaFor(kind: VoucherSubjectIn["kind"]) {
  const words = z.string().trim();
  return z
    .object({
      amount: words,
      route: z.enum(ROUTES),
      settle: z.enum(["oldest", "choose"]),
      allowAdvance: z.boolean(),
      category: z.string(),
      payee: words.max(200),
      description: words.max(500),
      documentNo: words.max(60),
      payNow: z.boolean(),
      bank: z.string(),
      reference: words.max(100),
      transferDate: z.string(),
    })
    .superRefine((v, ctx) => {
      const need = (path: keyof typeof v, missing: boolean, message = "validation.required") => {
        if (missing) ctx.addIssue({ code: "custom", path: [path], message: vmsg(message) });
      };
      if (!(kind === "supplier" && v.settle === "choose"))
        need("amount", !isPositiveAmount(v.amount), "payables:validation.amount");
      if (kind === "expense") {
        need("category", v.category === "", "validation.selectOption");
        need("payee", v.payee === "");
        need("description", v.description === "");
      }
      if (v.payNow && v.route === "bank") {
        need("bank", v.bank === "", "validation.selectOption");
        need("reference", v.reference === "");
      }
    });
}

type Values = z.infer<ReturnType<typeof schemaFor>>;

interface VoucherDialogProps {
  subject: VoucherSubjectIn | null;
  onClose: () => void;
  /** The voucher as the server recorded it: approved and paid at once, or waiting. */
  onCreated: (voucher: VoucherDetail) => void;
}

/** Mounted only while open, so every voucher starts from a fresh form. */
export function VoucherDialog({ subject, ...rest }: VoucherDialogProps) {
  return subject ? <VoucherDialogOpen subject={subject} {...rest} /> : null;
}

/**
 * Asks for money out: an expense, a payment to a supplier or a doctor's statement. Who may
 * approve it alone, whether the debts can take it and where the money is are the server's calls.
 */
function VoucherDialogOpen({
  subject,
  onClose,
  onCreated,
}: Omit<VoucherDialogProps, "subject"> & { subject: VoucherSubjectIn }) {
  const { t } = useTranslation(["payables", "common", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const options = usePayableOptions();
  const create = useCreateVoucher();
  const canApprove = usePermission("payables.approve");
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<ChosenDebts>({});
  const free = subject.kind === "supplier" ? subtractAmounts(subject.account.owed, subject.account.promised) : null;
  const form = useForm<Values>({
    resolver: zodResolver(schemaFor(subject.kind)),
    defaultValues: {
      amount: subject.kind === "doctor" ? subject.statement.remaining : "",
      route: "safe",
      settle: "oldest",
      allowAdvance: false,
      category: "",
      payee: "",
      description: "",
      documentNo: "",
      payNow: canApprove,
      bank: "",
      reference: "",
      transferDate: centerToday(),
    },
  });
  const [amount, route, settle, payNow] = useWatch({
    control: form.control,
    name: ["amount", "route", "settle", "payNow"],
  });
  const choosing = subject.kind === "supplier" && settle === "choose";
  const chosenTotal = sumAmounts(Object.values(chosen).filter(isPositiveAmount)) ?? "0.00";
  const goesOver =
    subject.kind === "supplier" && !choosing && free !== null && isPositiveAmount(amount)
      ? compareAmounts(normalizeAmountInput(amount), free) === 1
      : false;
  const canPayNow = canApprove && route !== "drawer";

  const submit = form.handleSubmit(async (v) => {
    setError(null);
    if (choosing && (Object.keys(chosen).length === 0 || !Object.values(chosen).every(isPositiveAmount))) {
      setError(t("voucher.chooseDebts"));
      return;
    }
    const now = canPayNow && v.payNow;
    try {
      const voucher = await create.mutateAsync({
        kind: subject.kind,
        amount: choosing ? chosenTotal : normalizeAmountInput(v.amount),
        route: v.route,
        description: v.description,
        payee: v.payee,
        document_no: v.documentNo,
        category_id: subject.kind === "expense" ? Number(v.category) : null,
        supplier_id: subject.kind === "supplier" ? subject.account.supplier.id : null,
        statement_id: subject.kind === "doctor" ? subject.statement.id : null,
        bills: choosing
          ? Object.entries(chosen).map(([id, part]) => ({ debt_id: Number(id), amount: normalizeAmountInput(part) }))
          : null,
        allow_advance: goesOver && v.allowAdvance,
        pay_now: now,
        transfer:
          now && v.route === "bank"
            ? { bank: v.bank, reference: v.reference, transfer_date: v.transferDate || null }
            : null,
      });
      onClose();
      onCreated(voucher);
    } catch (e) {
      setError(translateError(e));
    }
  });

  const who =
    subject.kind === "supplier"
      ? names.name(subject.account.supplier)
      : subject.kind === "doctor"
        ? names.text(subject.statement.doctor_name_ar, subject.statement.doctor_name_en)
        : "";

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !form.formState.isSubmitting) onClose();
      }}
    >
      <DialogContent className="max-h-[92dvh] overflow-y-auto" data-testid="voucher-dialog">
        <DialogHeader>
          <DialogTitle>{t(`voucher.new.${subject.kind}`, { name: who })}</DialogTitle>
          <DialogDescription>{t(canApprove ? "voucher.hintApprover" : "voucher.hintRequester")}</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
            {subject.kind === "expense" ? (
              <SelectField
                control={form.control}
                name="category"
                label={t("voucher.category")}
                placeholder={t("voucher.categoryPlaceholder")}
                options={(options.data?.categories ?? []).map((c) => ({ value: String(c.id), label: names.name(c) }))}
                required
              />
            ) : null}
            {subject.kind === "supplier" ? (
              <>
                <p className="flex flex-wrap items-baseline justify-between gap-2 rounded-control border border-border p-3 text-sm">
                  <span className="text-muted">{t("voucher.free")}</span>
                  <MoneyText value={free ?? "0.00"} className="font-semibold" />
                </p>
                {subject.account.debts.length > 0 ? (
                  <RadioGroupField
                    control={form.control}
                    name="settle"
                    label={t("voucher.settle")}
                    options={[
                      { value: "oldest", label: t("voucher.oldest") },
                      { value: "choose", label: t("voucher.choose") },
                    ]}
                  />
                ) : null}
              </>
            ) : null}
            {choosing ? (
              <DebtPicker debts={subject.account.debts} chosen={chosen} onChange={setChosen} total={chosenTotal} />
            ) : (
              <TextField
                control={form.control}
                name="amount"
                label={t("voucher.amount")}
                description={
                  subject.kind === "doctor" ? (
                    <>
                      {t("doctors.remaining")} <MoneyText value={subject.statement.remaining} />
                    </>
                  ) : undefined
                }
                inputMode="decimal"
                dir="ltr"
                required
              />
            )}
            {goesOver ? (
              <SwitchField
                control={form.control}
                name="allowAdvance"
                label={t("voucher.allowAdvance")}
                description={t("voucher.allowAdvanceHint")}
              />
            ) : null}
            {subject.kind === "expense" ? (
              <TextField control={form.control} name="payee" label={t("voucher.payee")} maxLength={200} required />
            ) : null}
            <TextareaField
              control={form.control}
              name="description"
              label={t("voucher.description")}
              rows={2}
              maxLength={500}
              required={subject.kind === "expense"}
            />
            {subject.kind === "doctor" ? null : (
              <TextField
                control={form.control}
                name="documentNo"
                label={t("voucher.documentNo")}
                description={t("voucher.documentNoHint")}
                dir="ltr"
                maxLength={60}
              />
            )}
            <RadioGroupField
              control={form.control}
              name="route"
              label={t("voucher.route")}
              orientation="vertical"
              options={ROUTES.map((r) => ({ value: r, label: t(`route.${r}Long`) }))}
            />
            {canPayNow ? (
              <SwitchField
                control={form.control}
                name="payNow"
                label={t("voucher.payNow")}
                description={t("voucher.payNowHint")}
              />
            ) : null}
            {canPayNow && payNow && route === "bank" ? (
              <TransferFields
                control={form.control}
                bank="bank"
                reference="reference"
                date="transferDate"
                banks={options.data?.banks ?? []}
              />
            ) : null}
            {error ? (
              <AlertCard variant="danger" title={t("errors:title")} live>
                {error}
              </AlertCard>
            ) : null}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose}>
                {t("common:actions.cancel")}
              </Button>
              <Button type="submit" loading={form.formState.isSubmitting} data-testid="voucher-save">
                {canPayNow && payNow ? t("voucher.savePaid") : t("voucher.save")}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
