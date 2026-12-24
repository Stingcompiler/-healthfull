import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { Form, RadioGroupField, TextareaField, TextField } from "@/components/form";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { DateField } from "@/features/admin/components/DateField";
import { isPositiveAmount, negate, normalizeAmountInput } from "@/features/cashier/lib/money";
import { useTranslateError } from "@/lib/api/translate-error";
import { vmsg } from "@/lib/validation";

import { useAddOpening } from "../api";

const schema = z.object({
  side: z.enum(["owed", "advance"]),
  amount: z.string().trim().refine(isPositiveAmount, vmsg("payables:validation.amount")),
  dated: z.string().min(1, vmsg("validation.required")),
  note: z.string().trim().max(500),
});
type Values = z.infer<typeof schema>;

/** A debt (or an advance) from before the accounts started, each with its own date. */
export function OpeningDialog({ supplierId, onClose }: { supplierId: number; onClose: () => void }) {
  const { t } = useTranslation(["payables", "common", "errors"]);
  const translateError = useTranslateError();
  const add = useAddOpening();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { side: "owed", amount: "", dated: "", note: "" },
  });
  const submit = form.handleSubmit(async (v) => {
    setError(null);
    const amount = normalizeAmountInput(v.amount);
    try {
      await add.mutateAsync({
        supplierId,
        amount: v.side === "owed" ? amount : negate(amount),
        dated: v.dated,
        note: v.note,
      });
      onClose();
    } catch (e) {
      setError(translateError(e));
    }
  });
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent data-testid="opening-dialog">
        <DialogHeader>
          <DialogTitle>{t("opening.title")}</DialogTitle>
          <DialogDescription>{t("opening.hint")}</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
            <RadioGroupField
              control={form.control}
              name="side"
              label={t("opening.side")}
              orientation="vertical"
              options={[
                { value: "owed", label: t("opening.owed") },
                { value: "advance", label: t("opening.advance") },
              ]}
            />
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField
                control={form.control}
                name="amount"
                label={t("voucher.amount")}
                inputMode="decimal"
                dir="ltr"
                required
              />
              <DateField control={form.control} name="dated" label={t("opening.dated")} required />
            </div>
            <TextareaField
              control={form.control}
              name="note"
              label={t("opening.note")}
              description={t("opening.noteHint")}
              rows={2}
              maxLength={500}
            />
            {error ? (
              <AlertCard variant="danger" title={t("errors:title")} live>
                {error}
              </AlertCard>
            ) : null}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose}>
                {t("common:actions.cancel")}
              </Button>
              <Button type="submit" loading={form.formState.isSubmitting} data-testid="opening-save">
                {t("opening.save")}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
