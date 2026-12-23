import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { Form, RadioGroupField, SelectField, TextareaField, TextField } from "@/components/form";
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
import { compareAmounts, isAmount, normalizeAmountInput } from "@/features/cashier/lib/money";
import { centerToday } from "@/features/patients/lib";
import { useTranslateError } from "@/lib/api/translate-error";
import { vmsg } from "@/lib/validation";

import { useCreateRule, useShareOptions } from "../api";
import { dayAfter } from "../lib/months";
import { useShareNames } from "../lib/names";
import { SHARE_KINDS, type ShareRule } from "../types";

const ALL = "all";

const schema = z
  .object({
    doctor: z.string(),
    kind: z.enum(SHARE_KINDS),
    service: z.string(),
    method: z.enum(["percent", "fixed"]),
    value: z
      .string()
      .trim()
      .min(1, vmsg("validation.required"))
      .refine(isAmount, vmsg("doctorshares:validation.number")),
    basis: z.enum(["billed", "collected"]),
    startsOn: z.string().min(1, vmsg("validation.required")),
    endsOn: z.string(),
    note: z.string().trim().max(300),
  })
  .superRefine((v, ctx) => {
    if (v.method === "percent" && isAmount(v.value) && compareAmounts(v.value, "100") === 1)
      ctx.addIssue({ code: "custom", path: ["value"], message: vmsg("doctorshares:validation.percent") });
    if (v.endsOn && v.endsOn < v.startsOn)
      ctx.addIssue({ code: "custom", path: ["endsOn"], message: vmsg("doctorshares:validation.dates") });
  });

type Values = z.infer<typeof schema>;

interface RuleDialogProps {
  open: boolean;
  /** Changing this rule: the new one takes its place from tomorrow or later. */
  replacing: ShareRule | null;
  onOpenChange: (open: boolean) => void;
}

/** Mounted only while open, so every rule starts from a fresh form. */
export function RuleDialog(props: RuleDialogProps) {
  return props.open ? <RuleDialogOpen {...props} /> : null;
}

/**
 * A new dated rule: who, for which services, how much and on what money. Rules never change:
 * "change" writes a new one and ends the old one the day before.
 */
function RuleDialogOpen({ replacing, onOpenChange }: RuleDialogProps) {
  const { t } = useTranslation(["doctorshares", "common", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const options = useShareOptions();
  const create = useCreateRule();
  const [error, setError] = useState<string | null>(null);
  const tomorrow = dayAfter(centerToday());
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      doctor: replacing?.doctor ? String(replacing.doctor.id) : ALL,
      kind: replacing?.service_kind ?? "consultation",
      service: replacing?.service ? String(replacing.service.id) : ALL,
      method: replacing?.method ?? "percent",
      value: "",
      basis: replacing?.basis ?? "collected",
      startsOn: tomorrow,
      endsOn: "",
      note: "",
    },
  });
  const [kind, method] = useWatch({ control: form.control, name: ["kind", "method"] });
  const services = (options.data?.services ?? []).filter((s) => s.kind === kind);

  const submit = form.handleSubmit(async (v) => {
    setError(null);
    const value = normalizeAmountInput(v.value);
    try {
      await create.mutateAsync({
        doctor_id: v.doctor === ALL ? null : Number(v.doctor),
        service_id: v.service === ALL ? null : Number(v.service),
        service_kind: v.kind,
        method: v.method,
        percent: v.method === "percent" ? value : null,
        amount: v.method === "fixed" ? value : null,
        basis: v.basis,
        starts_on: v.startsOn,
        ends_on: v.endsOn || null,
        note: v.note,
        replace: replacing !== null,
      });
      onOpenChange(false);
    } catch (e) {
      setError(translateError(e));
    }
  });

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto" data-testid="rule-dialog">
        <DialogHeader>
          <DialogTitle>{replacing ? t("rules.changeTitle") : t("rules.addTitle")}</DialogTitle>
          <DialogDescription>{replacing ? t("rules.changeHint") : t("rules.addHint")}</DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
            <SelectField
              control={form.control}
              name="doctor"
              label={t("rules.doctor")}
              disabled={replacing !== null}
              options={[
                { value: ALL, label: t("rules.allDoctors") },
                ...(options.data?.doctors ?? [])
                  .filter((d) => d.active || d.id === replacing?.doctor?.id)
                  .map((d) => ({ value: String(d.id), label: names.name(d) })),
              ]}
            />
            <div className="grid gap-4 sm:grid-cols-2">
              <SelectField
                control={form.control}
                name="kind"
                label={t("rules.kind")}
                disabled={replacing !== null}
                options={SHARE_KINDS.map((k) => ({ value: k, label: t(`kind.${k}`) }))}
              />
              <SelectField
                // Another kind has other services: the choice starts over.
                key={kind}
                control={form.control}
                name="service"
                label={t("rules.service")}
                disabled={replacing !== null}
                options={[
                  { value: ALL, label: t("rules.allServices") },
                  ...services.map((s) => ({ value: String(s.id), label: names.name(s) })),
                ]}
              />
            </div>
            <RadioGroupField
              control={form.control}
              name="method"
              label={t("rules.method")}
              options={[
                { value: "percent", label: t("terms.percent") },
                { value: "fixed", label: t("terms.fixed") },
              ]}
            />
            <TextField
              control={form.control}
              name="value"
              label={method === "percent" ? t("rules.percent") : t("rules.amount")}
              description={method === "fixed" ? t("rules.amountHint") : undefined}
              inputMode="decimal"
              dir="ltr"
              required
            />
            <RadioGroupField
              control={form.control}
              name="basis"
              label={t("rules.basis")}
              orientation="vertical"
              options={[
                { value: "collected", label: t("basis.collectedLong") },
                { value: "billed", label: t("basis.billedLong") },
              ]}
            />
            <div className="grid gap-4 sm:grid-cols-2">
              <DateField
                control={form.control}
                name="startsOn"
                label={t("rules.startsOn")}
                min={replacing ? tomorrow : undefined}
                required
              />
              <DateField
                control={form.control}
                name="endsOn"
                label={t("rules.endsOn")}
                description={t("rules.endsHint")}
              />
            </div>
            <TextareaField control={form.control} name="note" label={t("rules.note")} />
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
              <Button type="submit" loading={form.formState.isSubmitting} data-testid="rule-save">
                {t("rules.save")}
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
