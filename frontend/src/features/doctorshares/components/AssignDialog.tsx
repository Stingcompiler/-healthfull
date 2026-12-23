import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { Form, SelectField, TextareaField } from "@/components/form";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useTranslateError } from "@/lib/api/translate-error";
import { vmsg } from "@/lib/validation";

import { useRecordPerformer, useShareOptions } from "../api";
import { useShareNames } from "../lib/names";

const NOBODY = "nobody";

const schema = z.object({
  doctor: z.string().min(1, vmsg("validation.selectOption")),
  note: z.string().trim().max(300),
});

type Values = z.infer<typeof schema>;

interface AssignDialogProps {
  lineIds: readonly number[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone: () => void;
}

/** Mounted only while open, so the doctor is chosen afresh each time. */
export function AssignDialog(props: AssignDialogProps) {
  return props.open ? <AssignDialogOpen {...props} /> : null;
}

/** Say which doctor performed the chosen services, or that none did. Nothing is preselected. */
function AssignDialogOpen({ lineIds, onOpenChange, onDone }: AssignDialogProps) {
  const { t } = useTranslation(["doctorshares", "common", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const options = useShareOptions();
  const record = useRecordPerformer();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { doctor: "", note: "" } });

  const submit = form.handleSubmit(async (v) => {
    setError(null);
    try {
      await record.mutateAsync({
        line_ids: [...lineIds],
        doctor_id: v.doctor === NOBODY ? null : Number(v.doctor),
        note: v.note,
      });
      onDone();
      onOpenChange(false);
    } catch (e) {
      setError(translateError(e));
    }
  });

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent data-testid="assign-dialog">
        <DialogHeader>
          <DialogTitle>{t("assign.title", { count: lineIds.length })}</DialogTitle>
          <DialogDescription>{t("assign.hint")}</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
            <SelectField
              control={form.control}
              name="doctor"
              label={t("assign.doctor")}
              placeholder={t("assign.choose")}
              required
              options={[
                ...(options.data?.doctors ?? []).map((d) => ({ value: String(d.id), label: names.name(d) })),
                { value: NOBODY, label: t("assign.nobody") },
              ]}
            />
            <TextareaField control={form.control} name="note" label={t("assign.note")} />
            {error ? (
              <AlertCard variant="danger" title={t("errors:title")} live>
                {error}
              </AlertCard>
            ) : null}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  onOpenChange(false);
                }}
              >
                {t("common:actions.cancel")}
              </Button>
              <Button type="submit" loading={form.formState.isSubmitting} data-testid="assign-save">
                {t("assign.save")}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
