import type { ColumnDef } from "@tanstack/react-table";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { Banknote, CheckCircle2, Landmark, Printer, RotateCcw, Send, Undo2, XCircle } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { AlertCard } from "@/components/AlertCard";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DataTable, type DataTableRowAction } from "@/components/DataTable";
import { DateText } from "@/components/DateText";
import { EmptyState } from "@/components/EmptyState";
import { MoneyText } from "@/components/MoneyText";
import { PageHeader } from "@/components/PageHeader";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTranslateError } from "@/lib/api/translate-error";
import { usePermission } from "@/lib/auth/hooks";

import {
  PAGE_SIZE,
  useChangeRefundMethod,
  useDecideRefund,
  usePayRefund,
  useRefunds,
  useReleaseRefundTransfer,
  useReverseRefund,
  useStartRefundTransfer,
} from "../api";
import { CashierNav } from "../components/CashierNav";
import { NoteDialog } from "../components/NoteDialog";
import { CompleteTransferDialog, SendingFacts, ToTransferDialog } from "../components/RefundTransferDialogs";
import { RefundBadge, RefundWay } from "../components/RefundWay";
import { parseRefundSearch, REFUND_FILTERS, type RefundFilter } from "../lib/refunds";
import { useNames } from "../lib/use-names";
import type { Refund } from "../types";

type TransferDialog = "toCash" | "toTransfer" | "start" | "complete" | "release" | "reverse";

/**
 * Refunds (FLOW 8, FEATURES 6.7): opened from a credit note, approved by a second person,
 * then paid in cash from the paying cashier's own open shift, or sent by bank transfer (ADR 0038):
 * one person takes it to the bank, and records the reference or that nothing was sent.
 */
