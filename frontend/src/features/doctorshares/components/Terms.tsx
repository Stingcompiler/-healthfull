import { useTranslation } from "react-i18next";

import { MoneyText } from "@/components/MoneyText";
import { Badge } from "@/components/ui/badge";
import { formatPercent } from "@/lib/format";
import { useLanguage } from "@/lib/i18n-hooks";

import type { ShareRule, ShareStatement, ShareTerms } from "../types";

/** What a rule gives: "40%" or "1,000 per unit". */
export function ShareValue({ terms }: { terms: Pick<ShareTerms, "method" | "percent" | "amount"> }) {
  const { t } = useTranslation("doctorshares");
  const language = useLanguage();
  if (terms.method === "percent")
    return (
      <bdi className="tabular font-semibold" data-testid="share-value">
        {formatPercent(terms.percent ?? "0", language)}
      </bdi>
    );
  return (
    <span className="inline-flex flex-wrap items-baseline gap-x-1" data-testid="share-value">
      <MoneyText value={terms.amount ?? "0.00"} className="font-semibold" />
      <span className="text-sm text-muted">{t("terms.perUnit")}</span>
    </span>
  );
}

const RULE_VARIANT = { active: "success", upcoming: "pending", ended: "outline" } as const;

export function RuleStateBadge({ state }: { state: ShareRule["state"] }) {
  const { t } = useTranslation("doctorshares");
  return (
    <Badge variant={RULE_VARIANT[state]} data-status={state}>
      {t(`rules.state.${state}`)}
    </Badge>
  );
}

/** A draft waits for an approval; an approved statement is final. */
export function StatementBadge({ status }: { status: ShareStatement["status"] }) {
  const { t } = useTranslation("doctorshares");
  return (
    <Badge variant={status === "approved" ? "success" : "warning"} data-status={status}>
      {t(`status.${status}`)}
    </Badge>
  );
}
