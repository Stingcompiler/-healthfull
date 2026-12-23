import { useTranslation } from "react-i18next";

import { ChevronNext, ChevronPrev } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { centerToday } from "@/features/patients/lib";
import { formatDate } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";

import { monthOf, shiftMonth } from "../lib/months";

/** "December 2026". */
export function MonthText({ month }: { month: string }) {
  return <span className="whitespace-nowrap">{formatDate(month, useLanguage(), "month")}</span>;
}

/** Steps through the months, never past the current one. */
export function MonthStepper({ month, onChange }: { month: string; onChange: (month: string) => void }) {
  const { t } = useTranslation("doctorshares");
  return (
    <div className="flex items-center gap-1" role="group" aria-label={t("month.label")}>
      <Button
        variant="outline"
        size="icon"
        aria-label={t("month.previous")}
        data-testid="month-previous"
        onClick={() => {
          onChange(shiftMonth(month, -1));
        }}
      >
        <ChevronPrev aria-hidden="true" />
      </Button>
      <span className="min-w-36 text-center font-semibold" aria-live="polite" data-testid="month-current">
        <MonthText month={month} />
      </span>
      <Button
        variant="outline"
        size="icon"
        aria-label={t("month.next")}
        data-testid="month-next"
        disabled={month >= monthOf(centerToday())}
        onClick={() => {
          onChange(shiftMonth(month, 1));
        }}
      >
        <ChevronNext aria-hidden="true" />
      </Button>
    </div>
  );
}
