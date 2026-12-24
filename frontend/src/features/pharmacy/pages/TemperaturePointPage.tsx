import { Link, useParams } from "@tanstack/react-router";
import { ClipboardCheck, Clock, Pencil, Thermometer } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { ChevronPrev } from "@/components/icons";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";
import { cn } from "@/lib/utils";

import { PharmacyNav } from "../components/PharmacyNav";
import { PointDialog } from "../components/PointDialog";
import { ReadingDialog } from "../components/ReadingDialog";
import { ReviewDialog } from "../components/ReviewDialog";
import { BreachBadge, Celsius, Limits } from "../components/temperature";
import { useTemperatureLog } from "../holds-api";
import { logEntries, type LogEntry } from "../lib/temperature-log";
import { useNames } from "../lib/use-names";
import type { TemperatureLog, TemperatureReading } from "../types";

const DAYS = [7, 30, 90] as const;

/** One place: its limits, the readings with the gaps between them, and what was decided. */
export function TemperaturePointPage() {
  const { pointId } = useParams({ from: "/_app/pharmacy/temperature/$pointId" });
  const { t } = useTranslation(["pharmacy", "errors"]);
  const translateError = useTranslateError();
  const names = useNames();
  const [days, setDays] = useState<number>(7);
  const log = useTemperatureLog(Number(pointId), days);
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={log.data ? names.name(log.data.point) : t("temperature.title")}
        description={
          log.data ? (
            <>
              {names.name(log.data.point.store)} · <Limits low={log.data.point.min_c} high={log.data.point.max_c} />
            </>
          ) : undefined
        }
        eyebrow={
          <Link
            to="/pharmacy/temperature"
            className="inline-flex items-center gap-1 text-sm text-primary-strong hover:underline"
          >
            <ChevronPrev className="size-4" />
            {t("temperature.back")}
          </Link>
        }
      />
      <PharmacyNav />
      {log.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(log.error)}
        </AlertCard>
      ) : log.isPending ? (
        <Skeleton className="h-64" />
      ) : (
        <PointBody log={log.data} days={days} onDays={setDays} />
      )}
    </div>
  );
}

