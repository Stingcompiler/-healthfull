import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DateText } from "@/components/DateText";
import { Skeleton } from "@/components/ui/skeleton";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { useItemMargin } from "../api";
import { useNames } from "../lib/use-names";
import type { StockItem } from "../types";
import { PercentText, PriceStatusBadge, UnitAmount } from "./price-status";

/** What the item costs and what each price list earns on it (FEATURES 8.15). */
export function ItemMarginSection({ item }: { item: StockItem }) {
  const { t } = useTranslation("pharmacy");
  const translateError = useTranslateError();
  const names = useNames();
  const allowed = usePermission(["pharmacy.view", "catalog.view_prices"]);
  const margin = useItemMargin(item.id, allowed);
  if (!allowed) return null;
  const data = margin.data;
  const losing = (data?.lists ?? []).filter((l) => l.status === "below_cost" || l.status === "zero_price");
  return (
    <section
      className="card-surface grid min-w-0 content-start gap-3 p-4 md:p-(--d-card-pad) lg:col-span-2"
      aria-labelledby="item-margin"
      data-testid="item-margin"
    >
      <div>
        <h2 id="item-margin" className="text-base font-semibold">
          {t("margins.itemTitle")}
        </h2>
        <p className="text-sm text-muted">{t("margins.perUnit", { unit: names.baseUnit(item) })}</p>
      </div>
      {margin.isError ? (
        <AlertCard variant="danger" title={translateError(margin.error)} />
      ) : !data ? (
        <Skeleton className="h-24" />
      ) : (
        <>
          {losing.length > 0 ? (
            <AlertCard variant="danger" title={t("margins.belowCostTitle")}>
              {t("margins.belowCostOn", {
                lists: names.list(losing.map((l) => names.name(l.price_list))),
              })}
            </AlertCard>
          ) : null}
          <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-muted">{t("margins.latestCost")}</dt>
              <dd className="flex flex-wrap items-baseline gap-x-2">
                <UnitAmount value={data.latest_cost} missing={t("margins.noCost")} />
                {data.latest_cost_on ? <DateText value={data.latest_cost_on} className="text-xs text-muted" /> : null}
              </dd>
            </div>
            <div>
              <dt className="text-muted">{t("margins.highestCost")}</dt>
              <dd>
                <UnitAmount value={data.highest_cost_on_hand} missing={t("margins.noneOnHand")} />
              </dd>
            </div>
            <div>
              <dt className="text-muted">{t("margins.usedCost")}</dt>
              <dd>
                <UnitAmount value={data.cost} missing={t("margins.noCost")} className="font-semibold" />
              </dd>
            </div>
          </dl>
          {data.lists.length === 0 ? (
            <p className="text-sm text-muted">{t("margins.noLists")}</p>
          ) : (
            <ul className="grid gap-2 text-sm lg:grid-cols-2" data-testid="item-margin-lists">
              {data.lists.map((l) => (
                <li key={l.price_list.id} className="grid gap-1.5 rounded-control border border-border px-3 py-2">
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-medium">{names.name(l.price_list)}</span>
                    <PriceStatusBadge status={l.status} />
                  </span>
                  <span className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
                    <span>
                      {t("margins.columns.price")}:{" "}
                      <UnitAmount value={l.price} missing={t("margins.status.no_price")} />
                    </span>
                    <span>
                      {t("margins.columns.margin")}: <PercentText value={l.margin_percent} />
                    </span>
                    <span>
                      {t("margins.columns.markup")}: <PercentText value={l.markup_percent} />
                    </span>
                    {l.suggested_price !== null ? (
                      <span>
                        {t("margins.columns.suggested")}: <UnitAmount value={l.suggested_price} missing="" />
                      </span>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
