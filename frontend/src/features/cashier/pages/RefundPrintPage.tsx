import { Link, useParams } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { ArrowBack } from "@/components/icons";
import { MoneyText } from "@/components/MoneyText";
import { PaperPage } from "@/features/payables/components/PaperPage";

import { useRefund } from "../api";
import { RefundBadge } from "../components/RefundWay";
import { useNames } from "../lib/use-names";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

/**
 * The refund on paper, for the patient to sign and keep (FEATURES 6.14). A transfer shows only
 * the last digits of the account: paper is left on desks.
 */
export function RefundPrintPage() {
  const { t } = useTranslation("cashier");
  const names = useNames();
  const { refundId } = useParams({ strict: false });
  const data = useRefund(Number(refundId));
  const r = data.data;
  return (
    <PaperPage
      title={t("refunds.print.title")}
      testId="refund-print"
      loading={data.isPending}
      error={data.error}
      signatures={[t("refunds.print.paidBy"), t("refunds.print.received")]}
      back={
        <Link to="/cashier/refunds">
          <ArrowBack aria-hidden="true" />
          {t("refunds.title")}
        </Link>
      }
    >
      {r ? (
        <>
          <p className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="inline-flex flex-wrap items-center gap-2">
              <bdi className="num text-base font-semibold">{r.number}</bdi>
              {/* Paper outlives the screen: a refund not paid yet, or returned, says so. */}
              <RefundBadge refund={r} />
            </span>
            <MoneyText value={r.amount} className="text-lg font-bold" />
          </p>
          <dl className="grid min-w-0 gap-x-6 gap-y-3 sm:grid-cols-2">
            <Fact label={t("refunds.columns.patient")}>
              {names.patient(r.patient)} <bdi className="num text-muted">{r.patient.file_no}</bdi>
            </Fact>
            <Fact label={t("refunds.columns.creditNote")}>
              <bdi className="num">{r.credit_note_number}</bdi>
            </Fact>
            <Fact label={t("refunds.columns.reason")}>{names.label(r.reason)}</Fact>
            <Fact label={t("refunds.columns.way")}>{t(`refunds.method.${r.method}`)}</Fact>
            {r.recipient ? (
              <Fact label={t("refunds.print.account")}>
                <bdi>{r.recipient.bank_name}</bdi> {t("refunds.recipient.tail", { digits: r.recipient.account_tail })}
              </Fact>
            ) : null}
            {r.transfer ? (
              <Fact label={t("refunds.reference")}>
                {names.name(r.transfer.bank)}{" "}
                <bdi dir="ltr" className="num break-words">
                  {r.transfer.reference}
                </bdi>
                {r.transfer.transfer_date ? (
                  <span className="block">
                    <DateText value={r.transfer.transfer_date} />
                  </span>
                ) : null}
              </Fact>
            ) : null}
            {r.decided_by && r.decided_at ? (
              <Fact label={t(r.status === "rejected" ? "refunds.print.rejected" : "refunds.print.approved")}>
                {names.user(r.decided_by)}, <DateText value={r.decided_at} format="datetime" />
              </Fact>
            ) : null}
            {r.paid_by && r.paid_at ? (
              <Fact label={t("refunds.print.paidBy")}>
                {names.user(r.paid_by)}, <DateText value={r.paid_at} format="datetime" />
              </Fact>
            ) : null}
            {r.shift_number ? (
              <Fact label={t("refunds.print.shift")}>
                <bdi className="num">{r.shift_number}</bdi>
              </Fact>
            ) : null}
            {r.reversal ? (
              <Fact label={t("refunds.returnedOn")}>
                <DateText value={r.reversal.at} format="datetime" />
              </Fact>
            ) : null}
          </dl>
        </>
      ) : null}
    </PaperPage>
  );
}
