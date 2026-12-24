import { useId, useState, type SyntheticEvent } from "react";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useTranslateError } from "@/lib/api/translate-error";

import { usePharmacyOptions } from "../api";
import { useCreatePoint, useUpdatePoint } from "../holds-api";
import { parseTemperature } from "../lib/qty";
import type { TemperaturePoint } from "../types";
import { ErrorAlert, LabeledField, StoreSelect } from "./common";

const STORAGE = ["fridge", "frozen", "cool", "room"] as const satisfies readonly TemperaturePoint["storage"][];
const NEVER = "never";
const EVERY_HOURS = [2, 4, 6, 8, 12, 24, 48] as const;

/** A fridge, freezer or room whose temperature is written down, and the limits it must keep. */
export function PointDialog({
  open,
  point,
  onClose,
}: {
  open: boolean;
  point?: TemperaturePoint;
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
      <DialogContent className="max-h-[92dvh] overflow-y-auto" data-testid="point-dialog">
        <DialogHeader>
          <DialogTitle>{t(point ? "temperature.point.edit" : "temperature.point.new")}</DialogTitle>
          <DialogDescription>{t("temperature.point.description")}</DialogDescription>
        </DialogHeader>
        {open ? <PointForm point={point} onClose={onClose} /> : null}
      </DialogContent>
    </Dialog>
  );
}

function PointForm({ point, onClose }: { point?: TemperaturePoint; onClose: () => void }) {
  const { t } = useTranslation(["pharmacy", "common"]);
  const translateError = useTranslateError();
  const options = usePharmacyOptions();
  const create = useCreatePoint();
  const update = useUpdatePoint();
  const activeId = useId();
  const [storeId, setStoreId] = useState<number | undefined>(undefined);
  const [nameAr, setNameAr] = useState(point?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(point?.name_en ?? "");
  const [storage, setStorage] = useState<TemperaturePoint["storage"]>(point?.storage ?? "fridge");
  const [low, setLow] = useState(point?.min_c ?? "");
  const [high, setHigh] = useState(point?.max_c ?? "");
  const [every, setEvery] = useState(point?.check_every_hours ? String(point.check_every_hours) : NEVER);
  const [active, setActive] = useState(point?.active ?? true);
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const min = parseTemperature(low);
  const max = parseTemperature(high);
  const store = storeId ?? options.data?.default_store_id ?? undefined;
  const noName = !nameAr.trim() && !nameEn.trim();
  const hours = [...new Set([...EVERY_HOURS, ...(point?.check_every_hours ? [point.check_every_hours] : [])])].sort(
    (a, b) => a - b,
  );

  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    setChecked(true);
    setError(null);
    if (min === null || max === null || noName) return;
    const body = {
      name_ar: nameAr.trim(),
      name_en: nameEn.trim(),
      storage,
      min_c: min,
      max_c: max,
      check_every_hours: every === NEVER ? null : Number(every),
    };
    try {
      if (point) await update.mutateAsync({ pointId: point.id, body: { ...body, active } });
      else if (store === undefined) {
        setError(t("common.chooseStore"));
        return;
      } else await create.mutateAsync({ ...body, store_id: store });
      onClose();
    } catch (err) {
      setError(translateError(err));
    }
  };

  const degree = (field: "min" | "max", value: string, onChange: (v: string) => void) => (
    <LabeledField
      label={t(`temperature.point.${field}`)}
      required
      error={checked && parseTemperature(value) === null ? t("temperature.valueInvalid") : null}
    >
      {(id, describedBy) => (
        <Input
          id={id}
          value={value}
          inputMode="text"
          dir="ltr"
          autoComplete="off"
          maxLength={8}
          aria-describedby={describedBy}
          data-testid={`point-${field}`}
          onChange={(e) => {
            onChange(e.target.value);
          }}
        />
      )}
    </LabeledField>
  );

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="grid gap-4">
      {point ? null : (
        <StoreSelect
          stores={options.data?.stores ?? []}
          value={store}
          onChange={setStoreId}
          label={t("batch.store")}
          testId="point-store"
        />
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <LabeledField
          label={t("temperature.point.nameAr")}
          error={checked && noName ? t("temperature.point.oneName") : null}
        >
          {(id, describedBy) => (
            <Input
              id={id}
              dir="rtl"
              maxLength={150}
              value={nameAr}
              placeholder={t("temperature.point.nameArExample")}
              aria-describedby={describedBy}
              data-testid="point-name-ar"
              onChange={(e) => {
                setNameAr(e.target.value);
              }}
            />
          )}
        </LabeledField>
        <LabeledField label={t("temperature.point.nameEn")}>
          {(id) => (
            <Input
              id={id}
              dir="ltr"
              maxLength={150}
              value={nameEn}
              data-testid="point-name-en"
              onChange={(e) => {
                setNameEn(e.target.value);
              }}
            />
          )}
        </LabeledField>
      </div>
      <LabeledField label={t("temperature.point.storage")} hint={t("temperature.point.storageHint")}>
        {(id, describedBy) => (
          <Select
            value={storage}
            onValueChange={(v) => {
              setStorage(v as TemperaturePoint["storage"]);
            }}
          >
            <SelectTrigger id={id} className="h-11 w-full md:h-10" aria-describedby={describedBy}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {STORAGE.map((s) => (
                <SelectItem key={s} value={s}>
                  {t(`storage.${s}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </LabeledField>
      <div className="grid gap-2">
        <div className="grid gap-4 sm:grid-cols-2">
          {degree("min", low, setLow)}
          {degree("max", high, setHigh)}
        </div>
        <p className="text-xs text-muted">{t("temperature.point.limitsHint")}</p>
      </div>
      <LabeledField label={t("temperature.point.every")} hint={t("temperature.point.everyHint")}>
        {(id, describedBy) => (
          <Select value={every} onValueChange={setEvery}>
            <SelectTrigger
              id={id}
              className="h-11 w-full md:h-10"
              aria-describedby={describedBy}
              data-testid="point-every"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NEVER}>{t("temperature.point.never")}</SelectItem>
              {hours.map((h) => (
                <SelectItem key={h} value={String(h)}>
                  {t("temperature.everyHours", { count: h })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </LabeledField>
      {point ? (
        <div className="grid gap-1">
          <div className="flex items-center gap-2">
            <Switch id={activeId} checked={active} onCheckedChange={setActive} data-testid="point-active" />
            <Label htmlFor={activeId}>{t("temperature.point.active")}</Label>
          </div>
          <p className="text-xs text-muted">{t("temperature.point.activeHint")}</p>
        </div>
      ) : null}
      <ErrorAlert message={error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          {t("common:actions.cancel")}
        </Button>
        <Button type="submit" loading={create.isPending || update.isPending} data-testid="point-submit">
          {t("common:actions.save")}
        </Button>
      </DialogFooter>
    </form>
  );
}