function PointBody({ log, days, onDays }: { log: TemperatureLog; days: number; onDays: (days: number) => void }) {
  const { t } = useTranslation("pharmacy");
  const { point } = log;
  const canRecord = usePermission("pharmacy.record_temperature");
  const canManage = usePermission("pharmacy.manage_temperature_points");
  // The review lists the stock of the store and holds from it.
  const mayHold = usePermission("pharmacy.hold_batch");
  const [reading, setReading] = useState(false);
  const [correcting, setCorrecting] = useState<TemperatureReading | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [editing, setEditing] = useState(false);
  const entries = useMemo(() => logEntries(log), [log]);
  const review = mayHold ? (
    <Button
      variant="outline"
      size="sm"
      onClick={() => {
        setReviewing(true);
      }}
      data-testid="review-open"
    >
      <ClipboardCheck aria-hidden="true" />
      {t("temperature.review.open")}
    </Button>
  ) : null;
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {point.active && canRecord ? (
          <Button
            onClick={() => {
              setReading(true);
            }}
            data-testid="reading-new"
          >
            <Thermometer aria-hidden="true" />
            {t("temperature.record")}
          </Button>
        ) : null}
        {canManage ? (
          <Button
            variant="outline"
            onClick={() => {
              setEditing(true);
            }}
            data-testid="point-edit"
          >
            <Pencil aria-hidden="true" />
            {t("temperature.point.edit")}
          </Button>
        ) : null}
      </div>
      {!point.active ? <AlertCard variant="info" title={t("temperature.stoppedLong")} /> : null}
      {point.open_breaches > 0 ? (
        <AlertCard
          variant="warning"
          title={t("temperature.needsDecisionLong", { count: point.open_breaches })}
          action={review}
        >
          {t("temperature.decisionIsYours")}
        </AlertCard>
      ) : null}
      {point.gap ? (
        <AlertCard
          variant="warning"
          title={
            <>
              {t("temperature.notReadSince")} <DateText value={point.gap.start} format="datetime" />
            </>
          }
          action={point.open_breaches > 0 ? undefined : review}
        >
          {t("temperature.gapMeaning")}
        </AlertCard>
      ) : null}
      <section className="card-surface grid gap-3 p-4 md:p-(--d-card-pad)" aria-labelledby="temperature-log">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="temperature-log" className="text-base font-semibold">
            {t("temperature.log")}
          </h2>
          <Tabs
            value={String(days)}
            onValueChange={(v) => {
              onDays(Number(v));
            }}
          >
            <TabsList aria-label={t("temperature.period")}>
              {DAYS.map((d) => (
                <TabsTrigger key={d} value={String(d)} className="h-9 flex-none">
                  {t("temperature.days", { days: d })}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
        </div>
        <p className="text-sm text-muted">
          {point.check_every_hours === null
            ? t("temperature.noSchedule")
            : t("temperature.everyHours", { count: point.check_every_hours })}
        </p>
        {entries.length === 0 ? (
          <EmptyState bare size="compact" icon={<Thermometer />} title={t("temperature.emptyLog")} />
        ) : (
          <ol className="divide-y divide-border" data-testid="temperature-entries">
            {entries.map((entry) => (
              <LogRow key={entry.key} entry={entry} onCorrect={point.active && canRecord ? setCorrecting : undefined} />
            ))}
          </ol>
        )}
      </section>
      <ReadingDialog
        point={reading || correcting ? point : null}
        corrects={correcting}
        onClose={() => {
          setReading(false);
          setCorrecting(null);
        }}
      />
      <ReviewDialog
        pointId={point.id}
        open={reviewing}
        onClose={() => {
          setReviewing(false);
        }}
      />
      <PointDialog
        open={editing}
        point={point}
        onClose={() => {
          setEditing(false);
        }}
      />
    </>
  );
}

function LogRow({ entry, onCorrect }: { entry: LogEntry; onCorrect?: (reading: TemperatureReading) => void }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  if (entry.kind === "gap") {
    const { gap } = entry;
    return (
      <li className="flex items-start gap-3 py-3 text-sm text-warning-fg" data-testid="log-gap">
        <Clock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <span className="min-w-0">
          <span className="font-medium">{t("temperature.gap")}</span> <DateText value={gap.start} format="datetime" />{" "}
          {t("temperature.to")} {gap.open ? t("temperature.now") : <DateText value={gap.end} format="datetime" />}
        </span>
      </li>
    );
  }
  if (entry.kind === "review") {
    const { review } = entry;
    return (
      <li className="flex items-start gap-3 py-3 text-sm" data-testid="log-review">
        <ClipboardCheck className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden="true" />
        <span className="grid min-w-0 gap-0.5">
          <span className="font-medium">
            {review.decision === "held"
              ? t("temperature.review.didHold", { count: review.held })
              : t("temperature.review.didNotHold")}
          </span>
          {review.note ? <span className="break-words">{review.note}</span> : null}
          <span className="text-xs text-muted">
            {t("holds.by", { name: names.person(review.decided_by) })}{" "}
            <DateText value={review.decided_at} format="datetime" />
          </span>
        </span>
      </li>
    );
  }
  const { reading } = entry;
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 py-3 text-sm" data-testid="log-reading">
      <span className="grid min-w-0 grow basis-56 gap-0.5">
        <span className="flex flex-wrap items-center gap-2">
          <Celsius
            value={reading.temperature_c}
            className={cn(
              "text-base font-semibold",
              reading.breach && !reading.corrected && "text-danger-fg",
              reading.corrected && "text-muted line-through",
            )}
          />
          {reading.corrected ? (
            <Badge variant="neutral">{t("temperature.corrected")}</Badge>
          ) : (
            <BreachBadge breach={reading.breach} />
          )}
          {reading.late ? <Badge variant="info">{t("temperature.late")}</Badge> : null}
          {reading.corrects_id !== null ? <Badge variant="neutral">{t("temperature.correction")}</Badge> : null}
        </span>
        <DateText value={reading.read_at} format="datetime" />
        {reading.note ? <span className="break-words">{reading.note}</span> : null}
        <span className="text-xs text-muted">
          {t("holds.by", { name: names.person(reading.recorded_by) })}
          {reading.late ? (
            <>
              {" · "}
              {t("temperature.writtenAt")} <DateText value={reading.recorded_at} format="datetime" />
            </>
          ) : null}
        </span>
      </span>
      {onCorrect && !reading.corrected ? (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            onCorrect(reading);
          }}
          data-testid="reading-correct"
        >
          {t("temperature.correct")}
        </Button>
      ) : null}
    </li>
  );
}
