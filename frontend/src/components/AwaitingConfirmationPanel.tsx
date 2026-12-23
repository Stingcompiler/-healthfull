import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { Button } from "@/components/ui/button";
import type { components } from "@/lib/api/schema";
import { formatNumber } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";
import { pickName } from "@/lib/names";

type AwaitingLine = components["schemas"]["AwaitingLineOut"];

const FIRST_ROWS = 5;

export interface AwaitingConfirmationPanelProps {
  lines: readonly AwaitingLine[] | undefined;
  /** A line left the list (its transfer was confirmed or rejected): refresh the work list. */
  onReleased: () => void;
}

/**
 * Why a paid patient is not in the work list (ADR 0033): the money came by a transfer nobody has
 * confirmed yet. Says who can release the service; shows nothing when no line waits, which is
 * always the case while the policy is off. No amounts: the lab and the nurse see this too.
 */
export function AwaitingConfirmationPanel({ lines, onReleased }: AwaitingConfirmationPanelProps) {
  const { t } = useTranslation();
  const language = useLanguage();
  const [all, setAll] = useState(false);
  const seen = useRef<ReadonlySet<number>>(new Set());

  useEffect(() => {
    if (!lines) return;
    const now = new Set(lines.map((l) => l.id));
    const released = [...seen.current].some((id) => !now.has(id));
    seen.current = now;
    if (released) onReleased();
  }, [lines, onReleased]);

  if (!lines?.length) return null;
  const title = t("awaiting.title", { n: formatNumber(lines.length, language) });
  const shown = all ? lines : lines.slice(0, FIRST_ROWS);
  return (
    <section data-testid="awaiting-confirmation" aria-label={title}>
      <AlertCard variant="warning" title={title}>
        <p>{t("awaiting.hint")}</p>
        <ul className="mt-2 divide-y divide-warning-border">
          {shown.map((line) => (
            <li
              key={line.id}
              data-testid="awaiting-line"
              data-line-id={line.id}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-1.5"
            >
              <span className="min-w-0 break-words">
                <span className="font-semibold">
                  {pickName({ ar: line.patient.full_name_ar, en: line.patient.full_name_en }, language)}
                </span>{" "}
                <bdi className="num text-xs">{line.patient.file_no}</bdi>
              </span>
              <span className="flex min-w-0 flex-wrap items-baseline gap-x-3">
                <span className="min-w-0 break-words">
                  {pickName({ ar: line.service.name_ar, en: line.service.name_en }, language)}
                </span>
                {line.quantity > 1 ? <span>{t("serviceLine.quantity", { count: line.quantity })}</span> : null}
                {line.paid_at ? <DateText value={line.paid_at} format="time" className="text-xs" /> : null}
              </span>
            </li>
          ))}
        </ul>
        {lines.length > FIRST_ROWS ? (
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={all}
            onClick={() => {
              setAll((v) => !v);
            }}
          >
            {all ? t("awaiting.showLess") : t("awaiting.showAll", { n: formatNumber(lines.length, language) })}
          </Button>
        ) : null}
      </AlertCard>
    </section>
  );
}
