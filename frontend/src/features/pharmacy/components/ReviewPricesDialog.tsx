import { zodResolver } from "@hookform/resolvers/zod";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { toast } from "sonner";
import { z } from "zod";

import { AlertCard } from "@/components/AlertCard";
import { RadioGroupField, TextareaField, TextField } from "@/components/form";
import { ArrowNext } from "@/components/icons";
import { useApplyReviewedPrices, usePriceList } from "@/features/admin/api";
import { DateField } from "@/features/admin/components/DateField";
import { FormDialog } from "@/features/admin/components/FormDialog";
import { LaterVersionNotice } from "@/features/admin/components/LaterVersionNotice";
import { centerDate } from "@/features/admin/dates";
import { vmsg } from "@/lib/validation";

import { parsePrice } from "../lib/qty";
import { useNames } from "../lib/use-names";
import { UnitAmount } from "./price-status";

export interface PriceChange {
  serviceId: number;
  name: { item_name: string; item_name_ar: string };
  /** The list's price when it was changed here; null when the item had none. */
  current: string | null;
  /** As typed. */
  price: string;
}

const schema = z
  .object({
    start: z.enum(["now", "date"]),
    effective_from: z.string(),
    reason: z.string().trim().max(300),
    note: z.string().trim().max(300),
  })
  .refine((v) => v.start === "now" || /^\d{4}-\d{2}-\d{2}$/.test(v.effective_from), {
    path: ["effective_from"],
    message: vmsg("validation.invalid"),
  })
  .refine((v) => v.start === "date" || v.reason !== "", {
    path: ["reason"],
    message: vmsg("validation.required"),
  });
type Values = z.infer<typeof schema>;

/** The last look before the prices change: every item, its old and new price, when and why. */
export function ReviewPricesDialog({
  listId,
  listName,
  versionId,
  changes,
  onClose,
  onRefused,
  onApplied,
}: {
  listId: number;
  listName: string;
  versionId: number;
  changes: readonly PriceChange[];
  onClose: () => void;
  onRefused: () => void;
  onApplied: () => void;
}) {
  const { t } = useTranslation(["pharmacy", "admin"]);
  const names = useNames();
  const list = usePriceList(listId);
  const apply = useApplyReviewedPrices();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { start: "now", effective_from: centerDate(1), reason: "", note: "" },
  });
  const start = useWatch({ control: form.control, name: "start" });
  const now = start === "now";
  return (
    <FormDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("margins.reviewTitle", { count: changes.length })}
      description={t("margins.reviewText", { list: listName })}
      form={form}
      error={apply.error}
      submitLabel={now ? t("admin:prices.applyBulkNow") : t("admin:prices.applyBulk")}
      wide
      onSubmit={async (v) => {
        const at = v.start === "now";
        try {
          await apply.mutateAsync({
            priceListId: listId,
            body: {
              items: changes.map((c) => ({ service_id: c.serviceId, unit_price: parsePrice(c.price) ?? "" })),
              seen_version_id: versionId,
              start_now: at,
              effective_from: at ? null : v.effective_from,
              reason: at ? v.reason : "",
              note: v.note,
            },
          });
        } catch {
          // Shown by the dialog; the list is read again in case its prices moved meanwhile.
          onRefused();
          return;
        }
        toast.success(t(at ? "admin:prices.startedToast" : "admin:prices.versionCreated"));
        onApplied();
      }}
    >
      <ul
        className="grid max-h-64 gap-1.5 overflow-y-auto rounded-control border border-border p-3 text-sm"
        data-testid="margin-review-list"
      >
        {changes.map((c) => (
          <li key={c.serviceId} className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span className="min-w-0">{names.item(c.name)}</span>
            <span className="inline-flex items-center gap-1.5">
              <UnitAmount value={c.current} missing={t("margins.noPrice")} className="font-normal text-muted" />
              <ArrowNext className="size-3.5 text-muted" />
              <span className="sr-only">{t("margins.becomes")}</span>
              <UnitAmount value={parsePrice(c.price)} missing="" className="font-semibold" />
            </span>
          </li>
        ))}
      </ul>
      <RadioGroupField
        control={form.control}
        name="start"
        label={t("admin:prices.startLabel")}
        options={[
          { value: "now", label: t("admin:prices.startAtOnce") },
          { value: "date", label: t("admin:prices.startOnDate") },
        ]}
        required
      />
      {now ? (
        <>
          <AlertCard variant="warning" title={t("admin:prices.nowTitle")}>
            {t("admin:prices.nowText")}
          </AlertCard>
          {list.data ? <LaterVersionNotice list={list.data} /> : null}
          <TextareaField
            control={form.control}
            name="reason"
            label={t("admin:prices.nowReason")}
            description={t("admin:prices.nowReasonHint")}
            rows={2}
            maxLength={300}
            required
          />
        </>
      ) : (
        <DateField
          control={form.control}
          name="effective_from"
          label={t("admin:prices.effectiveFrom")}
          min={centerDate(1)}
          className="sm:max-w-xs"
          required
        />
      )}
      <TextField control={form.control} name="note" label={t("admin:prices.note")} />
    </FormDialog>
  );
}
