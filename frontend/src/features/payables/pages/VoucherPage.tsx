import { Link, useParams } from "@tanstack/react-router";
import { BadgeCheck, Banknote, Printer, Undo2, XCircle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DateText } from "@/components/DateText";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { ReasonDialog } from "@/components/ReasonDialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useShareNames } from "@/features/doctorshares/lib/names";
import { useTranslateError } from "@/lib/api/translate-error";
import { useCurrentUser, usePermission } from "@/lib/auth/hooks";

import { useApproveVoucher, usePayVoucher, useRejectVoucher, useVoucher } from "../api";
import { PayByBankDialog } from "../components/PayDialog";
import { ReverseDialog } from "../components/ReverseDialog";
import { Fact, VoucherBadge, VoucherSubject } from "../components/VoucherBits";
import type { VoucherDetail } from "../types";

/** One voucher: what it is for, who decided, how it was paid, and what can be done next. */
export function VoucherPage() {
  const { t } = useTranslation(["payables", "errors"]);
  const translateError = useTranslateError();
  const { voucherId } = useParams({ strict: false });
  const id = Number(voucherId);
  const data = useVoucher(id);
  if (data.isPending) return <Skeleton className="h-80 w-full" />;
  if (data.isError)
    return (
      <AlertCard variant="danger" title={t("errors:title")}>
        {translateError(data.error)}
      </AlertCard>
    );
  return <VoucherView key={id} voucher={data.data} />;
}

function VoucherView({ voucher: v }: { voucher: VoucherDetail }) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  return (
    <div className="flex min-w-0 flex-col gap-4" data-testid="voucher">
      <PageHeader
        eyebrow={
          <Link to="/payables/vouchers" className="hover:underline">
            {t("vouchers.title")}
          </Link>
        }
        title={<bdi className="num">{v.number}</bdi>}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            <VoucherBadge voucher={v} />
            <VoucherSubject voucher={v} />
          </span>
        }
        actions={
          <>
            <Button asChild variant="outline">
              <Link to="/payables/vouchers/$voucherId/print" params={{ voucherId: String(v.id) }}>
                <Printer aria-hidden="true" />
                {t("print.action")}
              </Link>
            </Button>
            <VoucherActions voucher={v} />
          </>
        }
      />
      {v.status === "requested" && v.needs_second_person ? (
        <AlertCard variant="info" title={t("detail.secondPerson")}>
          {t("detail.secondPersonHint")}
        </AlertCard>
      ) : null}
      {v.status === "approved" && v.route === "drawer" ? (
        <AlertCard variant="info" title={t("detail.waitsForDrawer")}>
          {t("detail.waitsForDrawerHint")}
        </AlertCard>
      ) : null}
      {v.reversal ? (
        <AlertCard variant="danger" title={t("detail.reversedTitle")}>
          <span data-testid="voucher-reversal" className="break-words">
            {v.reversal.reason} · {names.person(v.reversal.by)} · <DateText value={v.reversal.at} format="datetime" /> ·{" "}
            {t(`detail.return.${v.reversal.route}`)}
          </span>
        </AlertCard>
      ) : null}
      <section className="card-surface flex min-w-0 flex-col gap-4 p-4 md:p-(--d-card-pad)">
        <p className="text-xl font-bold" data-testid="voucher-amount">
          <MoneyText value={v.amount} />
        </p>
        <dl className="grid min-w-0 gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <Fact label={t("voucher.payee")}>
            {v.supplier ? (
              <Link
                to="/payables/suppliers/$supplierId"
                params={{ supplierId: String(v.supplier.id) }}
                className="text-primary-strong underline-offset-4 hover:underline"
              >
                {v.payee}
              </Link>
            ) : (
              v.payee
            )}
          </Fact>
          <Fact label={t("voucher.description")}>{v.description}</Fact>
          {v.document_no ? (
            <Fact label={t("voucher.documentNo")}>
              <bdi className="num">{v.document_no}</bdi>
            </Fact>
          ) : null}
          <Fact label={t("voucher.route")}>{t(`route.${v.route}`)}</Fact>
          <Fact label={t("detail.requestedBy")}>
            {names.person(v.requested_by)}, <DateText value={v.requested_at} format="datetime" />
          </Fact>
          {v.decided_by && v.decided_at ? (
            <Fact
              label={t(v.status === "rejected" ? "detail.rejectedBy" : "detail.approvedBy")}
              testId="voucher-decided"
            >
              {names.person(v.decided_by)}, <DateText value={v.decided_at} format="datetime" />
              {v.same_person ? <span className="block text-warning-fg">{t("detail.samePerson")}</span> : null}
              {v.decision_note ? <span className="block text-muted">{v.decision_note}</span> : null}
            </Fact>
          ) : null}
          {v.paid ? (
            <Fact label={t("detail.paidBy")} testId="voucher-paid">
              {names.person(v.paid.by)}, <DateText value={v.paid.at} format="datetime" />
              {v.paid.shift_number ? (
                <span className="block text-muted">
                  {t("detail.shift")} <bdi className="num">{v.paid.shift_number}</bdi>
                </span>
              ) : null}
              {v.paid.bank ? (
                <span className="block text-muted">
                  {names.name(v.paid.bank)} · <bdi className="num break-all">{v.paid.reference}</bdi>
                </span>
              ) : null}
            </Fact>
          ) : null}
        </dl>
      </section>
      {v.kind === "supplier" ? <Bills voucher={v} /> : null}
    </div>
  );
}

