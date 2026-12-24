import { Link, useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { ArrowBack } from "@/components/icons";
import { MoneyText } from "@/components/MoneyText";
import { useShareNames } from "@/features/doctorshares/lib/names";

import { useSupplierAccount, useSupplierEntries } from "../api";
import { PaperPage } from "../components/PaperPage";
import { Fact } from "../components/VoucherBits";

/** The most lines one printed statement shows: the newest ones. */
const LINES = 100;

/** A supplier's statement on paper: what is open, and the latest lines of the account. */
export function SupplierPrintPage() {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  const { supplierId } = useParams({ strict: false });
  const id = Number(supplierId);
  const account = useSupplierAccount(id);
  const entries = useSupplierEntries(id, 1, LINES);
  const a = account.data;
  const lines = [...(entries.data?.items ?? [])].reverse();
  const hidden = (entries.data?.count ?? 0) - lines.length;
  return (
    <PaperPage
      title={t("print.supplier")}
      testId="supplier-print"
      loading={account.isPending || entries.isPending}
      error={account.error ?? entries.error}
      signatures={[t("print.accountant"), t("print.supplierSign")]}
      back={
        <Link to="/payables/suppliers/$supplierId" params={{ supplierId: String(supplierId) }}>
          <ArrowBack aria-hidden="true" />
          {t("print.back")}
        </Link>
      }
    >
      {a ? (
        <>
          <dl className="grid min-w-0 gap-x-6 gap-y-3 sm:grid-cols-2">
            <Fact label={t("suppliers.columns.supplier")}>{names.name(a.supplier)}</Fact>
            <Fact label={t("print.date")}>
              <DateText value={a.today} />
            </Fact>
            <Fact label={t("suppliers.owed")}>
              <MoneyText value={a.owed} className="font-semibold" />
            </Fact>
            <Fact label={t("suppliers.advance")}>
              <MoneyText value={a.advance} />
            </Fact>
          </dl>
          {hidden > 0 ? <p className="text-muted">{t("print.lastLines", { count: lines.length })}</p> : null}
          <div className="min-w-0 overflow-x-auto">
            <table className="w-full border-collapse text-start text-xs">
              <thead>
                <tr className="border-b border-border text-muted">
                  <th className="hidden py-1 pe-2 text-start font-medium sm:table-cell print:table-cell">
                    {t("supplier.columns.recorded")}
                  </th>
                  <th className="py-1 pe-2 text-start font-medium">{t("supplier.columns.document")}</th>
                  <th className="py-1 pe-2 text-end font-medium">{t("supplier.columns.change")}</th>
                  <th className="py-1 text-end font-medium">{t("supplier.columns.balance")}</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((e) => (
                  <tr key={e.id} className="border-b border-border align-top">
                    <td className="hidden py-1 pe-2 whitespace-nowrap sm:table-cell print:table-cell">
                      <DateText value={e.recorded_at} />
                    </td>
                    <td className="py-1 pe-2">
                      <DateText value={e.recorded_at} className="block text-muted sm:hidden print:hidden" />
                      {t(`entry.${e.kind}`)} <bdi className="num">{e.document}</bdi>
                      {e.supplier_invoice_no ? (
                        <bdi className="block num break-all text-muted">{e.supplier_invoice_no}</bdi>
                      ) : null}
                    </td>
                    <td className="py-1 pe-2 text-end">
                      <MoneyText value={e.amount} currency={false} signed />
                    </td>
                    <td className="py-1 text-end">
                      <MoneyText value={e.balance} currency={false} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </PaperPage>
  );
}
