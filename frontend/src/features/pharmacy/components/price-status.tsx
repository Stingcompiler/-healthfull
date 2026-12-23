import { useTranslation } from "react-i18next";

import { MoneyText } from "@/components/MoneyText";
import { Badge } from "@/components/ui/badge";
import { formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

import { useNames } from "../lib/use-names";
import type { PriceStatus } from "../types";

const VARIANT = {
  below_cost: "danger",
  zero_price: "danger",
  below_target: "warning",
  no_price: "neutral",
  no_cost: "neutral",
  ok: "success",
} as const satisfies Record<PriceStatus, string>;

/** How a price stands against the cost. A missing price or cost is its own status. */
export function PriceStatusBadge({ status }: { status: PriceStatus }) {
  const { t } = useTranslation("pharmacy");
  return (
    <Badge variant={VARIANT[status]} data-status={status}>
      {t(`margins.status.${status}`)}
    </Badge>
  );
}

/** A cost or price of one base unit, or the words for "none recorded". */
export function UnitAmount({
  value,
  missing,
  className,
}: {
  value: string | null;
  missing: string;
  className?: string;
}) {
  if (value === null) return <span className={cn("text-muted", className)}>{missing}</span>;
  return <MoneyText value={value} maxDecimals={4} currency={false} className={className} />;
}

/** A margin or markup; none can be worked out without both a price and a cost. */
export function PercentText({ value, className }: { value: string | null; className?: string }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  if (value === null) {
    return (
      <span className={cn("text-muted", className)} aria-label={t("margins.notKnown")}>
        —
      </span>
    );
  }
  return (
    <bdi className={cn("num", value.startsWith("-") && "text-danger-fg", className)}>
      {formatPercent(value, names.language)}
    </bdi>
  );
}
