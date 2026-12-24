import { useTranslation } from "react-i18next";

import { Badge } from "@/components/ui/badge";
import { formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

import { useNames } from "../lib/use-names";
import type { TemperatureReading } from "../types";

/** A temperature with its unit, the minus sign on the right side in Arabic too. */
export function Celsius({ value, className }: { value: string; className?: string }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  return (
    <span className={cn("tabular whitespace-nowrap", className)}>
      <bdi dir="ltr" className="num">
        {formatNumber(Number(value), names.language, { minimumFractionDigits: 1 })}
      </bdi>{" "}
      {t("temperature.unit")}
    </span>
  );
}

/** "2.0 to 8.0 °C", the limits a person entered for the place. */
export function Limits({ low, high }: { low: string; high: string }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const show = (value: string) => formatNumber(Number(value), names.language, { minimumFractionDigits: 1 });
  return (
    <span className="tabular whitespace-nowrap">
      <bdi dir="ltr">{show(low)}</bdi> {t("temperature.to")} <bdi dir="ltr">{show(high)}</bdi> {t("temperature.unit")}
    </span>
  );
}

/** Whether a reading was outside the limits, and on which side. */
export function BreachBadge({ breach }: { breach: TemperatureReading["breach"] }) {
  const { t } = useTranslation("pharmacy");
  if (breach === null) return null;
  return <Badge variant="danger">{t(`temperature.breach.${breach}`)}</Badge>;
}
