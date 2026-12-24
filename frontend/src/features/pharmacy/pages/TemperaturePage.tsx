import { Link } from "@tanstack/react-router";
import { Plus, Thermometer } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { PharmacyNav } from "../components/PharmacyNav";
import { PointDialog } from "../components/PointDialog";
import { ReadingDialog } from "../components/ReadingDialog";
import { BreachBadge, Celsius, Limits } from "../components/temperature";
import { useTemperaturePoints } from "../holds-api";
import { useNames } from "../lib/use-names";
import type { TemperaturePoint } from "../types";

/** Every fridge, freezer and room somebody reads: the last reading, and what waits (ADR 0037). */
export function TemperaturePage() {
  const { t } = useTranslation(["pharmacy", "errors"]);
  const translateError = useTranslateError();
  const canManage = usePermission("pharmacy.manage_temperature_points");
  const points = useTemperaturePoints();
  const [creating, setCreating] = useState(false);
  const [reading, setReading] = useState<TemperaturePoint | null>(null);
  const add = canManage ? (
    <Button
      onClick={() => {
        setCreating(true);
      }}
      data-testid="point-new"
    >
      <Plus aria-hidden="true" />
      {t("temperature.point.new")}
    </Button>
  ) : null;
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("temperature.title")} description={t("temperature.description")} actions={add} />
      <PharmacyNav />
      {points.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(points.error)}
        </AlertCard>
      ) : points.isPending ? (
        <Skeleton className="h-48" />
      ) : points.data.length === 0 ? (
        <EmptyState icon={<Thermometer />} title={t("temperature.empty")} description={t("temperature.emptyHint")} />
      ) : (
        <ul className="card-surface divide-y divide-border">
          {points.data.map((p) => (
            <PointRow
              key={p.id}
              point={p}
              onRead={() => {
                setReading(p);
              }}
            />
          ))}
        </ul>
      )}
      <PointDialog
        open={creating}
        onClose={() => {
          setCreating(false);
        }}
      />
      <ReadingDialog
        point={reading}
        onClose={() => {
          setReading(null);
        }}
      />
    </div>
  );
}

function PointRow({ point, onRead }: { point: TemperaturePoint; onRead: () => void }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const canRecord = usePermission("pharmacy.record_temperature");
  const last = point.last_reading;
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 p-4" data-testid="temperature-point">
      <div className="grid min-w-0 grow basis-56 gap-1 text-sm">
        <Link
          to="/pharmacy/temperature/$pointId"
          params={{ pointId: String(point.id) }}
          className="text-base font-semibold break-words text-primary-strong hover:underline"
        >
          {names.name(point)}
        </Link>
        <span className="flex flex-wrap gap-x-3 text-muted">
          <span>{names.name(point.store)}</span>
          <Limits low={point.min_c} high={point.max_c} />
        </span>
        {last ? (
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Celsius
              value={last.temperature_c}
              className={last.breach ? "text-base font-semibold text-danger-fg" : "text-base font-semibold"}
            />
            <DateText value={last.read_at} format="datetime" className="text-muted" />
          </span>
        ) : (
          <span className="text-muted">{t("temperature.noReading")}</span>
        )}
        <PointMarks point={point} />
      </div>
      {point.active && canRecord ? (
        <Button variant="outline" onClick={onRead} data-testid="reading-new">
          <Thermometer aria-hidden="true" />
          {t("temperature.record")}
        </Button>
      ) : null}
    </li>
  );
}

/** What waits for a person at a place: a reading outside the limits, or nobody reading it. */
export function PointMarks({ point }: { point: TemperaturePoint }) {
  const { t } = useTranslation("pharmacy");
  const quiet = point.active && !point.last_reading?.breach && point.open_breaches === 0 && !point.gap;
  if (quiet) return null;
  return (
    <span className="flex flex-wrap items-center gap-2">
      {!point.active ? <Badge variant="neutral">{t("temperature.stopped")}</Badge> : null}
      {point.last_reading ? <BreachBadge breach={point.last_reading.breach} /> : null}
      {point.open_breaches > 0 ? (
        <Badge variant="warning">{t("temperature.needsDecision", { count: point.open_breaches })}</Badge>
      ) : null}
      {point.gap ? <Badge variant="warning">{t("temperature.notRead")}</Badge> : null}
    </span>
  );
}