function Bills({ voucher: v }: { voucher: VoucherDetail }) {
  const { t } = useTranslation("payables");
  return (
    <section className="card-surface flex min-w-0 flex-col gap-2 p-4 md:p-(--d-card-pad)" data-testid="voucher-bills">
      <h2 className="text-base font-semibold">{t("detail.bills")}</h2>
      <ul className="divide-y divide-border text-sm">
        {v.bills.map((b) => (
          <li key={b.debt_id} className="flex items-start justify-between gap-3 py-2">
            <span className="flex min-w-0 flex-col">
              <span className="font-medium">
                {t(`entry.${b.kind}`)} <bdi className="num">{b.document}</bdi>
              </span>
              <span className="text-muted">
                <DateText value={b.dated} />
                {b.supplier_invoice_no ? (
                  <>
                    {" · "}
                    <bdi className="num break-all">{b.supplier_invoice_no}</bdi>
                  </>
                ) : null}
              </span>
            </span>
            <MoneyText value={b.amount} className="shrink-0" />
          </li>
        ))}
        {v.advance === "0.00" ? null : (
          <li className="flex items-start justify-between gap-3 py-2">
            <span>{t("detail.advance")}</span>
            <MoneyText value={v.advance} className="shrink-0" />
          </li>
        )}
      </ul>
    </section>
  );
}

function VoucherActions({ voucher: v }: { voucher: VoucherDetail }) {
  const { t } = useTranslation("payables");
  const me = useCurrentUser();
  const canRecord = usePermission("payables.record");
  const canApprove = usePermission("payables.approve");
  const approve = useApproveVoucher();
  const reject = useRejectVoucher();
  const pay = usePayVoucher();
  const [open, setOpen] = useState<"approve" | "reject" | "pay" | "reverse" | null>(null);
  const close = () => {
    setOpen(null);
  };
  const waiting = v.status === "requested" || v.status === "approved";
  const own = v.requested_by.id === me?.id;
  const amount = (
    <p className="flex items-baseline justify-between gap-2 rounded-control border border-border p-3">
      <span className="min-w-0 text-sm break-words text-muted">{v.payee}</span>
      <MoneyText value={v.amount} className="shrink-0 font-bold" />
    </p>
  );
  return (
    <>
      {waiting && (canApprove || own) ? (
        <Button
          variant="outline"
          data-testid="voucher-reject"
          onClick={() => {
            setOpen("reject");
          }}
        >
          <XCircle aria-hidden="true" />
          {t(own ? "detail.withdraw" : "detail.reject")}
        </Button>
      ) : null}
      {v.can_approve ? (
        <Button
          data-testid="voucher-approve"
          onClick={() => {
            setOpen("approve");
          }}
        >
          <BadgeCheck aria-hidden="true" />
          {t("detail.approve")}
        </Button>
      ) : null}
      {v.status === "approved" && v.route !== "drawer" && canRecord ? (
        <Button
          data-testid="voucher-pay"
          onClick={() => {
            setOpen("pay");
          }}
        >
          <Banknote aria-hidden="true" />
          {t(v.route === "bank" ? "detail.payBank" : "detail.paySafe")}
        </Button>
      ) : null}
      {v.status === "paid" && !v.reversed && canApprove ? (
        <Button
          variant="destructive-soft"
          data-testid="voucher-reverse"
          onClick={() => {
            setOpen("reverse");
          }}
        >
          <Undo2 aria-hidden="true" className="rtl:-scale-x-100" />
          {t("detail.reverse")}
        </Button>
      ) : null}
      <ConfirmDialog
        open={open === "approve"}
        onOpenChange={(next) => {
          if (!next) close();
        }}
        title={t("detail.approveTitle", { number: v.number })}
        description={t("detail.approveHint")}
        confirmLabel={t("detail.approve")}
        onConfirm={async () => {
          await approve.mutateAsync(v.id);
        }}
      >
        {amount}
      </ConfirmDialog>
      <ConfirmDialog
        open={open === "pay" && v.route === "safe"}
        onOpenChange={(next) => {
          if (!next) close();
        }}
        title={t("detail.payTitle", { number: v.number })}
        description={t("detail.paySafeHint")}
        confirmLabel={t("detail.paySafe")}
        onConfirm={async () => {
          await pay.mutateAsync({ voucherId: v.id, transfer: null });
        }}
      >
        {amount}
      </ConfirmDialog>
      {open === "pay" && v.route === "bank" ? <PayByBankDialog voucher={v} onClose={close} /> : null}
      <ReasonDialog
        open={open === "reject"}
        onOpenChange={(next) => {
          if (!next) close();
        }}
        title={t(own ? "detail.withdrawTitle" : "detail.rejectTitle", { number: v.number })}
        description={t("detail.rejectHint")}
        reasons={[]}
        destructive
        confirmLabel={t(own ? "detail.withdraw" : "detail.reject")}
        onSubmit={async ({ note }) => {
          await reject.mutateAsync({ voucherId: v.id, note });
        }}
      />
      {open === "reverse" ? <ReverseDialog voucher={v} onClose={close} /> : null}
    </>
  );
}
