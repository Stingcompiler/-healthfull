import { Link } from "@tanstack/react-router";
import { Ban } from "lucide-react";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { useNames } from "../lib/use-names";
import type { BatchHoldRef } from "../types";
import { QtyText } from "./common";

/** The mark of a batch on hold: it is in the store, and nobody may be given it (ADR 0037). */
export function HeldBadge() {
  const { t } = useTranslation("pharmacy");
  return (
    <Badge variant="danger" data-testid="held-badge">
      <Ban aria-hidden="true" />
      {t("holds.held")}
    </Badge>
  );
}

/** Why a batch is on hold, who said so and when, with a link to the hold. */
export function HeldNote({ hold, className }: { hold: BatchHoldRef; className?: string }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  return (
    <span className={cn("grid min-w-0 gap-0.5 text-sm", className)} data-testid="held-note">
      <Link
        to="/pharmacy/holds/$holdId"
        params={{ holdId: String(hold.id) }}
        className="font-medium break-words text-danger-fg underline-offset-2 hover:underline"
      >
        {[names.label(hold.reason), hold.note].filter(Boolean).join(": ")}
      </Link>
      <span className="text-xs text-muted">
        {t("holds.by", { name: names.person(hold.placed_by) })} <DateText value={hold.placed_at} format="datetime" />
      </span>
    </span>
  );
}

/**
 * "Of it on hold: 12 tablets", only when there is any. With `apart`, beside a quantity that
 * already leaves the held units out: "On hold: 12 tablets".
 */
export function HeldUnits({
  value,
  unit,
  apart = false,
  className,
}: {
  value: number;
  unit: string;
  apart?: boolean;
  className?: string;
}) {
  const { t } = useTranslation("pharmacy");
  if (value === 0) return null;
  return (
    <span className={cn("text-sm text-danger-fg", className)} data-testid="held-units">
      {t(apart ? "holds.apart" : "holds.ofIt")} <QtyText value={value} unit={unit} />
    </span>
  );
}
