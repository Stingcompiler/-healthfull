import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { MoneyText } from "@/components/MoneyText";
import { Badge } from "@/components/ui/badge";
import { AmountTiles } from "@/features/claims/components/AmountTiles";
import { useShareNames } from "@/features/doctorshares/lib/names";

import { AGE_BUCKETS, type SupplierAging, type Voucher } from "../types";

const VARIANT = { requested: "warning", approved: "info", paid: "success", rejected: "neutral" } as const;

export function VoucherBadge({ voucher }: { voucher: Pick<Voucher, "status" | "reversed"> }) {
  const { t } = useTranslation("payables");
  const state = voucher.reversed ? "reversed" : voucher.status;
  return (
    <Badge variant={voucher.reversed ? "danger" : VARIANT[voucher.status]} data-status={state}>
      {t(`status.${state}`)}
    </Badge>
  );
}

/** What a voucher is for: the expense category, "Supplier" or "Doctor". */
export function VoucherSubject({ voucher }: { voucher: Voucher }) {
  const { t } = useTranslation("payables");
  const names = useShareNames();
  return <>{voucher.category ? names.name(voucher.category) : t(`kind.${voucher.kind}`)}</>;
}

/** Debts by age, as one row of figures; old debts carry the warning tone. */
export function AgingTiles({ aging, testId }: { aging: SupplierAging; testId?: string }) {
  const { t } = useTranslation("payables");
  return (
    <AmountTiles
      testId={testId}
      tiles={AGE_BUCKETS.map((key) => ({
        key,
        label: t(`aging.${key}`),
        value: aging[key],
        tone: aging[key] !== "0.00" && (key === "days_61_90" || key === "days_over_90") ? "warning" : undefined,
      }))}
    />
  );
}

/** A labelled value on a card or a document. */
export function Fact({ label, children, testId }: { label: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <div className="flex min-w-0 flex-col" data-testid={testId}>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

export function MoneyFact({ label, value, strong = false }: { label: ReactNode; value: string; strong?: boolean }) {
  return (
    <Fact label={label}>
      <MoneyText value={value} currency={false} className={strong ? "font-semibold" : undefined} />
    </Fact>
  );
}
