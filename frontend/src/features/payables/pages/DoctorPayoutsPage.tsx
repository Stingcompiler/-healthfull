import { useNavigate } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { Banknote, FileText, Stethoscope } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { DataTable, type DataTableRowAction } from "@/components/DataTable";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { MonthText } from "@/features/doctorshares/components/MonthStepper";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import { PAGE_SIZE, useDoctorPayables } from "../api";
import { PayablesNav } from "../components/PayablesNav";
import { MoneyFact } from "../components/VoucherBits";
import { VoucherDialog } from "../components/VoucherDialog";
import type { DoctorPayable } from "../types";

const AMOUNTS = ["amount_due", "paid", "waiting", "remaining"] as const;

/** Approved doctor statements and what was paid of each (FEATURES 6.13, ADR 0035). */
export function DoctorPayoutsPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const names = useShareNames();
  const navigate = useNavigate();
  const canRecord = usePermission("payables.record");
  const canSeeShares = usePermission("doctor_shares.view");
  const [openOnly, setOpenOnly] = useState(true);
  const [page, setPage] = useState(1);
  const [paying, setPaying] = useState<DoctorPayable | null>(null);
  const data = useDoctorPayables({ page, openOnly });

  const actions = (s: DoctorPayable): DataTableRowAction[] => [
    ...(canRecord && s.remaining !== "0.00"
      ? [
          {
            label: t("doctors.pay"),
            icon: <Banknote />,
            onSelect: () => {
              setPaying(s);
            },
          },
        ]
      : []),
    ...(canSeeShares
      ? [
          {
            label: t("doctors.statement"),
            icon: <FileText />,
            onSelect: () => void navigate({ to: "/doctor-shares/$statementId", params: { statementId: String(s.id) } }),
          },
        ]
      : []),
  ];

  const columns = useMemo<ColumnDef<DoctorPayable>[]>(
    () => [
      {
        id: "doctor",
        header: t("doctors.doctor"),
        meta: { label: t("doctors.doctor"), className: "min-w-48 whitespace-normal" },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{names.text(row.original.doctor_name_ar, row.original.doctor_name_en)}</span>
            <bdi className="num text-xs text-muted">{row.original.number}</bdi>
          </span>
        ),
      },
      {
        id: "month",
        header: t("doctors.month"),
        meta: { label: t("doctors.month") },
        cell: ({ row }) => <MonthText month={row.original.period_start} />,
      },
      ...AMOUNTS.map((key): ColumnDef<DoctorPayable> => ({
        id: key,
        header: t(`doctors.${key}`),
        meta: { label: t(`doctors.${key}`), align: "end" },
        cell: ({ row }) => (
          <MoneyText
            value={row.original[key]}
            currency={false}
            className={key === "remaining" ? "font-semibold" : undefined}
          />
        ),
      })),
    ],
    [t, names],
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("doctors.title")} description={t("doctors.description")} />
      <PayablesNav />
      <Tabs
        value={openOnly ? "open" : "all"}
        onValueChange={(v) => {
          setOpenOnly(v === "open");
          setPage(1);
        }}
      >
        <TabsList aria-label={t("vouchers.filter")}>
          <TabsTrigger value="open">{t("doctors.open")}</TabsTrigger>
          <TabsTrigger value="all">{t("vouchers.all")}</TabsTrigger>
        </TabsList>
      </Tabs>
      {data.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(data.error)}
        </AlertCard>
      ) : (
        <DataTable
          columns={columns}
          data={data.data?.items ?? []}
          loading={data.isPending}
          getRowId={(s) => String(s.id)}
          caption={t("doctors.title")}
          rowActions={actions}
          serverPagination={{ page, pageSize: PAGE_SIZE, count: data.data?.count ?? 0, onPageChange: setPage }}
          minTableWidth={860}
          emptyState={
            <EmptyState
              bare
              size="compact"
              icon={<Stethoscope />}
              title={t("doctors.empty")}
              description={t("doctors.emptyHint")}
            />
          }
          renderCard={(s, ctx) => (
            <div className="card-surface flex flex-col gap-2 p-4" data-testid="doctor-payable">
              <div className="flex items-start justify-between gap-2">
                <span className="flex min-w-0 flex-col">
                  <span className="font-semibold">{names.text(s.doctor_name_ar, s.doctor_name_en)}</span>
                  <span className="text-sm text-muted">
                    <MonthText month={s.period_start} /> · <bdi className="num">{s.number}</bdi>
                  </span>
                </span>
                {ctx.actions}
              </div>
              <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
                {AMOUNTS.map((key) => (
                  <MoneyFact key={key} label={t(`doctors.${key}`)} value={s[key]} strong={key === "remaining"} />
                ))}
              </dl>
            </div>
          )}
        />
      )}
      <VoucherDialog
        subject={paying ? { kind: "doctor", statement: paying } : null}
        onClose={() => {
          setPaying(null);
        }}
        onCreated={(v) => void navigate({ to: "/payables/vouchers/$voucherId", params: { voucherId: String(v.id) } })}
      />
    </div>
  );
}
