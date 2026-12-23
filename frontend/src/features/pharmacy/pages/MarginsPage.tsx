import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { Scale, WandSparkles } from "lucide-react";
import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DataTable } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { SearchInput } from "@/components/SearchInput";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";
import { formatNumber, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

import { MARGIN_PAGE_SIZE, useMargins } from "../api";
import { LabeledField, QtyText } from "../components/common";
import { PharmacyNav } from "../components/PharmacyNav";
import { PercentText, PriceStatusBadge, UnitAmount } from "../components/price-status";
import { ReviewPricesDialog, type PriceChange } from "../components/ReviewPricesDialog";
import type { MarginSearch } from "../lib/margin-search";
import { parsePrice } from "../lib/qty";
import { useNames } from "../lib/use-names";
import { PRICE_STATUSES, type PriceStatus, type StockMargin } from "../types";

const ALL = "all";

/** New prices being prepared for one list, and the version of it they were judged against. */
interface Drafts {
  listId: number;
  versionId: number;
  changes: ReadonlyMap<number, PriceChange>;
}

interface DraftsValue {
  changes: ReadonlyMap<number, PriceChange>;
  setPrice: (item: StockMargin, price: string) => void;
}

const DraftsContext = createContext<DraftsValue>({ changes: new Map(), setPrice: () => undefined });

function changeOf(item: StockMargin, price: string): PriceChange {
  return {
    serviceId: item.service_id,
    name: { item_name: item.item_name, item_name_ar: item.item_name_ar },
    current: item.price,
    price,
  };
}

/**
 * What every item costs against what one price list sells it for (FEATURES 8.15). Whoever keeps
 * the prices takes the suggested ones or types others, reviews them and applies them together as
 * one new version of the list (ADR 0031, 0032). Nothing here stops a sale.
 */
export function MarginsPage() {
  const { t } = useTranslation(["pharmacy", "errors", "common"]);
  const translateError = useTranslateError();
  const names = useNames();
  const navigate = useNavigate();
  const search: MarginSearch = useSearch({ strict: false });
  const canPrice = usePermission("catalog.manage_prices");
  const canSetPolicy = usePermission("core.manage_settings");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [listId, setListId] = useState<number | undefined>(undefined);
  const [drafts, setDrafts] = useState<Drafts | null>(null);
  const [reviewing, setReviewing] = useState(false);

  const margins = useMargins({ q, priceListId: listId, status: search.status, page });
  const data = margins.data;
  const list = data?.price_list ?? null;
  const changes = useMemo<ReadonlyMap<number, PriceChange>>(() => drafts?.changes ?? new Map(), [drafts]);
  const outdated =
    drafts !== null && list !== null && list.id === drafts.listId && list.version_id !== drafts.versionId;
  const bad = [...changes.values()].filter((c) => parsePrice(c.price) === null).length;

  const update = useCallback(
    (edit: (next: Map<number, PriceChange>) => void) => {
      if (!list) return;
      setDrafts((prev) => {
        const next = new Map(prev?.changes);
        edit(next);
        if (next.size === 0) return null;
        return { listId: list.id, versionId: prev?.versionId ?? list.version_id, changes: next };
      });
    },
    [list],
  );
  const setPrice = useCallback(
    (item: StockMargin, price: string) => {
      update((next) => {
        if (price.trim() === "") next.delete(item.service_id);
        else next.set(item.service_id, changeOf(item, price));
      });
    },
    [update],
  );
  const draftsValue = useMemo(() => ({ changes, setPrice }), [changes, setPrice]);

  // In one go only for items already on the list: a contract may leave an item out on purpose,
  // so adding one is always done item by item.
  const unused = (data?.items ?? []).filter(
    (i) => i.suggested_price !== null && i.price !== null && !changes.has(i.service_id),
  );
  const takeSuggested = () => {
    update((next) => {
      for (const item of unused) {
        if (item.suggested_price !== null) next.set(item.service_id, changeOf(item, item.suggested_price));
      }
    });
  };

  const setStatus = (value: string) => {
    setPage(1);
    void navigate({
      to: "/pharmacy/margins",
      search: value === ALL ? {} : { status: value as PriceStatus },
      replace: true,
    });
  };

  // The columns never depend on the drafts: a new cell function would remount the inputs and
  // drop the focus on every key. The cells read them from DraftsContext.
  const columns = useMemo<ColumnDef<StockMargin>[]>(() => {
    const shown: ColumnDef<StockMargin>[] = [
      {
        id: "item",
        header: t("margins.columns.item"),
        meta: { label: t("margins.columns.item") },
        cell: ({ row }) => <ItemCell item={row.original} />,
      },
      {
        id: "cost",
        header: t("margins.columns.cost"),
        meta: { label: t("margins.columns.cost"), align: "end" },
        cell: ({ row }) => <CostCell item={row.original} />,
      },
      {
        id: "price",
        header: t("margins.columns.price"),
        meta: { label: t("margins.columns.price"), align: "end" },
        cell: ({ row }) => <UnitAmount value={row.original.price} missing={t("margins.noPrice")} />,
      },
      {
        id: "margin",
        header: t("margins.columns.margin"),
        meta: { label: t("margins.columns.margin"), align: "end" },
        cell: ({ row }) => <PercentText value={row.original.margin_percent} />,
      },
      {
        id: "markup",
        header: t("margins.columns.markup"),
        meta: { label: t("margins.columns.markup"), align: "end" },
        cell: ({ row }) => <PercentText value={row.original.markup_percent} />,
      },
      {
        id: "status",
        header: t("margins.columns.status"),
        meta: { label: t("margins.columns.status") },
        cell: ({ row }) => <StatusCell item={row.original} />,
      },
    ];
    if (canPrice) {
      shown.push({
        id: "newPrice",
        header: t("margins.columns.newPrice"),
        meta: { label: t("margins.columns.newPrice"), className: "w-48" },
        cell: ({ row }) => <NewPriceInput item={row.original} />,
      });
    }
    return shown;
  }, [t, canPrice]);

  const target = data?.target_markup_percent ?? null;
  const total = data ? PRICE_STATUSES.reduce((sum, s) => sum + data.counts[s], 0) : 0;

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("margins.title")} description={t("margins.description")} />
      <PharmacyNav />
      {data ? (
        <AlertCard variant="info" title={target === null ? t("margins.noTargetTitle") : t("margins.targetTitle")}>
          {target === null
            ? t("margins.noTargetText")
            : t("margins.targetText", {
                percent: formatPercent(target, names.language),
                step: formatNumber(Number(data.suggested_price_step), names.language),
              })}{" "}
          {canSetPolicy ? (
            <Link to="/administration/policies" className="font-medium whitespace-nowrap underline">
              {t("margins.openPolicies")}
            </Link>
          ) : null}
        </AlertCard>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-end">
        <LabeledField label={t("margins.priceList")} className="lg:w-64">
          {(id) => (
            <Select
              value={list ? String(list.id) : ""}
              // The prices being prepared belong to this list: finish or clear them first.
              disabled={drafts !== null || !list}
              onValueChange={(v) => {
                setPage(1);
                setListId(Number(v));
              }}
            >
              <SelectTrigger id={id} className="h-11 w-full md:h-10" data-testid="margin-list">
                <SelectValue placeholder={t("margins.noLists")} />
              </SelectTrigger>
              <SelectContent>
                {(data?.price_lists ?? []).map((l) => (
                  <SelectItem key={l.id} value={String(l.id)}>
                    {names.name(l)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </LabeledField>
        <LabeledField label={t("margins.columns.status")} className="lg:w-64">
          {(id) => (
            <Select value={search.status ?? ALL} onValueChange={setStatus}>
              <SelectTrigger id={id} className="h-11 w-full md:h-10" data-testid="margin-status">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>
                  {t("common.all")} ({formatNumber(total, names.language)})
                </SelectItem>
                {PRICE_STATUSES.map((s) => (
                  <SelectItem key={s} value={s}>
                    {t(`margins.status.${s}`)} ({formatNumber(data?.counts[s] ?? 0, names.language)})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </LabeledField>
        <SearchInput
          label={t("margins.search")}
          placeholder={t("margins.search")}
          loading={margins.isFetching && !margins.isPending}
          onSearch={(text) => {
            setPage(1);
            setQ(text);
          }}
          className="sm:col-span-2 lg:max-w-xs"
        />
        {canPrice && unused.length > 0 ? (
          <Button variant="outline" onClick={takeSuggested} className="lg:ms-auto" data-testid="margin-use-all">
            <WandSparkles aria-hidden="true" />
            {t("margins.useAll", { count: unused.length })}
          </Button>
        ) : null}
      </div>
      {margins.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(margins.error)}
        </AlertCard>
      ) : (
        <DraftsContext.Provider value={draftsValue}>
          <DataTable
            columns={columns}
            data={data?.items ?? []}
            loading={margins.isPending}
            getRowId={(r) => String(r.item_id)}
            caption={t("margins.title")}
            minTableWidth={canPrice ? 920 : 780}
            serverPagination={{ page, pageSize: MARGIN_PAGE_SIZE, count: data?.count ?? 0, onPageChange: setPage }}
            emptyState={
              <EmptyState
                bare
                size="compact"
                icon={<Scale />}
                title={data && !list ? t("margins.noLists") : t("margins.empty")}
              />
            }
            renderCard={(r) => (
              <div className="card-surface flex flex-col gap-3 p-4 text-sm" data-testid="margin-row">
                <div className="flex items-start justify-between gap-2">
                  <ItemCell item={r} />
                </div>
                <StatusCell item={r} />
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
                  <div>
                    <dt className="text-muted">{t("margins.columns.cost")}</dt>
                    <dd>
                      <CostCell item={r} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted">{t("margins.columns.price")}</dt>
                    <dd>
                      <UnitAmount value={r.price} missing={t("margins.noPrice")} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted">{t("margins.columns.margin")}</dt>
                    <dd>
                      <PercentText value={r.margin_percent} />
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted">{t("margins.columns.markup")}</dt>
                    <dd>
                      <PercentText value={r.markup_percent} />
                    </dd>
                  </div>
                </dl>
                {canPrice ? <NewPriceInput item={r} labelled /> : null}
              </div>
            )}
          />
        </DraftsContext.Provider>
      )}
      {drafts ? (
        <div
          className="sticky bottom-20 z-20 flex flex-col gap-3 rounded-card border border-warning-border bg-warning-bg p-3 text-warning-fg shadow-overlay sm:flex-row sm:items-center sm:justify-between lg:bottom-4"
          data-testid="margin-drafts"
        >
          <span className="text-sm font-medium">
            {outdated
              ? t("margins.outdated")
              : bad > 0
                ? t("margins.badPrices", { count: bad })
                : t("margins.prepared", { count: changes.size })}
          </span>
          <span className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              onClick={() => {
                setDrafts(null);
              }}
            >
              {t("margins.clear")}
            </Button>
            {outdated ? (
              <Button
                onClick={() => {
                  setDrafts({ ...drafts, versionId: list.version_id });
                }}
                data-testid="margin-keep"
              >
                {t("margins.keepPrices")}
              </Button>
            ) : (
              <Button
                disabled={bad > 0}
                onClick={() => {
                  setReviewing(true);
                }}
                data-testid="margin-review"
              >
                {t("margins.review")}
              </Button>
            )}
          </span>
        </div>
      ) : null}
      {reviewing && drafts && list ? (
        <ReviewPricesDialog
          listId={drafts.listId}
          listName={names.name(list)}
          versionId={drafts.versionId}
          changes={[...changes.values()]}
          onClose={() => {
            setReviewing(false);
          }}
          onRefused={() => void margins.refetch()}
          onApplied={() => {
            setReviewing(false);
            setDrafts(null);
          }}
        />
      ) : null}
    </div>
  );
}

function ItemCell({ item }: { item: StockMargin }) {
  const names = useNames();
  return (
    <span className="flex min-w-0 flex-col">
      <Link
        to="/pharmacy/items/$itemId"
        params={{ itemId: String(item.item_id) }}
        className="font-medium text-primary-strong hover:underline"
      >
        {names.item(item)}
      </Link>
      <span className="flex flex-wrap gap-x-2 text-xs text-muted">
        <bdi className="num">{item.service_code}</bdi>
        <QtyText value={item.on_hand} unit={names.baseUnit(item)} />
      </span>
    </span>
  );
}

/** The cost the price is judged by, and the other one when they differ. */
function CostCell({ item }: { item: StockMargin }) {
  const { t } = useTranslation("pharmacy");
  const { latest_cost: latest, highest_cost_on_hand: highest } = item;
  return (
    <span className="inline-flex flex-col">
      <UnitAmount value={item.cost} missing={t("margins.noCost")} />
      {latest !== null && highest !== null && latest !== highest ? (
        <span className="text-xs text-muted">
          {item.cost === latest ? t("margins.onHandShort") : t("margins.latestShort")}{" "}
          <UnitAmount value={item.cost === latest ? highest : latest} missing="" className="font-normal" />
        </span>
      ) : null}
    </span>
  );
}

function StatusCell({ item }: { item: StockMargin }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  return (
    <span className="flex flex-col items-start gap-1">
      <PriceStatusBadge status={item.status} />
      {item.below_cost_lists.length > 0 ? (
        <span className="text-xs text-danger-fg">
          {t("margins.belowCostOn", { lists: names.list(item.below_cost_lists.map((l) => names.name(l))) })}
        </span>
      ) : null}
    </span>
  );
}

function NewPriceInput({ item, labelled = false }: { item: StockMargin; labelled?: boolean }) {
  const { t } = useTranslation("pharmacy");
  const names = useNames();
  const { changes, setPrice } = useContext(DraftsContext);
  const typed = changes.get(item.service_id)?.price ?? "";
  const bad = typed !== "" && parsePrice(typed) === null;
  const suggested = item.suggested_price;
  const label = t("margins.newPriceOf", { item: names.item(item) });
  return (
    <span className="grid gap-1">
      {labelled ? <span className="text-muted">{t("margins.columns.newPrice")}</span> : null}
      <Input
        value={typed}
        onChange={(e) => {
          setPrice(item, e.target.value);
        }}
        inputMode="decimal"
        dir="ltr"
        aria-label={label}
        aria-invalid={bad || undefined}
        className={cn("h-11 md:h-9", bad && "border-danger")}
        data-testid={`margin-price-${item.service_code}`}
      />
      {bad ? <span className="text-xs text-danger-fg">{t("validation.price")}</span> : null}
      {suggested !== null && typed === "" ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-11 justify-self-start md:h-8"
          onClick={() => {
            setPrice(item, suggested);
          }}
          aria-label={t("margins.useSuggestedFor", { item: names.item(item) })}
          data-testid={`margin-suggest-${item.service_code}`}
        >
          {t("margins.useSuggested")} <UnitAmount value={suggested} missing="" />
        </Button>
      ) : null}
    </span>
  );
}