export function RefundsPage() {
  const { t } = useTranslation(["cashier", "errors"]);
  const translateError = useTranslateError();
  const names = useNames();
  const filter = parseRefundSearch(useSearch({ strict: false })).status ?? "requested";
  const [page, setPage] = useState(1);
  const refunds = useRefunds(filter === "all" ? undefined : filter, page);
  const canApprove = usePermission("payments.approve_refund");
  const canPay = usePermission("payments.pay_refund");
  const decide = useDecideRefund();
  const pay = usePayRefund();
  const [deciding, setDeciding] = useState<{ refund: Refund; decision: "approve" | "reject" } | null>(null);
  const [paying, setPaying] = useState<Refund | null>(null);
  const navigate = useNavigate();
  const show = (status: RefundFilter) => {
    void navigate({ to: "/cashier/refunds", search: { status }, replace: true });
    setPage(1);
  };
  const canRequest = usePermission("payments.request_refund");
  const canSend = usePermission("payments.send_refund");
  const change = useChangeRefundMethod();
  const start = useStartRefundTransfer();
  const release = useReleaseRefundTransfer();
  const reverse = useReverseRefund();
  const [open, setOpen] = useState<{ refund: Refund; dialog: TransferDialog } | null>(null);
  const close = () => {
    setOpen(null);
  };

  const actions = (r: Refund): DataTableRowAction[] => {
    const out: DataTableRowAction[] = [];
    if (canApprove && r.status === "requested") {
      out.push({
        label: t("refunds.approve"),
        icon: <CheckCircle2 />,
        onSelect: () => {
          setDeciding({ refund: r, decision: "approve" });
        },
      });
      out.push({
        label: t("refunds.reject"),
        icon: <XCircle />,
        destructive: true,
        onSelect: () => {
          setDeciding({ refund: r, decision: "reject" });
        },
      });
    }
    const add = (dialog: TransferDialog, icon: ReactNode, destructive = false) => {
      out.push({
        label: t(`refunds.${dialog}`),
        icon,
        destructive,
        onSelect: () => {
          setOpen({ refund: r, dialog });
        },
      });
    };
    const byBank = r.method === "bank_transfer";
    if (canSend && byBank && r.status === "approved") add("start", <Send className="rtl:-scale-x-100" />);
    if (canSend && r.status === "sending") {
      add("complete", <CheckCircle2 />);
      add("release", <XCircle />);
    }
    if (canPay && !byBank && r.status === "approved")
      out.push({
        label: t("refunds.pay"),
        icon: <Banknote />,
        onSelect: () => {
          setPaying(r);
        },
      });
    if (canRequest && (r.status === "requested" || r.status === "approved"))
      add(byBank ? "toCash" : "toTransfer", byBank ? <Banknote /> : <Landmark />);
    if (r.status === "paid") {
      out.push({
        label: t("refunds.print.action"),
        icon: <Printer />,
        onSelect: () => {
          void navigate({ to: "/cashier/refunds/$refundId/print", params: { refundId: String(r.id) } });
        },
      });
      if (canApprove && byBank && !r.reversal) add("reverse", <RotateCcw />, true);
    }
    return out;
  };

  const columns = useMemo<ColumnDef<Refund>[]>(
    () => [
      {
        id: "number",
        header: t("refunds.columns.number"),
        meta: { label: t("refunds.columns.number") },
        cell: ({ row }) => (
          <span className="flex flex-col gap-1">
            <bdi className="num font-medium">{row.original.number}</bdi>
            <RefundBadge refund={row.original} />
          </span>
        ),
      },
      {
        id: "patient",
        header: t("refunds.columns.patient"),
        meta: { label: t("refunds.columns.patient") },
        cell: ({ row }) => names.patient(row.original.patient),
      },
      {
        id: "source",
        header: t("refunds.columns.creditNote"),
        meta: { label: t("refunds.columns.creditNote") },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <bdi className="num">{row.original.credit_note_number ?? "—"}</bdi>
            <span className="text-xs text-muted">{names.label(row.original.reason)}</span>
          </span>
        ),
      },
      {
        id: "way",
        header: t("refunds.columns.way"),
        meta: { label: t("refunds.columns.way") },
        // Table cells do not wrap by themselves, and a long name would push the amount out of view.
        cell: ({ row }) => (
          <span className="block w-60 whitespace-normal">
            <RefundWay refund={row.original} />
          </span>
        ),
      },
      {
        id: "requested",
        header: t("refunds.columns.requestedBy"),
        meta: { label: t("refunds.columns.requestedBy") },
        cell: ({ row }) => (
          <span className="flex flex-col">
            <span>{names.user(row.original.requested_by)}</span>
            <DateText value={row.original.requested_at} format="datetime" className="text-xs text-muted" />
          </span>
        ),
      },
      {
        id: "amount",
        header: t("refunds.columns.amount"),
        meta: { label: t("refunds.columns.amount"), align: "end" },
        cell: ({ row }) => <MoneyText value={row.original.amount} />,
      },
    ],
    [t, names],
  );

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title={t("refunds.title")} description={t("refunds.description")} />
      <CashierNav />
      <Tabs
        value={filter}
        onValueChange={(v) => {
          show(v as RefundFilter);
        }}
      >
        <TabsList aria-label={t("refunds.filter")} className="flex h-auto flex-wrap">
          {REFUND_FILTERS.map((f) => (
            <TabsTrigger key={f} value={f} className="h-9 flex-none">
              {f === "all" ? t("refunds.all") : t(`refunds.status.${f}`)}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      {refunds.isError ? (
        <AlertCard variant="danger" title={t("errors:title")}>
          {translateError(refunds.error)}
        </AlertCard>
      ) : (
        <>
          <DataTable
            columns={columns}
            data={refunds.data?.items ?? []}
            loading={refunds.isPending}
            getRowId={(r) => String(r.id)}
            caption={t("refunds.title")}
            rowActions={actions}
            serverPagination={{ page, pageSize: PAGE_SIZE, count: refunds.data?.count ?? 0, onPageChange: setPage }}
            minTableWidth={820}
            emptyState={
              <EmptyState
                bare
                size="compact"
                icon={<Undo2 className="rtl:-scale-x-100" />}
                title={t("refunds.empty")}
              />
            }
            renderCard={(r, ctx) => (
              <div className="card-surface flex flex-col gap-2 p-4" data-testid="refund-row">
                <div className="flex items-start justify-between gap-2">
                  <span className="flex min-w-0 flex-col gap-1">
                    <bdi className="num font-semibold">{r.number}</bdi>
                    <RefundBadge refund={r} />
                  </span>
                  {ctx.actions}
                </div>
                <span className="text-sm">{names.patient(r.patient)}</span>
                <span className="flex flex-wrap gap-x-3 gap-y-1 text-sm text-muted">
                  <bdi className="num">{r.credit_note_number}</bdi>
                  <span>{names.label(r.reason)}</span>
                  <span>{names.user(r.requested_by)}</span>
                </span>
                <RefundWay refund={r} />
                <MoneyText value={r.amount} className="text-base" />
              </div>
            )}
          />
        </>
      )}
      <NoteDialog
        open={deciding !== null}
        onOpenChange={(o) => {
          if (!o) setDeciding(null);
        }}
        title={deciding?.decision === "reject" ? t("refunds.rejectTitle") : t("refunds.approveTitle")}
        description={t("refunds.decisionDescription", { number: deciding?.refund.number ?? "" })}
        label={t("refunds.decisionNote")}
        confirmLabel={deciding?.decision === "reject" ? t("refunds.reject") : t("refunds.approve")}
        destructive={deciding?.decision === "reject"}
        noteRequired={deciding?.decision === "reject"}
        onSubmit={(note) =>
          decide.mutateAsync({
            refundId: deciding?.refund.id ?? 0,
            decision: deciding?.decision ?? "approve",
            note,
          })
        }
      />
      <ConfirmDialog
        open={paying !== null}
        onOpenChange={(o) => {
          if (!o) setPaying(null);
        }}
        title={t("refunds.payTitle", { number: paying?.number ?? "" })}
        description={t("refunds.payDescription")}
        confirmLabel={t("refunds.pay")}
        onConfirm={async () => {
          if (paying) await pay.mutateAsync(paying.id);
        }}
      >
        {paying ? (
          <p className="text-lg font-semibold">
            <MoneyText value={paying.amount} />
          </p>
        ) : null}
      </ConfirmDialog>
      <ConfirmDialog
        open={open?.dialog === "start" || open?.dialog === "toCash"}
        onOpenChange={(o) => {
          if (!o) close();
        }}
        title={t(open?.dialog === "toCash" ? "refunds.toCashTitle" : "refunds.startTitle", {
          number: open?.refund.number ?? "",
        })}
        description={t(open?.dialog === "toCash" ? "refunds.changeDescription" : "refunds.startDescription")}
        confirmLabel={t(open?.dialog === "toCash" ? "refunds.request" : "refunds.start")}
        onConfirm={async () => {
          if (!open) return;
          if (open.dialog === "toCash") {
            await change.mutateAsync({ refundId: open.refund.id, recipient: null });
            return;
          }
          await start.mutateAsync(open.refund.id);
          show("sending");
        }}
      >
        {open ? <SendingFacts refund={open.refund} /> : null}
      </ConfirmDialog>
      <NoteDialog
        open={open?.dialog === "release" || open?.dialog === "reverse"}
        onOpenChange={(o) => {
          if (!o) close();
        }}
        title={t(open?.dialog === "reverse" ? "refunds.reverseTitle" : "refunds.releaseTitle", {
          number: open?.refund.number ?? "",
        })}
        description={t(open?.dialog === "reverse" ? "refunds.reverseDescription" : "refunds.releaseDescription")}
        label={t("refunds.why")}
        confirmLabel={t(open?.dialog === "reverse" ? "refunds.reverse" : "refunds.release")}
        destructive={open?.dialog === "reverse"}
        noteMax={500}
        onSubmit={(note) => {
          const args = { refundId: open?.refund.id ?? 0, note };
          return open?.dialog === "reverse" ? reverse.mutateAsync(args) : release.mutateAsync(args);
        }}
      />
      {open?.dialog === "complete" ? <CompleteTransferDialog refund={open.refund} onClose={close} /> : null}
      {open?.dialog === "toTransfer" ? <ToTransferDialog refund={open.refund} onClose={close} /> : null}
    </div>
  );
}
