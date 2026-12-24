import { Link, useParams } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { ArrowBack } from "@/components/icons";
import { MoneyText } from "@/components/MoneyText";
import { useShareNames } from "@/features/doctorshares/lib/names";

import { useVoucher } from "../api";
import { PaperPage } from "../components/PaperPage";
import { Fact, VoucherBadge, VoucherSubject } from "../components/VoucherBits";

/** The voucher on paper, for the receiver to sign and the file to keep. */
export function VoucherPrintPage() {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  const { voucherId } = useParams({ strict: false });
  const data = useVoucher(Number(voucherId));
  const v = data.data;
  return (
    <PaperPage
      title={t("print.voucher")}
      testId="voucher-print"
      loading={data.isPending}
      error={data.error}
      signatures={[t("print.requested"), t("print.approved"), t("print.received")]}
      back={
        <Link to="/payables/vouchers/$voucherId" params={{ voucherId: String(voucherId) }}>
          <ArrowBack aria-hidden="true" />
          {t("print.back")}
        </Link>
      }
    >
      {v ? (
        <>
          <p className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="inline-flex items-center gap-2">
              <bdi className="num text-base font-semibold">{v.number}</bdi>
              {/* Paper outlives the screen: a voucher not paid, or taken back, says so. */}
              <VoucherBadge voucher={v} />
            </span>
            <MoneyText value={v.amount} className="text-lg font-bold" />
          </p>
          <dl className="grid min-w-0 gap-x-6 gap-y-3 sm:grid-cols-2">
            <Fact label={t("voucher.payee")}>{v.payee}</Fact>
            <Fact label={t("vouchers.columns.for")}>
              <VoucherSubject voucher={v} />
            </Fact>
            <Fact label={t("voucher.description")}>{v.description}</Fact>
            {v.document_no ? (
              <Fact label={t("voucher.documentNo")}>
                <bdi className="num">{v.document_no}</bdi>
              </Fact>
            ) : null}
            <Fact label={t("voucher.route")}>
              {t(`route.${v.route}`)}
              {v.paid?.bank ? (
                <>
                  {" · "}
                  {names.name(v.paid.bank)} · <bdi className="num break-all">{v.paid.reference}</bdi>
                </>
              ) : null}
            </Fact>
            <Fact label={t("detail.requestedBy")}>
              {names.person(v.requested_by)}, <DateText value={v.requested_at} format="datetime" />
            </Fact>
            {v.decided_by && v.decided_at ? (
              <Fact label={t(v.status === "rejected" ? "detail.rejectedBy" : "detail.approvedBy")}>
                {names.person(v.decided_by)}, <DateText value={v.decided_at} format="datetime" />
              </Fact>
            ) : null}
            {v.paid ? (
              <Fact label={t("detail.paidBy")}>
                {names.person(v.paid.by)}, <DateText value={v.paid.at} format="datetime" />
              </Fact>
            ) : null}
          </dl>
          {v.bills.length > 0 ? (
            <ul className="divide-y divide-border border-y border-border">
              {v.bills.map((b) => (
                <li key={b.debt_id} className="flex items-baseline justify-between gap-3 py-1">
                  <span className="min-w-0">
                    {t(`entry.${b.kind}`)} <bdi className="num">{b.document}</bdi>{" "}
                    <bdi className="num break-all text-muted">{b.supplier_invoice_no}</bdi>
                  </span>
                  <MoneyText value={b.amount} currency={false} className="shrink-0" />
                </li>
              ))}
              {v.advance === "0.00" ? null : (
                <li className="flex items-baseline justify-between gap-3 py-1">
                  <span>{t("detail.advance")}</span>
                  <MoneyText value={v.advance} currency={false} className="shrink-0" />
                </li>
              )}
            </ul>
          ) : null}
        </>
      ) : null}
    </PaperPage>
  );
}
