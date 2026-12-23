import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { usePermission } from "@/lib/auth/hooks";

import { useReceiptWarnings } from "../api";
import { useNames } from "../lib/use-names";
import { UnitAmount } from "./price-status";

/**
 * Received items that cost more than a list sells them for (FEATURES 8.15). A warning only:
 * goods are always received, and the price is changed by whoever keeps the price lists.
 */
export function ReceiptPriceWarnings({ receiptId }: { receiptId: number }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const allowed = usePermission(["pharmacy.view", "catalog.view_prices"]);
  const canPrice = usePermission("catalog.manage_prices");
  const warnings = useReceiptWarnings(receiptId, allowed);
  if (!warnings.data || warnings.data.length === 0) return null;
  return (
    <div data-testid="receipt-price-warnings">
      <AlertCard
        variant="warning"
        title={t("margins.receiptTitle")}
        action={
          canPrice ? (
            <Link
              to="/pharmacy/margins"
              search={{ status: "below_cost" }}
              className="inline-flex min-h-11 items-center font-medium underline md:min-h-6"
            >
              {t("margins.reviewPrices")}
            </Link>
          ) : undefined
        }
      >
        <p>{canPrice ? t("margins.receiptTextManager") : t("margins.receiptText")}</p>
        <ul className="mt-2 grid gap-1.5">
          {warnings.data.map((w) => (
            <li key={`${String(w.line_id)}-${String(w.price_list.id)}`} className="grid gap-x-3 sm:flex sm:flex-wrap">
              <span className="font-medium">{names.item(w)}</span>
              <span className="flex flex-wrap gap-x-3">
                <span>
                  {t("margins.costPer", { unit: names.baseUnit(w) })} <UnitAmount value={w.unit_cost} missing="" />
                </span>
                <span>
                  {names.name(w.price_list)}: <UnitAmount value={w.price} missing="" />
                </span>
              </span>
            </li>
          ))}
        </ul>
      </AlertCard>
    </div>
  );
}
