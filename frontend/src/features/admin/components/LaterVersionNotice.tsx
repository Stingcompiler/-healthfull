import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";

import { useVersionStart } from "../hooks";
import type { PriceListOut } from "../types";

/** A version planned before this change still replaces it on its day: say so. */
export function LaterVersionNotice({ list, except }: { list: PriceListOut; except?: number }) {
  const { t } = useTranslation("admin");
  const startOf = useVersionStart();
  const later = list.versions
    .filter((v) => v.status === "scheduled" && v.id !== except)
    .sort((a, b) => a.starts_at.localeCompare(b.starts_at))[0];
  if (!later) return null;
  return (
    <AlertCard variant="info" title={t("prices.laterTitle", { date: startOf(later) })}>
      {t("prices.laterText")}
    </AlertCard>
  );
}
