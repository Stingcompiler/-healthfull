import { FileSearch, Upload } from "lucide-react";
import { useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { KpiCard, KpiGroup } from "@/components/KpiCard";
import { MoneyText } from "@/components/MoneyText";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useTranslateError } from "@/lib/api/translate-error";
import { formatNumber } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";

import { useInspectStatement, useLoadStatement, usePreviewStatement } from "../api";
import {
  AMOUNT_ROLES,
  amountShape,
  layoutComplete,
  layoutFrom,
  OPTIONAL_ROLES,
  PERIOD_EDGES,
  withAmountShape,
  withDateColumn,
  type AmountShape,
  type StatementLayout,
  type StatementRole,
} from "../lib/statement";
import type { BankStatement, StatementInspect, StatementPreview } from "../types";
import { UnreadRows } from "./UnreadRows";

const NO_COLUMN = "__none__";

/**
 * Load a bank's statement in three steps: choose the file, say which column holds what (kept
 * for the bank), then check what was read and state the days it covers. Nothing is stored
 * before the last button, and loading confirms no payment.
 */
export function StatementUpload({ bank, onLoaded }: { bank: string; onLoaded: (loaded: BankStatement) => void }) {
  const { t } = useTranslation(["cashier", "errors"]);
  const translateError = useTranslateError();
  const inspect = useInspectStatement();
  const preview = usePreviewStatement();
  const load = useLoadStatement();
  const [file, setFile] = useState<File | null>(null);
  const [found, setFound] = useState<StatementInspect | null>(null);
  const [layout, setLayout] = useState<StatementLayout | null>(null);
  const [shape, setShape] = useState<AmountShape>("separate");
  const [period, setPeriod] = useState({ from: "", to: "" });

  const forgetPreview = () => {
    preview.reset();
    load.reset();
  };

  const read = async (chosen: File, headerRow?: number) => {
    forgetPreview();
    try {
      const result = await inspect.mutateAsync({ bank, file: chosen, headerRow });
      const start = layoutFrom(result);
      setFound(result);
      setLayout(start);
      setShape(amountShape(start));
    } catch {
      setFound(null); // shown under the form from inspect.error
    }
  };

  const change = (next: StatementLayout) => {
    setLayout(next);
    forgetPreview();
  };

  const check = async (e: SyntheticEvent) => {
    e.preventDefault();
    if (!file || !layout) return;
    load.reset();
    try {
      const seen = await preview.mutateAsync({ bank, file, layout });
      setPeriod({ from: seen.first_day ?? "", to: seen.last_day ?? "" });
    } catch {
      // Shown under the columns from preview.error.
    }
  };

  const store = async (e: SyntheticEvent) => {
    e.preventDefault();
    if (!file || !layout) return;
    try {
      onLoaded(await load.mutateAsync({ bank, file, layout, ...period }));
    } catch {
      // Shown under the period from load.error.
    }
  };

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <section
        className="card-surface flex flex-col gap-3 p-4 md:p-(--d-card-pad)"
        aria-labelledby="statement-file-title"
      >
        <h2 id="statement-file-title" className="text-base font-semibold text-fg">
          {t("statement.upload.fileTitle")}
        </h2>
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-start"
          onSubmit={(e) => {
            e.preventDefault();
            if (file) void read(file);
          }}
        >
          <div className="grid min-w-0 flex-1 gap-1.5">
            <Label htmlFor="statement-file">{t("statement.upload.file")}</Label>
            <Input
              id="statement-file"
              type="file"
              accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setFound(null);
                setLayout(null);
                inspect.reset();
                forgetPreview();
              }}
            />
            <p className="text-xs text-muted">{t("statement.upload.fileHint")}</p>
          </div>
          <Button
            type="submit"
            className="sm:mt-6"
            disabled={!file}
            loading={inspect.isPending}
            data-testid="statement-read"
          >
            <FileSearch aria-hidden="true" />
            {t("statement.upload.read")}
          </Button>
        </form>
        {inspect.isError ? (
          <AlertCard variant="danger" live title={t("errors:title")}>
            {translateError(inspect.error)}
          </AlertCard>
        ) : null}
      </section>

      {file && found && layout ? (
        <section
          className="card-surface flex flex-col gap-4 p-4 md:p-(--d-card-pad)"
          aria-labelledby="statement-columns-title"
          data-testid="statement-columns"
        >
          <div className="flex flex-col gap-1">
            <h2 id="statement-columns-title" className="text-base font-semibold text-fg">
              {t("statement.upload.columnsTitle")}
            </h2>
            <p className="text-sm text-muted">
              {t(found.layout.saved ? "statement.upload.columnsSaved" : "statement.upload.columnsGuess")}
            </p>
          </div>
          <form className="flex flex-col gap-4" onSubmit={(e) => void check(e)}>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid min-w-0 content-start gap-1.5 sm:col-span-2">
                <Label htmlFor="statement-header-row">{t("statement.upload.headerRow")}</Label>
                <Select value={String(found.header_row)} onValueChange={(v) => void read(file, Number(v))}>
                  <SelectTrigger id="statement-header-row" className="w-full min-w-0">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {headerRows(found).map((row) => (
                      <SelectItem key={row.row_no} value={String(row.row_no)}>
                        <span className="num">{row.row_no}</span>
                        <bdi className="max-w-[60vw] truncate">{row.text}</bdi>
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <ColumnSelect
                role="date"
                found={found}
                value={layout.date}
                required
                onChange={(v) => {
                  change(withDateColumn(layout, v, found));
                }}
              />
              <Choice
                name="statement-date-order"
                label={t("statement.upload.dateOrder")}
                hint={t("statement.upload.dateOrderHint")}
                value={layout.date_order}
                options={[
                  { value: "dmy", label: t("statement.upload.dmy") },
                  { value: "mdy", label: t("statement.upload.mdy") },
                ]}
                onChange={(v) => {
                  change({ ...layout, date_order: v });
                }}
              />
              <Choice
                name="statement-amount-shape"
                className="sm:col-span-2"
                label={t("statement.upload.amountShape")}
                value={shape}
                options={[
                  { value: "separate", label: t("statement.upload.separate") },
                  { value: "single", label: t("statement.upload.single") },
                ]}
                onChange={(v) => {
                  setShape(v);
                  change(withAmountShape(layout, v));
                }}
              />
              {AMOUNT_ROLES[shape].map((role) => (
                <ColumnSelect
                  key={role}
                  role={role}
                  found={found}
                  value={layout[role]}
                  required={role === "credit" || role === "amount"}
                  onChange={(v) => {
                    change({ ...layout, [role]: v });
                  }}
                />
              ))}
              {OPTIONAL_ROLES.map((role) => (
                <ColumnSelect
                  key={role}
                  role={role}
                  found={found}
                  value={layout[role]}
                  onChange={(v) => {
                    change({ ...layout, [role]: v });
                  }}
                />
              ))}
            </div>
            <div>
              <Button
                type="submit"
                variant={preview.data ? "outline" : "default"}
                disabled={!layoutComplete(layout)}
                loading={preview.isPending}
                data-testid="statement-check"
              >
                {t("statement.upload.check")}
              </Button>
            </div>
          </form>
          {preview.isError ? (
            <AlertCard variant="danger" live title={t("errors:title")}>
              {translateError(preview.error)}
            </AlertCard>
          ) : null}
        </section>
      ) : null}

      {preview.data ? (
        <section
          className="card-surface flex flex-col gap-4 p-4 md:p-(--d-card-pad)"
          aria-labelledby="statement-preview-title"
          data-testid="statement-preview"
        >
          <h2 id="statement-preview-title" className="text-base font-semibold text-fg">
            {t("statement.upload.previewTitle")}
          </h2>
          <PreviewResult
            seen={preview.data}
            oneWay={Boolean(layout?.amount && !layout.direction) && preview.data.outgoing_rows === 0}
          />
          <form className="flex flex-col gap-3" onSubmit={(e) => void store(e)}>
            <fieldset className="grid gap-3 sm:grid-cols-2">
              <legend className="mb-2 text-sm font-semibold text-fg">{t("statement.upload.period")}</legend>
              {PERIOD_EDGES.map((edge) => (
                <div key={edge} className="grid min-w-0 gap-1.5">
                  <Label htmlFor={`statement-${edge}`}>{t(`statement.upload.${edge}`)}</Label>
                  <Input
                    id={`statement-${edge}`}
                    type="date"
                    dir="ltr"
                    required
                    value={period[edge]}
                    onChange={(e) => {
                      setPeriod({ ...period, [edge]: e.target.value });
                    }}
                  />
                </div>
              ))}
            </fieldset>
            <p className="text-sm text-muted">{t("statement.upload.periodHint")}</p>
            {load.isError ? (
              <AlertCard variant="danger" live title={t("errors:title")}>
                {translateError(load.error)}
              </AlertCard>
            ) : null}
            <div>
              <Button
                type="submit"
                disabled={!period.from || !period.to || !preview.data.first_day}
                loading={load.isPending}
                data-testid="statement-load"
              >
                <Upload aria-hidden="true" />
                {t("statement.upload.load")}
              </Button>
            </div>
          </form>
        </section>
      ) : null}
    </div>
  );
}

/** The first rows of the file, and the header row even when it stands lower. */
function headerRows(found: StatementInspect): StatementInspect["rows"] {
  if (found.rows.some((r) => r.row_no === found.header_row)) return found.rows;
  return [...found.rows, { row_no: found.header_row, text: found.columns.map((c) => c.name).join(" | ") }];
}

function Choice<T extends string>({
  name,
  label,
  hint,
  value,
  options,
  onChange,
  className,
}: {
  name: string;
  label: string;
  hint?: string;
  value: T | "";
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div className={className}>
      <div className="grid min-w-0 content-start gap-1.5">
        <Label id={`${name}-label`}>{label}</Label>
        <RadioGroup
          value={value}
          onValueChange={(v) => {
            onChange(v as T);
          }}
          aria-labelledby={`${name}-label`}
          className="flex flex-wrap gap-x-5 gap-y-2"
        >
          {options.map((o) => (
            <div key={o.value} className="flex items-center gap-2">
              <RadioGroupItem value={o.value} id={`${name}-${o.value}`} />
              <label htmlFor={`${name}-${o.value}`} className="text-sm text-fg">
                {o.label}
              </label>
            </div>
          ))}
        </RadioGroup>
        {hint ? <p className="text-xs text-muted">{hint}</p> : null}
      </div>
    </div>
  );
}

function ColumnSelect({
  role,
  found,
  value,
  required = false,
  onChange,
}: {
  role: StatementRole;
  found: StatementInspect;
  value: string;
  required?: boolean;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation("cashier");
  const samples = found.columns.find((c) => c.name === value)?.samples ?? [];
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <Label htmlFor={`statement-column-${role}`}>{t(`statement.roles.${role}`)}</Label>
      <Select
        value={value || (required ? "" : NO_COLUMN)}
        onValueChange={(v) => {
          onChange(v === NO_COLUMN ? "" : v);
        }}
      >
        <SelectTrigger id={`statement-column-${role}`} className="w-full min-w-0">
          <SelectValue placeholder={t("statement.upload.pickColumn")} />
        </SelectTrigger>
        <SelectContent>
          {required ? null : <SelectItem value={NO_COLUMN}>{t("statement.upload.noColumn")}</SelectItem>}
          {found.columns
            .filter((c) => c.name)
            .map((c) => (
              <SelectItem key={c.name} value={c.name}>
                <bdi>{c.name}</bdi>
              </SelectItem>
            ))}
        </SelectContent>
      </Select>
      {samples.length > 0 ? (
        <p className="text-xs break-words text-muted">
          {t("statement.upload.samples")}{" "}
          {samples.map((s, i) => (
            <span key={i}>
              {i > 0 ? " / " : null}
              <bdi>{s}</bdi>
            </span>
          ))}
        </p>
      ) : null}
    </div>
  );
}

/** ``oneWay``: one amount column without a direction, and nothing in it was read as money out. */
function PreviewResult({ seen, oneWay }: { seen: StatementPreview; oneWay: boolean }) {
  const { t } = useTranslation("cashier");
  const language = useLanguage();
  const n = (value: number) => formatNumber(value, language);
  return (
    <>
      <KpiGroup lead aria-label={t("statement.upload.previewTitle")}>
        <KpiCard
          bare
          hero
          headingLevel="h3"
          label={t("statement.upload.incoming")}
          value={n(seen.incoming_rows)}
          hint={<MoneyText value={seen.incoming_total} />}
        />
        <KpiCard bare headingLevel="h3" label={t("statement.upload.new")} value={n(seen.new_rows)} />
        <KpiCard
          bare
          headingLevel="h3"
          label={t("statement.upload.unread")}
          value={n(seen.unread_rows.length)}
          tone={seen.unread_rows.length > 0 ? "warning" : "primary"}
        />
        <KpiCard bare headingLevel="h3" label={t("statement.upload.outgoing")} value={n(seen.outgoing_rows)} />
      </KpiGroup>
      {seen.incoming_rows > 0 && seen.new_rows === 0 ? (
        <AlertCard variant="info" title={t("statement.upload.nothingNew")}>
          {t("statement.upload.nothingNewText")}
        </AlertCard>
      ) : null}
      {oneWay && seen.incoming_rows > 0 ? (
        <AlertCard variant="warning" title={t("statement.upload.oneWay")}>
          {t("statement.upload.oneWayText")}
        </AlertCard>
      ) : null}
      {seen.damaged_references > 0 ? (
        <AlertCard variant="warning" title={t("statement.upload.damaged", { count: seen.damaged_references })}>
          {t("statement.upload.damagedText")}
        </AlertCard>
      ) : null}
      {seen.unread_rows.length > 0 ? (
        <AlertCard variant="warning" title={t("statement.upload.unreadTitle", { count: seen.unread_rows.length })}>
          <p>{t("statement.upload.unreadText")}</p>
          <UnreadRows rows={seen.unread_rows} />
        </AlertCard>
      ) : null}
      {seen.sample.length > 0 ? (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold text-fg">{t("statement.upload.sampleTitle")}</h3>
          <ul className="divide-y divide-border rounded-control border border-border">
            {seen.sample.map((row) => (
              <li
                key={row.row_no}
                className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm"
              >
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="flex flex-wrap items-center gap-2">
                    <DateText value={row.booked_on} format="long" />
                    <bdi className="num break-all">{row.reference}</bdi>
                    {row.reference_damaged ? <Badge variant="warning">{t("statement.deposit.damaged")}</Badge> : null}
                  </span>
                  <span className="text-xs break-words text-muted">
                    <bdi>{[row.description, row.sender].filter(Boolean).join(" · ")}</bdi>
                  </span>
                </span>
                <MoneyText value={row.amount} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </>
  );
}
