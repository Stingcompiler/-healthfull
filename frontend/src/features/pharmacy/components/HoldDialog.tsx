import { useNavigate } from "@tanstack/react-router";
import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useTranslateError } from "@/lib/api/translate-error";

import { usePharmacyOptions } from "../api";
import { usePlaceHold } from "../holds-api";
import { useNames } from "../lib/use-names";
import { ErrorAlert, LabeledField, StoreSelect } from "./common";
import { AnyBatchPicker, type ChosenBatch } from "./pickers";

/**
 * Put a batch on hold: which one, where, and why. One person is enough and a few seconds
 * should be; the hold's page then opens with the patients who were given it (ADR 0037).
 */
export function HoldDialog({
  open,
  batch,
  onClose,
}: {
  open: boolean;
  /** The batch chosen on the screen it was opened from; none to search for one. */
  batch?: ChosenBatch;
  onClose: () => void;
}) {
  const { t } = useTranslation("pharmacy");
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent className="max-h-[92dvh] overflow-y-auto" data-testid="hold-dialog">
        <DialogHeader>
          <DialogTitle>{t("holds.newTitle")}</DialogTitle>
          <DialogDescription>{t("holds.newDescription")}</DialogDescription>
        </DialogHeader>
        {open ? <HoldForm batch={batch} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function HoldForm({ batch, onClose }: { batch?: ChosenBatch; onClose: () => void }) {
  const { t } = useTranslation(["pharmacy", "common"]);
  const translateError = useTranslateError();
  const navigate = useNavigate();
  const names = useNames();
  const options = usePharmacyOptions();
  const place = usePlaceHold();
  const [chosen, setChosen] = useState<ChosenBatch | null>(batch ?? null);
  const [storeId, setStoreId] = useState<number | undefined>(undefined);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reasons = options.data?.reasons_batch_hold ?? [];
  const noteRequired = reasons.find((r) => r.code === reason)?.requires_note ?? false;
  const missingNote = noteRequired && !note.trim();

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    setChecked(true);
    setError(null);
    if (!chosen || !reason || missingNote) return;
    try {
      const hold = await place.mutateAsync({
        batch_id: chosen.batch_id,
        store_id: storeId ?? null,
        reason,
        note: note.trim(),
      });
      onClose();
      await navigate({ to: "/pharmacy/holds/$holdId", params: { holdId: String(hold.id) } });
    } catch (err) {
      setError(translateError(err));
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
      <AnyBatchPicker
        label={t("holds.batch")}
        value={chosen}
        onChange={setChosen}
        testId="hold-batch"
        error={checked && !chosen ? t("common.required") : null}
      />
      <LabeledField label={t("holds.reason")} required error={checked && !reason ? t("common.required") : null}>
        {(id, describedBy) => (
          <Select value={reason} onValueChange={setReason}>
            <SelectTrigger
              id={id}
              className="h-11 w-full md:h-10"
              aria-describedby={describedBy}
              data-testid="hold-reason"
            >
              <SelectValue placeholder={t("common.chooseReason")} />
            </SelectTrigger>
            <SelectContent>
              {reasons.map((r) => (
                <SelectItem key={r.code} value={r.code}>
                  {names.label(r)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </LabeledField>
      <div className="grid gap-1.5">
        <StoreSelect
          stores={options.data?.stores ?? []}
          value={storeId}
          onChange={setStoreId}
          label={t("holds.where")}
          allowAll
          testId="hold-store"
        />
        <p className="text-xs text-muted">{t("holds.whereHint")}</p>
      </div>
      <LabeledField
        label={t("holds.note")}
        required={noteRequired}
        error={checked && missingNote ? t("common.required") : null}
      >
        {(id, describedBy) => (
          <Textarea
            id={id}
            rows={2}
            maxLength={500}
            value={note}
            aria-describedby={describedBy}
            data-testid="hold-note"
            onChange={(e) => {
              setNote(e.target.value);
            }}
          />
        )}
      </LabeledField>
      <ErrorAlert message={error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          {t("common:actions.cancel")}
        </Button>
        <Button type="submit" variant="destructive" loading={place.isPending} data-testid="hold-submit">
          {t("holds.submit")}
        </Button>
      </DialogFooter>
    </form>
  );
}
