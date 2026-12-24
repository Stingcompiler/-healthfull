import { useNavigate } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { Can } from "@/components/Can";
import { PageHeader } from "@/components/PageHeader";
import { SearchInput } from "@/components/SearchInput";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTranslateError } from "@/lib/api/translate-error";

import { PAGE_SIZE, useVouchers } from "../api";
import { PayablesNav } from "../components/PayablesNav";
import { VoucherDialog } from "../components/VoucherDialog";
import { VoucherList } from "../components/VoucherList";
import type { Voucher, VoucherStatus } from "../types";

type Filter = VoucherStatus | "all";
const FILTERS: readonly Filter[] = ["all", "requested", "approved", "paid", "rejected"];

/** Every voucher: expenses, supplier payments and doctor payouts (FEATURES 6.13). */
export function VouchersPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const data = useVouchers({ page, status: filter === "all" ? undefined : filter, q });
  const open = (v: Pick<Voucher, "id">) =>
    void navigate({ to: "/payables/vouchers/$voucherId", params: { voucherId: String(v.id) } });
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader
        title={t("vouchers.title")}
        description={t("vouchers.description")}
        actions={
          <Can permission="payables.record">
            <Button
              data-testid="new-expense"
              onClick={() => {
                setAdding(true);
              }}
            >
              <Plus aria-hidden="true" />
              {t("vouchers.newExpense")}
            </Button>
          </Can>
        }
      />
      <PayablesNav />
      <div className="flex flex-wrap items-center gap-3">
        <Tabs
          value={filter}
          onValueChange={(v) => {
            setFilter(v as Filter);
            setPage(1);
          }}
        >
          <TabsList aria-label={t("vouchers.filter")} className="flex h-auto flex-wrap">
            {FILTERS.map((f) => (
              <TabsTrigger key={f} value={f} className="h-9 flex-none" data-testid={`filter-${f}`}>
                {f === "all" ? t("vouchers.all") : t(`status.${f}`)}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <SearchInput
          label={t("vouchers.search")}
          placeholder={t("vouchers.search")}
          className="w-full sm:max-w-xs"
          onSearch={(value) => {
            setQ(value);
            setPage(1);
          }}
        />
      </div>
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <VoucherList
          vouchers={data.data?.items ?? []}
          loading={data.isPending}
          caption={t("vouchers.title")}
          empty={t("vouchers.empty")}
          onOpen={open}
          serverPagination={{ page, pageSize: PAGE_SIZE, count: data.data?.count ?? 0, onPageChange: setPage }}
        />
      )}
      <VoucherDialog
        subject={adding ? { kind: "expense" } : null}
        onClose={() => {
          setAdding(false);
        }}
        onCreated={open}
      />
    </div>
  );
}
