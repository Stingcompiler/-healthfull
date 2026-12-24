import { useId, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useTranslateError } from "@/lib/api/translate-error";

import { useReviewPoint, useTemperatureAffected } from "../holds-api";
import { useNames } from "../lib/use-names";
import type { TemperatureAffected } from "../types";
import { ErrorAlert, LabeledField, QtyText } from "./common";
import { HeldNote } from "./Held";
import { Celsius } from "./temperature";

/**
 * After readings outside the limits: everything kept there is proposed for a hold, and a
 * person decides. The screen says whose decision it is: the system knows the temperature
 * somebody wrote down, not whether a medicine is still good (ADR 0037).
 */
export function ReviewDialog({ pointId, open, onClose }: { pointId: number; open: boolean; onClose: () => void }) {
  const { t } = useTranslation("pharmacy");
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
    >
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl" data-testid="review-dialog">
        <DialogHeader>
          <DialogTitle>{t("temperature.review.title")}</DialogTitle>
          <DialogDescription>{t("temperature.decisionIsYours")}</DialogDescription>
        </DialogHeader>
        {open ? <ReviewLoader pointId={pointId} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function ReviewLoader({ pointId, onClose }: { pointId: number; onClose: () => void }) {
  const { t } = useTranslation("errors");
  const translateError = useTranslateError();
  const affected = useTemperatureAffected(pointId);
  if (affected.isError) {
    return (
      <AlertCard variant="danger" title={t("title")}>
        {translateError(affected.error)}
      </AlertCard>
    );
  }
  // A list from before is not decided on: only what the server says is there now.
  if (affected.isPending || affected.isFetching) return <Skeleton className="h-48" />;
  return <ReviewForm key={affected.dataUpdatedAt} affected={affected.data} pointId={pointId} onClose={onClose} />;
}

function ReviewForm({
  affected,
  pointId,
  onClose,
}: {
  affected: TemperatureAffected;
  pointId: number;
  onClose: () => void;
}) {
  const { t } = useTranslation(["pharmacy", "common"]);
  const translateError = useTranslateError();
  const names = useNames();
  const review = useReviewPoint();
  const listId = useId();
  const free = affected.batches.filter((b) => b.hold === null);
  // Everything is proposed; leaving something out is a decision somebody makes.
  const [chosen, setChosen] = useState<ReadonlySet<number>>(() => new Set(free.map((b) => b.batch_id)));
  const [note, setNote] = useState("");
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noteRequired = chosen.size < free.length || chosen.size === 0;
  const missing = noteRequired && !note.trim();

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    setChecked(true);
    setError(null);
    if (missing) return;
    try {
      await review.mutateAsync({
        pointId,
        body: { through_id: affected.through_id, batch_ids: [...chosen], note: note.trim() },
      });
      onClose();
    } catch (err) {
      setError(translateError(err));
    }
  };

  const toggle = (batchId: number, on: boolean) => {
    setChosen((prev) => {
      const next = new Set(prev);
      if (on) next.add(batchId);
      else next.delete(batchId);
      return next;
    });
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
      {affected.breaches.length > 0 ? (
        <div className="grid gap-1 text-sm">
          <span className="font-medium">{t("temperature.review.readings")}</span>
          <ul className="grid gap-0.5 text-muted">
            {affected.breaches.map((r) => (
              <li key={r.id}>
                <Celsius value={r.temperature_c} className="font-medium text-danger-fg" /> ·{" "}
                <DateText value={r.read_at} format="datetime" />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="grid gap-2">
        <span id={listId} className="text-sm font-medium">
          {t("temperature.review.batches")}
        </span>
        {affected.batches.length === 0 ? (
          <p className="text-sm text-muted">{t("temperature.review.nothingKept")}</p>
        ) : (
          <ul className="grid gap-2" aria-labelledby={listId}>
            {affected.batches.map((b) => (
              <li
                key={b.batch_id}
                className="rounded-control border border-border p-3 text-sm"
                data-testid="review-batch"
              >
                <label className="flex items-start gap-3">
                  <Checkbox
                    className="mt-0.5"
                    checked={b.hold !== null || chosen.has(b.batch_id)}
                    disabled={b.hold !== null}
                    aria-label={`${names.item(b)} ${b.batch_no}`}
                    onCheckedChange={(on) => {
                      toggle(b.batch_id, on === true);
                    }}
                  />
                  <span className="grid min-w-0 gap-0.5">
                    <span className="font-medium break-words">{names.item(b)}</span>
                    <span className="flex flex-wrap gap-x-3 text-muted">
                      <bdi className="num">{b.batch_no}</bdi>
                      <DateText value={b.expiry_date} />
                      <QtyText value={b.on_hand} unit={names.baseUnit(b)} />
                    </span>
                  </span>
                </label>
                {b.hold ? <HeldNote hold={b.hold} className="mt-2 ps-7" /> : null}
              </li>
            ))}
          </ul>
        )}
        {affected.other_storage > 0 ? (
          <p className="text-xs text-muted">
            {t("temperature.review.otherStorage", { count: affected.other_storage })}
          </p>
        ) : null}
      </div>
      <LabeledField
        label={t(noteRequired ? "temperature.review.whyNot" : "temperature.note")}
        required={noteRequired}
        error={checked && missing ? t("common.required") : null}
      >
        {(id, describedBy) => (
          <Textarea
            id={id}
            rows={2}
            maxLength={500}
            value={note}
            aria-describedby={describedBy}
            data-testid="review-note"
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
        <Button
          type="submit"
          variant={chosen.size > 0 ? "destructive" : "default"}
          loading={review.isPending}
          data-testid="review-submit"
        >
          {chosen.size > 0 ? t("temperature.review.hold", { count: chosen.size }) : t("temperature.review.holdNothing")}
        </Button>
      </DialogFooter>
    </form>
  );
}
