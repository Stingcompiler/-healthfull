import { Link } from "@tanstack/react-router";
import { useId, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useTranslateError } from "@/lib/api/translate-error";

import { useCorrectReading, useRecordReading } from "../holds-api";
import { parseTemperature } from "../lib/qty";
import { useNames } from "../lib/use-names";
import type { TemperaturePoint, TemperatureReading } from "../types";
import { ErrorAlert, LabeledField } from "./common";
import { Celsius, Limits } from "./temperature";

/**
 * Write down what the thermometer shows, now or (after a power cut) for an earlier time, which
 * the log marks as late. With `corrects`, a new reading in place of a wrong one: the wrong one
 * stays in the log (ADR 0037).
 */
export function ReadingDialog({
  point,
  corrects,
  onClose,
}: {
  point: TemperaturePoint | null;
  corrects?: TemperatureReading | null;
  onClose: () => void;
}) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  return (
    <Dialog
      open={point !== null}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent className="max-h-[92dvh] overflow-y-auto" data-testid="reading-dialog">
        <DialogHeader>
          <DialogTitle>{t(corrects ? "temperature.correctTitle" : "temperature.recordTitle")}</DialogTitle>
          <DialogDescription>
            {point ? (
              <>
                {names.name(point)} · <Limits low={point.min_c} high={point.max_c} />
              </>
            ) : null}
          </DialogDescription>
        </DialogHeader>
        {point ? <ReadingForm point={point} corrects={corrects ?? null} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function ReadingForm({
  point,
  corrects,
  onClose,
}: {
  point: TemperaturePoint;
  corrects: TemperatureReading | null;
  onClose: () => void;
}) {
  const { t } = useTranslation(["pharmacy", "common"]);
  const translateError = useTranslateError();
  const record = useRecordReading();
  const correct = useCorrectReading();
  const earlierId = useId();
  const [raw, setRaw] = useState("");
  const [earlier, setEarlier] = useState(false);
  const [readAt, setReadAt] = useState("");
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outside, setOutside] = useState<TemperaturePoint | null>(null);
  const value = parseTemperature(raw);
  const missingTime = earlier && !readAt;
  const missingNote = corrects !== null && !note.trim();
  const pending = record.isPending || correct.isPending;

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    setChecked(true);
    setError(null);
    if (value === null || missingTime || missingNote) return;
    // The center's clock without a zone: the server reads it as the center's time.
    const body = { temperature_c: value, read_at: earlier ? `${readAt}:00` : null, note: note.trim() };
    try {
      const after = corrects
        ? await correct.mutateAsync({ readingId: corrects.id, body })
        : await record.mutateAsync({ pointId: point.id, body });
      if (after.open_breaches > 0) setOutside(after);
      else onClose();
    } catch (err) {
      setError(translateError(err));
    }
  };

  if (outside) {
    return (
      <div className="grid gap-4">
        <AlertCard variant="warning" title={t("temperature.savedOutside")} live>
          {t("temperature.decisionIsYours")}
        </AlertCard>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {t("common:actions.close")}
          </Button>
          <Button asChild data-testid="reading-review">
            <Link to="/pharmacy/temperature/$pointId" params={{ pointId: String(point.id) }} onClick={onClose}>
              {t("temperature.openPlace")}
            </Link>
          </Button>
        </DialogFooter>
      </div>
    );
  }

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
      {corrects ? (
        <p className="text-sm text-muted">
          {t("temperature.corrects")} <Celsius value={corrects.temperature_c} className="font-medium text-fg" />
        </p>
      ) : null}
      <LabeledField
        label={t("temperature.value")}
        required
        error={checked && value === null ? t("temperature.valueInvalid") : null}
      >
        {(id, describedBy) => (
          <Input
            id={id}
            value={raw}
            // Not `decimal`: that keypad has no minus sign on some phones.
            inputMode="text"
            dir="ltr"
            autoComplete="off"
            autoFocus
            maxLength={8}
            aria-describedby={describedBy}
            aria-invalid={checked && value === null}
            data-testid="reading-value"
            onChange={(e) => {
              setRaw(e.target.value);
            }}
          />
        )}
      </LabeledField>
      <div className="flex items-center gap-2">
        <Switch id={earlierId} checked={earlier} onCheckedChange={setEarlier} data-testid="reading-earlier" />
        <Label htmlFor={earlierId}>{t(corrects ? "temperature.otherTime" : "temperature.earlier")}</Label>
      </div>
      {earlier ? (
        <LabeledField
          label={t("temperature.readAt")}
          hint={t("temperature.lateHint")}
          required
          error={checked && missingTime ? t("common.required") : null}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              type="datetime-local"
              value={readAt}
              aria-describedby={describedBy}
              data-testid="reading-time"
              onChange={(e) => {
                setReadAt(e.target.value);
              }}
            />
          )}
        </LabeledField>
      ) : null}
      <LabeledField
        label={t(corrects ? "temperature.whatWasWrong" : "temperature.note")}
        required={corrects !== null}
        error={checked && missingNote ? t("common.required") : null}
      >
        {(id, describedBy) => (
          <Textarea
            id={id}
            rows={2}
            maxLength={300}
            value={note}
            aria-describedby={describedBy}
            data-testid="reading-note"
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
        <Button type="submit" loading={pending} data-testid="reading-submit">
          {t("temperature.save")}
        </Button>
      </DialogFooter>
    </form>
  );
}
