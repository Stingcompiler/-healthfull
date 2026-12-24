import { TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import { DateText } from "@/components/DateText";
import { Badge } from "@/components/ui/badge";

import { useNames } from "../lib/use-names";
import type { Refund } from "../types";

const STATUS_VARIANT = {
  requested: "warning",
  approved: "info",
  sending: "warning",
  paid: "success",
  rejected: "neutral",
} as const;

export function RefundBadge({ refund }: { refund: Refund }) {
  const { t } = useTranslation("cashier");
  if (refund.reversal) return <Badge variant="danger">{t("refunds.status.returned")}</Badge>;
  if (refund.replaced) return <Badge variant="neutral">{t("refunds.status.replaced")}</Badge>;
  return <Badge variant={STATUS_VARIANT[refund.status]}>{t(`refunds.status.${refund.status}`)}</Badge>;
}

/** Whose account the money goes to: in full for whoever approves or sends, else its last digits. */
export function RecipientText({ refund }: { refund: Refund }) {
  const { t } = useTranslation("cashier");
  const r = refund.recipient;
  if (!r) return null;
  return (
    <span className="flex min-w-0 flex-col gap-0.5">
      {r.name ? (
        <span className="font-medium break-words">
          <bdi>{r.name}</bdi>
        </span>
      ) : null}
      <span className="text-muted">
        <bdi className="break-words">{r.bank_name}</bdi>{" "}
        {r.account ? (
          <bdi dir="ltr" className="num break-words">
            {r.account}
          </bdi>
        ) : (
          t("refunds.recipient.tail", { digits: r.account_tail })
        )}
      </span>
      {r.differs ? (
        <span className="flex items-start gap-1 text-warning-fg">
          <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span className="min-w-0 break-words">
            {t("refunds.recipient.differs")}
            {r.differs_note ? (
              <>
                {": "}
                <bdi>{r.differs_note}</bdi>
              </>
            ) : null}
          </span>
        </span>
      ) : null}
    </span>
  );
}

/** How a refund is paid and where it stands: cash, or the transfer with its recipient and bank. */
export function RefundWay({ refund }: { refund: Refund }) {
  const { t } = useTranslation("cashier");
  const names = useNames();
  return (
    <span className="flex min-w-0 flex-col gap-1 text-sm">
      <span>{t(`refunds.method.${refund.method}`)}</span>
      <RecipientText refund={refund} />
      {refund.status === "sending" ? (
        <span className="text-muted">
          {t("refunds.sendingBy", { name: names.user(refund.sending_by) })}{" "}
          <DateText value={refund.sending_at ?? ""} format="datetime" />
        </span>
      ) : null}
      {refund.transfer ? (
        <span className="text-muted">
          {t("refunds.fromBank", { bank: names.name(refund.transfer.bank) })}{" "}
          <bdi dir="ltr" className="num break-words">
            {refund.transfer.reference}
          </bdi>
        </span>
      ) : null}
      {refund.reversal ? (
        <span className="break-words text-danger-fg">
          {t("refunds.returnedOn")} <DateText value={refund.reversal.at} />
          {": "}
          <bdi>{refund.reversal.reason}</bdi>
        </span>
      ) : null}
    </span>
  );
}
