import { useNavigate } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { Ban, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DataTable, DataTableOpenButton } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { SearchInput } from "@/components/SearchInput";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { PAGE_SIZE } from "../api";
import { QtyText } from "../components/common";
import { HeldBadge } from "../components/Held";
import { HoldDialog } from "../components/HoldDialog";
import { PharmacyNav } from "../components/PharmacyNav";
import { useHolds } from "../holds-api";
import { useNames } from "../lib/use-names";
import type { BatchHold, HoldStatus } from "../types";

const FILTERS = ["active", "released", "all"] as const;
type Filter = (typeof FILTERS)[number];

/** Batches kept back from patients: the ones held now first, and what became of the others. */
export function HoldsPage() {
  const { t } = useTranslation(["pharmacy", "errors"]);
  const translateError = useTranslateError();
  const navigate = useNavigate();
  const names = useNames();
  const canHold = usePermission("pharmacy.hold_batch");
  const [filter, setFilter] = useState<Filter>("active");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [holding, setHolding] = useState(false);
  const status: HoldStatus | undefined = filter === "all" ? undefined : filter;
  const holds = useHolds(status, q, page);

  const open = (hold: BatchHold) => {
    void navigate({ to: "/pharmacy/holds/$holdId", params: { holdId: String(hold.id) } });
  };

  const columns = useMemo<ColumnDef<BatchHold>[]>(
    () => [
      {
        id: "batch",
        header: t("holds.batch"),
        meta: { label: t("holds.batch"), className: "min-w-56 whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span className="font-medium">{names.item(row.original.batch)}</span>
            <bdi className="self-start num text-xs text-muted">{row.original.batch.batch_no}</bdi>
          </span>
        ),
      },
      {
        id: "reason",
        header: t("holds.reason"),
        meta: { label: t("holds.reason"), className: "min-w-64 whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{names.label(row.original.reason)}</span>
            {row.original.note ? <span className="line-clamp-2 text-xs text-muted">{row.original.note}</span> : null}
          </span>
        ),
      },
      {
        id: "store",
        header: t("batch.store"),
        meta: { label: t("batch.store") },
        cell: ({ row }) => (row.original.store ? names.name(row.original.store) : t("common.allStores")),
      },
      {
        id: "qty",
        header: t("holds.kept"),
        meta: { label: t("holds.kept"), align: "end" },
        cell: ({ row }) => <QtyText value={row.original.on_hand} unit={names.baseUnit(row.original.batch)} />,
      },
      {
        id: "by",
        header: t("holds.placed"),
        meta: { label: t("holds.placed") },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{names.person(row.original.placed_by)}</span>
            <DateText value={row.original.placed_at} format="datetime" className="text-xs text-muted" />
          </span>
        ),
      },
      {
        id: "status",
        header: t("holds.state"),
        meta: { label: t("holds.state") },
        cell: ({ row }) => <HoldState hold={row.original} />,
      },
    ],
    [t, names],
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("holds.title")}
        description={t("holds.description")}
        actions={
          canHold ? (
            <Button
              onClick={() => {
                setHolding(true);
              }}
              data-testid="hold-new"
            >
              <Plus aria-hidden="true" />
              {t("holds.new")}
            </Button>
          ) : null
        }
      />
      <PharmacyNav />
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <Tabs
          value={filter}
          onValueChange={(v) => {
            setFilter(v as Filter);
            setPage(1);
          }}
        >
          <TabsList aria-label={t("common.filter")} className="flex h-auto flex-wrap">
            {FILTERS.map((f) => (
              <TabsTrigger key={f} value={f} className="h-9 flex-none" data-testid={`holds-${f}`}>
                {f === "all" ? t("common.all") : t(`holds.filter.${f}`)}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <SearchInput
          label={t("holds.search")}
          placeholder={t("holds.searchPlaceholder")}
          onSearch={(v) => {
            setQ(v);
            setPage(1);
          }}
          className="sm:max-w-xs"
        />
      </div>
      {holds.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(holds.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={holds.data?.items ?? []}
          loading={holds.isPending}
          getRowId={(r) => String(r.id)}
          caption={t("holds.title")}
          onRowClick={open}
          rowLabel={(r) => t("holds.open", { name: names.item(r.batch), batch: r.batch.batch_no })}
          serverPagination={{ page, pageSize: PAGE_SIZE, count: holds.data?.count ?? 0, onPageChange: setPage }}
          minTableWidth={860}
          emptyState={
            <EmptyState
              bare
              size="compact"
              icon={<Ban />}
              title={t(filter === "active" ? "holds.emptyActive" : "holds.empty")}
            />
          }
          renderCard={(r, ctx) => (
            <div className="card-surface relative flex flex-col gap-1.5 p-4 text-sm" data-testid="hold-row">
              <span className="flex flex-wrap items-start justify-between gap-2">
                <span className="min-w-0 grow basis-40 break-words">
                  {ctx.open ? (
                    <DataTableOpenButton onOpen={ctx.open} label={ctx.openLabel}>
                      <span className="text-base font-semibold">{names.item(r.batch)}</span>
                    </DataTableOpenButton>
                  ) : (
                    <span className="text-base font-semibold">{names.item(r.batch)}</span>
                  )}
                </span>
                <HoldState hold={r} />
              </span>
              <span className="flex flex-wrap gap-x-3 gap-y-1 text-muted">
                <bdi className="num">{r.batch.batch_no}</bdi>
                <span>{r.store ? names.name(r.store) : t("common.allStores")}</span>
                <QtyText value={r.on_hand} unit={names.baseUnit(r.batch)} className="text-fg" />
              </span>
              <span className="break-words">{[names.label(r.reason), r.note].filter(Boolean).join(": ")}</span>
              <span className="text-xs text-muted">
                {t("holds.by", { name: names.person(r.placed_by) })} <DateText value={r.placed_at} format="datetime" />
              </span>
            </div>
          )}
        />
      )}
      <HoldDialog
        open={holding}
        onClose={() => {
          setHolding(false);
        }}
      />
    </div>
  );
}

function HoldState({ hold }: { hold: BatchHold }) {
  const { t } = useTranslation("pharmacy");
  return hold.release ? <Badge variant="neutral">{t("holds.released")}</Badge> : <HeldBadge />;
}
